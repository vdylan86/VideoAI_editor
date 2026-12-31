from __future__ import annotations

import asyncio
import json
import socket
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient

from app.comfy_client import ComfyClient, ComfyExecutionError, ComfyInterruptedError
from app.config import Settings
from app.db import get_connection, init_db
from app.main import create_app
from app.queue import GpuJobQueue, JobContext
from conftest import FakeWebSocket, setup_app_with_queue


def _parse_sse_events(lines: list[str]) -> list[dict[str, Any]]:
    events, cur_event = [], None
    for line in lines:
        if line.startswith("event:"): cur_event = line.split(":", 1)[1].strip()
        elif line.startswith("data:"):
            events.append({"event": cur_event or "message", "data": json.loads(line.split(":", 1)[1].strip())})
            cur_event = None
    return events


@pytest.mark.asyncio
async def test_comfy_client_http_endpoints() -> None:
    recorded: list[tuple[str, str, Any]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        recorded.append((req.method, req.url.path, json.loads(req.content.decode()) if req.content else None))
        if req.method == "POST" and req.url.path == "/prompt": return httpx.Response(200, json={"prompt_id": "prompt-123", "number": 1})
        if req.method == "GET" and req.url.path == "/history/prompt-123": return httpx.Response(200, json={"prompt-123": {"outputs": {"7": {"images": []}}}})
        if req.method == "POST" and req.url.path == "/interrupt": return httpx.Response(200, json={})
        if req.method == "GET" and req.url.path == "/system_stats": return httpx.Response(200, json={"system": {"os": "nt"}})
        return httpx.Response(404, json={"error": "not found"})

    client = ComfyClient(base_url="http://127.0.0.1:8188", http_transport=httpx.MockTransport(handler))
    assert await client.submit_prompt({"1": {"class_type": "KSampler"}}, "cid-abc") == "prompt-123"
    assert await client.get_history("prompt-123") == {"prompt-123": {"outputs": {"7": {"images": []}}}}
    await client.interrupt()
    assert await client.get_system_stats() == {"system": {"os": "nt"}}
    assert recorded == [
        ("POST", "/prompt", {"prompt": {"1": {"class_type": "KSampler"}}, "client_id": "cid-abc"}),
        ("GET", "/history/prompt-123", None), ("POST", "/interrupt", None), ("GET", "/system_stats", None),
    ]


@pytest.mark.asyncio
async def test_comfy_client_ws_progress_and_success() -> None:
    urls, updates = [], []
    msgs: list[str | bytes] = [
        b"\x00\x01\x02preview_bytes",
        json.dumps({"type": "progress", "data": {"value": 1, "max": 4, "prompt_id": "other-prompt"}}),
        json.dumps({"type": "progress", "data": {"value": 2, "max": 4, "prompt_id": "p-1"}}),
        json.dumps({"type": "progress", "data": {"value": 4, "max": 4, "prompt_id": "p-1"}}),
        json.dumps({"type": "execution_success", "data": {"prompt_id": "p-1"}}),
    ]

    @asynccontextmanager
    async def fake_ws(url: str) -> AsyncIterator[FakeWebSocket]:
        urls.append(url)
        async with FakeWebSocket(msgs) as ws: yield ws

    async def on_prog(pct: float, _d: dict[str, Any]) -> None: updates.append(pct)
    res = await ComfyClient(base_url="http://127.0.0.1:8188", ws_connect=fake_ws).listen_progress("client-xyz", "p-1", on_progress=on_prog)
    assert urls == ["ws://127.0.0.1:8188/ws?clientId=client-xyz"] and updates == [0.5, 1.0] and res["prompt_id"] == "p-1"


@pytest.mark.asyncio
async def test_comfy_client_ws_error_and_interrupted() -> None:
    @asynccontextmanager
    async def err_ws(_u: str) -> AsyncIterator[FakeWebSocket]:
        async with FakeWebSocket([json.dumps({"type": "execution_error", "data": {"prompt_id": "p-err", "exception_message": "Out of memory"}})]) as ws: yield ws
    with pytest.raises(ComfyExecutionError, match="Out of memory"):
        await ComfyClient(base_url="http://127.0.0.1:8188", ws_connect=err_ws).listen_progress("c1", "p-err")

    @asynccontextmanager
    async def int_ws(_u: str) -> AsyncIterator[FakeWebSocket]:
        async with FakeWebSocket([json.dumps({"type": "execution_interrupted", "data": {"prompt_id": "p-int"}})]) as ws: yield ws
    with pytest.raises(ComfyInterruptedError):
        await ComfyClient(base_url="http://127.0.0.1:8188", ws_connect=int_ws).listen_progress("c1", "p-int")


@pytest.mark.asyncio
async def test_comfy_client_run_prompt_and_http_error() -> None:
    def ok_handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"prompt_id": "p-run"}) if req.method == "POST" and req.url.path == "/prompt" else httpx.Response(500, json={"error": "server error"})

    @asynccontextmanager
    async def ok_ws(url: str) -> AsyncIterator[FakeWebSocket]:
        assert "clientId=cid-run" in url
        async with FakeWebSocket([json.dumps({"type": "progress", "data": {"value": 1, "max": 2, "prompt_id": "p-run"}}), json.dumps({"type": "execution_success", "data": {"prompt_id": "p-run"}})]) as ws: yield ws

    seen: list[float] = []
    client = ComfyClient(base_url="http://127.0.0.1:8188", http_transport=httpx.MockTransport(ok_handler), ws_connect=ok_ws)
    pid, res = await client.run_prompt({"1": {}}, client_id="cid-run", on_progress=lambda p, _d: seen.append(p))
    assert pid == "p-run" and res == {"prompt_id": "p-run"} and seen == [0.5]
    with pytest.raises(Exception, match="500"):
        await client.get_system_stats()


@pytest.mark.asyncio
async def test_queue_strict_fifo_single_active_job(test_settings: Settings) -> None:
    test_settings.ensure_data_dirs(); init_db(test_settings.db_path)
    queue = GpuJobQueue(db_path=test_settings.db_path, comfy_client=ComfyClient(base_url=test_settings.COMFYUI_URL))
    active, max_conc, log = 0, 0, []

    async def h(ctx: JobContext) -> None:
        nonlocal active, max_conc
        active += 1; max_conc = max(max_conc, active); log.append(("start", ctx.job_id))
        await ctx.update_progress(0.5, comfy_prompt_id=f"comfy-{ctx.job_id}"); await asyncio.sleep(0.03)
        log.append(("end", ctx.job_id)); active -= 1

    queue.register_handler("stage1_keyframe", h)
    await queue.start()
    try:
        j1, j2, j3 = await queue.enqueue("stage1_keyframe"), await queue.enqueue("stage1_keyframe"), await queue.enqueue("stage1_keyframe")
        await asyncio.wait_for(queue.join(), timeout=2.0)
        assert max_conc == 1 and log == [("start", j1.id), ("end", j1.id), ("start", j2.id), ("end", j2.id), ("start", j3.id), ("end", j3.id)]
        conn = get_connection(test_settings.db_path)
        try: rows = conn.execute("SELECT * FROM jobs ORDER BY rowid ASC").fetchall()
        finally: conn.close()
        assert len(rows) == 3
        for r in rows:
            assert r["status"] == "completed" and r["progress"] == 1.0 and r["comfy_prompt_id"] == f"comfy-{r['id']}" and r["started_at"] and r["completed_at"]
    finally:
        await queue.stop()


@pytest.mark.asyncio
async def test_queue_failure_saves_error_message_and_continues(test_settings: Settings) -> None:
    test_settings.ensure_data_dirs(); init_db(test_settings.db_path)
    queue = GpuJobQueue(db_path=test_settings.db_path, comfy_client=ComfyClient(base_url=test_settings.COMFYUI_URL))

    async def h(ctx: JobContext) -> None:
        if ctx.payload.get("should_fail"): raise RuntimeError("ROCm VRAM allocation failed")
        await ctx.update_progress(1.0)

    queue.register_handler("stage1_keyframe", h)
    await queue.start()
    try:
        bad, good = await queue.enqueue("stage1_keyframe", payload={"should_fail": True}), await queue.enqueue("stage1_keyframe", payload={"should_fail": False})
        await asyncio.wait_for(queue.join(), timeout=2.0)
        br, gr = queue.get_job(bad.id), queue.get_job(good.id)
        assert br is not None and br.status == "failed" and br.error_message == "ROCm VRAM allocation failed" and br.completed_at is not None
        assert gr is not None and gr.status == "completed"
    finally:
        await queue.stop()


@pytest.mark.asyncio
async def test_queue_cancel_queued_job_skips_execution(test_settings: Settings) -> None:
    test_settings.ensure_data_dirs(); init_db(test_settings.db_path)
    interrupt_calls = 0

    def handler(req: httpx.Request) -> httpx.Response:
        nonlocal interrupt_calls
        if req.url.path == "/interrupt": interrupt_calls += 1; return httpx.Response(200, json={})
        return httpx.Response(404)

    queue = GpuJobQueue(db_path=test_settings.db_path, comfy_client=ComfyClient(base_url=test_settings.COMFYUI_URL, http_transport=httpx.MockTransport(handler)))
    gate, started, executed = asyncio.Event(), asyncio.Event(), []

    async def h(ctx: JobContext) -> None:
        executed.append(ctx.job_id)
        if ctx.payload.get("wait"): started.set(); await gate.wait()

    queue.register_handler("stage2_animate", h)
    await queue.start()
    try:
        j1 = await queue.enqueue("stage2_animate", payload={"wait": True})
        await asyncio.wait_for(started.wait(), timeout=1.0)
        j2 = await queue.enqueue("stage2_animate", payload={"wait": False})
        cancelled = await queue.cancel_job(j2.id)
        assert cancelled is not None and cancelled.status == "cancelled"
        gate.set(); await asyncio.wait_for(queue.join(), timeout=2.0)
        assert executed == [j1.id] and interrupt_calls == 0
        assert (j2f := queue.get_job(j2.id)) is not None and j2f.status == "cancelled"
    finally:
        await queue.stop()


@pytest.mark.asyncio
async def test_queue_cancel_running_job_calls_interrupt(test_settings: Settings) -> None:
    test_settings.ensure_data_dirs(); init_db(test_settings.db_path)
    int_called = asyncio.Event()
    comfy = ComfyClient(base_url=test_settings.COMFYUI_URL, http_transport=httpx.MockTransport(lambda r: (int_called.set(), httpx.Response(200, json={}))[1] if r.method == "POST" and r.url.path == "/interrupt" else httpx.Response(404)))
    queue = GpuJobQueue(db_path=test_settings.db_path, comfy_client=comfy)
    started, executed = asyncio.Event(), []

    async def h(ctx: JobContext) -> None:
        executed.append(ctx.job_id)
        if ctx.payload.get("interruptible"): started.set(); await ctx.cancel_event.wait(); raise ComfyInterruptedError("Interrupted by cancel")

    queue.register_handler("stage2_animate", h)
    await queue.start()
    try:
        j1, j2 = await queue.enqueue("stage2_animate", payload={"interruptible": True}), await queue.enqueue("stage2_animate", payload={"interruptible": False})
        await asyncio.wait_for(started.wait(), timeout=1.0)
        await queue.cancel_job(j1.id); await asyncio.wait_for(int_called.wait(), timeout=1.0); await asyncio.wait_for(queue.join(), timeout=2.0)
        assert (j1f := queue.get_job(j1.id)) is not None and j1f.status == "cancelled"
        assert (j2f := queue.get_job(j2.id)) is not None and j2f.status == "completed"
        assert executed == [j1.id, j2.id]
    finally:
        await queue.stop()


@pytest.mark.asyncio
async def test_jobs_router_list_and_cancel_endpoints(test_settings: Settings) -> None:
    app, queue = setup_app_with_queue(test_settings, stages=())
    gate, started = asyncio.Event(), asyncio.Event()

    async def h(ctx: JobContext) -> None:
        if ctx.payload.get("wait"): started.set(); await gate.wait()

    queue.register_handler("stage1_keyframe", h)
    await queue.start()
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
            j1 = await queue.enqueue("stage1_keyframe", payload={"wait": True})
            await asyncio.wait_for(started.wait(), timeout=1.0)
            j2 = await queue.enqueue("stage1_keyframe", payload={"wait": False})
            assert {x["id"] for x in (await client.get("/api/jobs")).json()} == {j1.id, j2.id}
            rc = await client.post(f"/api/jobs/{j2.id}/cancel")
            assert rc.status_code == 200 and rc.json()["status"] == "cancelled"
            assert (await client.post("/api/jobs/does-not-exist/cancel")).status_code == 404
            gate.set(); await asyncio.wait_for(queue.join(), timeout=2.0)
            assert (await client.post(f"/api/jobs/{j1.id}/cancel")).status_code == 409
            rf = await client.get("/api/jobs", params={"status": "cancelled"})
            assert rf.status_code == 200 and [j["id"] for j in rf.json()] == [j2.id]
    finally:
        await queue.stop()


@pytest.mark.asyncio
async def test_jobs_router_cancel_running_and_project_filter(test_settings: Settings) -> None:
    int_called = asyncio.Event()
    comfy = ComfyClient(base_url=test_settings.COMFYUI_URL, http_transport=httpx.MockTransport(lambda r: (int_called.set(), httpx.Response(200, json={}))[1] if r.method == "POST" and r.url.path == "/interrupt" else httpx.Response(404)))
    app, queue = setup_app_with_queue(test_settings, comfy=comfy, stages=())
    conn = get_connection(test_settings.db_path)
    try:
        with conn:
            conn.execute("INSERT INTO projects (id, name) VALUES ('proj-1', 'Project 1')")
            conn.execute("INSERT INTO shots (id, project_id, order_index, prompt) VALUES ('shot-1', 'proj-1', 0, 'test')")
    finally:
        conn.close()
    running = asyncio.Event()

    async def h(ctx: JobContext) -> None: running.set(); await ctx.cancel_event.wait(); raise ComfyInterruptedError("Interrupted")
    queue.register_handler("stage1_keyframe", h)
    await queue.start()
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
            job = await queue.enqueue("stage1_keyframe", shot_id="shot-1", project_id="proj-1")
            await asyncio.wait_for(running.wait(), timeout=1.0)
            assert (await client.post(f"/api/jobs/{job.id}/cancel")).status_code == 200
            await asyncio.wait_for(int_called.wait(), timeout=1.0); await asyncio.wait_for(queue.join(), timeout=2.0)
            rows = (await client.get("/api/jobs", params={"project_id": "proj-1"})).json()
            assert len(rows) == 1 and rows[0]["id"] == job.id and rows[0]["status"] == "cancelled"
    finally:
        await queue.stop()


@pytest.mark.asyncio
async def test_jobs_sse_stream_emits_live_events(test_settings: Settings) -> None:
    app, queue = setup_app_with_queue(test_settings, stages=())

    async def h(ctx: JobContext) -> None:
        await ctx.update_progress(0.5); await ctx.emit_event("shot_update", {"shot_id": "shot-1", "status": "keyframe_ready"})
    queue.register_handler("stage1_keyframe", h)
    await queue.start()

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM); sock.bind(("127.0.0.1", 0)); port = sock.getsockname()[1]; sock.close()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    server_task = asyncio.create_task(server.serve())
    while not server.started: await asyncio.sleep(0.01)

    try:
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}") as client:
            lines: list[str] = []
            async with client.stream("GET", "/api/jobs/stream") as resp:
                assert resp.status_code == 200 and resp.headers["content-type"].startswith("text/event-stream")
                it = resp.aiter_lines()
                assert (await asyncio.wait_for(it.__anext__(), timeout=2.0)).startswith(":")
                job = await queue.enqueue("stage1_keyframe")

                async def read_done() -> None:
                    async for ln in it:
                        if ln:
                            lines.append(ln)
                            if any(e["event"] == "job_update" and e["data"].get("id") == job.id and e["data"].get("status") == "completed" for e in _parse_sse_events(lines)):
                                break
                await asyncio.wait_for(read_done(), timeout=3.0)

            events = _parse_sse_events(lines)
            jevs = [e["data"] for e in events if e["event"] == "job_update" and e["data"].get("id") == job.id]
            statuses = [e["status"] for e in jevs]
            assert "queued" in statuses and "running" in statuses and "completed" in statuses and any(e["progress"] == 0.5 for e in jevs)
            assert [e["data"] for e in events if e["event"] == "shot_update"] == [{"shot_id": "shot-1", "status": "keyframe_ready"}]
    finally:
        server.should_exit = True; await asyncio.wait_for(server_task, timeout=3.0); await queue.stop()
    assert len(queue._subscribers) == 0


def test_default_data_root_db_never_created(test_settings: Settings) -> None:
    default_db = Path(r"C:\Higgs_clone_data\db\higgs_clone.db")
    assert str(test_settings.db_path) != str(default_db)
    before = default_db.stat() if default_db.exists() else None
    with TestClient(create_app(test_settings)) as client:
        assert client.get("/api/jobs").status_code == 200
    assert test_settings.db_path.is_file()
    if before is None: assert not default_db.exists()
    else:
        after = default_db.stat()
        assert after.st_mtime_ns == before.st_mtime_ns and after.st_size == before.st_size
