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
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.comfy_client import (
    ComfyClient,
    ComfyExecutionError,
    ComfyInterruptedError,
)
from app.config import Settings
from app.db import get_connection, init_db
from app.main import create_app
from app.queue import GpuJobQueue, JobContext
from app.routers.jobs import router as jobs_router


class FakeWebSocket:
    """Async-iterable fake WebSocket yielding preset frames."""

    def __init__(self, messages: list[str | bytes]) -> None:
        self._messages = list(messages)

    async def __aenter__(self) -> FakeWebSocket:
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        return None

    def __aiter__(self) -> AsyncIterator[str | bytes]:
        return self._iter()

    async def _iter(self) -> AsyncIterator[str | bytes]:
        for msg in self._messages:
            await asyncio.sleep(0)
            yield msg


def _parse_sse_events(lines: list[str]) -> list[dict[str, Any]]:
    """Parse SSE event/data line pairs into structured dicts."""
    events: list[dict[str, Any]] = []
    current_event: str | None = None
    for line in lines:
        if line.startswith("event:"):
            current_event = line.split(":", 1)[1].strip()
        elif line.startswith("data:"):
            raw_json = line.split(":", 1)[1].strip()
            events.append(
                {
                    "event": current_event or "message",
                    "data": json.loads(raw_json),
                }
            )
            current_event = None
    return events


@pytest.mark.asyncio
async def test_comfy_client_http_endpoints() -> None:
    recorded_requests: list[tuple[str, str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8")) if request.content else None
        recorded_requests.append((request.method, request.url.path, body))
        if request.method == "POST" and request.url.path == "/prompt":
            return httpx.Response(200, json={"prompt_id": "prompt-123", "number": 1})
        if request.method == "GET" and request.url.path == "/history/prompt-123":
            return httpx.Response(200, json={"prompt-123": {"outputs": {"7": {"images": []}}}})
        if request.method == "POST" and request.url.path == "/interrupt":
            return httpx.Response(200, json={})
        if request.method == "GET" and request.url.path == "/system_stats":
            return httpx.Response(200, json={"system": {"os": "nt"}})
        return httpx.Response(404, json={"error": "not found"})

    transport = httpx.MockTransport(handler)
    client = ComfyClient(base_url="http://127.0.0.1:8188", http_transport=transport)

    prompt_id = await client.submit_prompt({"1": {"class_type": "KSampler"}}, "cid-abc")
    history = await client.get_history("prompt-123")
    await client.interrupt()
    stats = await client.get_system_stats()

    assert prompt_id == "prompt-123"
    assert history == {"prompt-123": {"outputs": {"7": {"images": []}}}}
    assert stats == {"system": {"os": "nt"}}
    assert recorded_requests == [
        ("POST", "/prompt", {"prompt": {"1": {"class_type": "KSampler"}}, "client_id": "cid-abc"}),
        ("GET", "/history/prompt-123", None),
        ("POST", "/interrupt", None),
        ("GET", "/system_stats", None),
    ]


@pytest.mark.asyncio
async def test_comfy_client_ws_progress_and_success() -> None:
    captured_urls: list[str] = []
    progress_updates: list[float] = []

    messages: list[str | bytes] = [
        b"\x00\x01\x02preview_bytes",
        json.dumps({"type": "progress", "data": {"value": 1, "max": 4, "prompt_id": "other-prompt"}}),
        json.dumps({"type": "progress", "data": {"value": 2, "max": 4, "prompt_id": "p-1"}}),
        json.dumps({"type": "progress", "data": {"value": 4, "max": 4, "prompt_id": "p-1"}}),
        json.dumps({"type": "execution_success", "data": {"prompt_id": "p-1"}}),
    ]

    @asynccontextmanager
    async def fake_ws_connect(url: str) -> AsyncIterator[FakeWebSocket]:
        captured_urls.append(url)
        async with FakeWebSocket(messages) as ws:
            yield ws

    client = ComfyClient(base_url="http://127.0.0.1:8188", ws_connect=fake_ws_connect)

    async def on_progress(pct: float, _data: dict[str, Any]) -> None:
        progress_updates.append(pct)

    result = await client.listen_progress("client-xyz", "p-1", on_progress=on_progress)

    assert captured_urls == ["ws://127.0.0.1:8188/ws?clientId=client-xyz"]
    assert progress_updates == [0.5, 1.0]
    assert result["prompt_id"] == "p-1"


@pytest.mark.asyncio
async def test_comfy_client_ws_error_and_interrupted() -> None:
    @asynccontextmanager
    async def error_ws_connect(url: str) -> AsyncIterator[FakeWebSocket]:
        async with FakeWebSocket(
            [
                json.dumps(
                    {
                        "type": "execution_error",
                        "data": {"prompt_id": "p-err", "exception_message": "Out of memory"},
                    }
                )
            ]
        ) as ws:
            yield ws

    client_err = ComfyClient(base_url="http://127.0.0.1:8188", ws_connect=error_ws_connect)
    with pytest.raises(ComfyExecutionError, match="Out of memory"):
        await client_err.listen_progress("c1", "p-err")

    @asynccontextmanager
    async def interrupt_ws_connect(url: str) -> AsyncIterator[FakeWebSocket]:
        async with FakeWebSocket(
            [json.dumps({"type": "execution_interrupted", "data": {"prompt_id": "p-int"}})]
        ) as ws:
            yield ws

    client_int = ComfyClient(base_url="http://127.0.0.1:8188", ws_connect=interrupt_ws_connect)
    with pytest.raises(ComfyInterruptedError):
        await client_int.listen_progress("c1", "p-int")


@pytest.mark.asyncio
async def test_comfy_client_run_prompt_and_http_error() -> None:
    def ok_handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/prompt":
            return httpx.Response(200, json={"prompt_id": "p-run"})
        return httpx.Response(500, json={"error": "server error"})

    @asynccontextmanager
    async def ok_ws_connect(url: str) -> AsyncIterator[FakeWebSocket]:
        assert "clientId=cid-run" in url
        async with FakeWebSocket(
            [
                json.dumps({"type": "progress", "data": {"value": 1, "max": 2, "prompt_id": "p-run"}}),
                json.dumps({"type": "execution_success", "data": {"prompt_id": "p-run"}}),
            ]
        ) as ws:
            yield ws

    seen_progress: list[float] = []
    client = ComfyClient(
        base_url="http://127.0.0.1:8188",
        http_transport=httpx.MockTransport(ok_handler),
        ws_connect=ok_ws_connect,
    )
    prompt_id, result = await client.run_prompt(
        {"1": {}},
        client_id="cid-run",
        on_progress=lambda pct, _d: seen_progress.append(pct),
    )
    assert prompt_id == "p-run"
    assert result == {"prompt_id": "p-run"}
    assert seen_progress == [0.5]

    with pytest.raises(Exception, match="500"):
        await client.get_system_stats()


@pytest.mark.asyncio
async def test_queue_strict_fifo_single_active_job(test_settings: Settings) -> None:
    test_settings.ensure_data_dirs()
    init_db(test_settings.db_path)

    comfy = ComfyClient(base_url=test_settings.COMFYUI_URL)
    queue = GpuJobQueue(db_path=test_settings.db_path, comfy_client=comfy)

    active_count = 0
    max_concurrent = 0
    execution_log: list[tuple[str, str]] = []

    async def stage1_handler(ctx: JobContext) -> None:
        nonlocal active_count, max_concurrent
        active_count += 1
        max_concurrent = max(max_concurrent, active_count)
        execution_log.append(("start", ctx.job_id))
        await ctx.update_progress(0.5, comfy_prompt_id=f"comfy-{ctx.job_id}")
        await asyncio.sleep(0.03)
        execution_log.append(("end", ctx.job_id))
        active_count -= 1

    queue.register_handler("stage1_keyframe", stage1_handler)
    await queue.start()
    try:
        job1 = await queue.enqueue("stage1_keyframe")
        job2 = await queue.enqueue("stage1_keyframe")
        job3 = await queue.enqueue("stage1_keyframe")

        await asyncio.wait_for(queue.join(), timeout=2.0)

        assert max_concurrent == 1
        assert execution_log == [
            ("start", job1.id),
            ("end", job1.id),
            ("start", job2.id),
            ("end", job2.id),
            ("start", job3.id),
            ("end", job3.id),
        ]

        conn = get_connection(test_settings.db_path)
        try:
            rows = conn.execute("SELECT * FROM jobs ORDER BY rowid ASC").fetchall()
        finally:
            conn.close()

        assert len(rows) == 3
        for row in rows:
            assert row["status"] == "completed"
            assert row["progress"] == 1.0
            assert row["comfy_prompt_id"] == f"comfy-{row['id']}"
            assert row["started_at"] is not None
            assert row["completed_at"] is not None
    finally:
        await queue.stop()


@pytest.mark.asyncio
async def test_queue_failure_saves_error_message_and_continues(test_settings: Settings) -> None:
    test_settings.ensure_data_dirs()
    init_db(test_settings.db_path)

    comfy = ComfyClient(base_url=test_settings.COMFYUI_URL)
    queue = GpuJobQueue(db_path=test_settings.db_path, comfy_client=comfy)

    async def stage_handler(ctx: JobContext) -> None:
        if ctx.payload.get("should_fail"):
            raise RuntimeError("ROCm VRAM allocation failed")
        await ctx.update_progress(1.0)

    queue.register_handler("stage1_keyframe", stage_handler)
    await queue.start()
    try:
        bad_job = await queue.enqueue("stage1_keyframe", payload={"should_fail": True})
        good_job = await queue.enqueue("stage1_keyframe", payload={"should_fail": False})

        await asyncio.wait_for(queue.join(), timeout=2.0)

        bad_row = queue.get_job(bad_job.id)
        good_row = queue.get_job(good_job.id)
        assert bad_row is not None and bad_row.status == "failed"
        assert bad_row.error_message == "ROCm VRAM allocation failed"
        assert bad_row.completed_at is not None
        assert good_row is not None and good_row.status == "completed"
    finally:
        await queue.stop()


@pytest.mark.asyncio
async def test_queue_cancel_queued_job_skips_execution(test_settings: Settings) -> None:
    test_settings.ensure_data_dirs()
    init_db(test_settings.db_path)

    interrupt_calls = 0

    def http_handler(request: httpx.Request) -> httpx.Response:
        nonlocal interrupt_calls
        if request.url.path == "/interrupt":
            interrupt_calls += 1
            return httpx.Response(200, json={})
        return httpx.Response(404)

    comfy = ComfyClient(
        base_url=test_settings.COMFYUI_URL,
        http_transport=httpx.MockTransport(http_handler),
    )
    queue = GpuJobQueue(db_path=test_settings.db_path, comfy_client=comfy)

    gate = asyncio.Event()
    started = asyncio.Event()
    executed_ids: list[str] = []

    async def stage_handler(ctx: JobContext) -> None:
        executed_ids.append(ctx.job_id)
        if ctx.payload.get("wait"):
            started.set()
            await gate.wait()

    queue.register_handler("stage2_animate", stage_handler)
    await queue.start()
    try:
        job1 = await queue.enqueue("stage2_animate", payload={"wait": True})
        await asyncio.wait_for(started.wait(), timeout=1.0)

        job2 = await queue.enqueue("stage2_animate", payload={"wait": False})
        cancelled = await queue.cancel_job(job2.id)
        assert cancelled is not None
        assert cancelled.status == "cancelled"

        gate.set()
        await asyncio.wait_for(queue.join(), timeout=2.0)

        assert executed_ids == [job1.id]
        assert interrupt_calls == 0
        job2_final = queue.get_job(job2.id)
        assert job2_final is not None and job2_final.status == "cancelled"
    finally:
        await queue.stop()


@pytest.mark.asyncio
async def test_queue_cancel_running_job_calls_interrupt(test_settings: Settings) -> None:
    test_settings.ensure_data_dirs()
    init_db(test_settings.db_path)

    interrupt_called = asyncio.Event()

    def http_handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/interrupt":
            interrupt_called.set()
            return httpx.Response(200, json={})
        return httpx.Response(404)

    comfy = ComfyClient(
        base_url=test_settings.COMFYUI_URL,
        http_transport=httpx.MockTransport(http_handler),
    )
    queue = GpuJobQueue(db_path=test_settings.db_path, comfy_client=comfy)

    running_started = asyncio.Event()
    executed_ids: list[str] = []

    async def stage_handler(ctx: JobContext) -> None:
        executed_ids.append(ctx.job_id)
        if ctx.payload.get("interruptible"):
            running_started.set()
            await ctx.cancel_event.wait()
            raise ComfyInterruptedError("Interrupted by cancel")

    queue.register_handler("stage2_animate", stage_handler)
    await queue.start()
    try:
        job1 = await queue.enqueue("stage2_animate", payload={"interruptible": True})
        job2 = await queue.enqueue("stage2_animate", payload={"interruptible": False})

        await asyncio.wait_for(running_started.wait(), timeout=1.0)
        await queue.cancel_job(job1.id)
        await asyncio.wait_for(interrupt_called.wait(), timeout=1.0)
        await asyncio.wait_for(queue.join(), timeout=2.0)

        job1_final = queue.get_job(job1.id)
        job2_final = queue.get_job(job2.id)
        assert job1_final is not None and job1_final.status == "cancelled"
        assert job2_final is not None and job2_final.status == "completed"
        assert executed_ids == [job1.id, job2.id]
    finally:
        await queue.stop()


def _build_test_app(
    test_settings: Settings,
    *,
    http_handler: Any = None,
) -> tuple[FastAPI, GpuJobQueue]:
    test_settings.ensure_data_dirs()
    init_db(test_settings.db_path)

    transport = httpx.MockTransport(http_handler) if http_handler else None
    comfy = ComfyClient(base_url=test_settings.COMFYUI_URL, http_transport=transport)
    queue = GpuJobQueue(db_path=test_settings.db_path, comfy_client=comfy)

    app = create_app(test_settings)
    app.include_router(jobs_router)
    app.state.settings = test_settings
    app.state.comfy_client = comfy
    app.state.job_queue = queue
    return app, queue


@pytest.mark.asyncio
async def test_jobs_router_list_and_cancel_endpoints(test_settings: Settings) -> None:
    app, queue = _build_test_app(test_settings)

    gate = asyncio.Event()
    started = asyncio.Event()

    async def stage_handler(ctx: JobContext) -> None:
        if ctx.payload.get("wait"):
            started.set()
            await gate.wait()

    queue.register_handler("stage1_keyframe", stage_handler)
    await queue.start()
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            job1 = await queue.enqueue("stage1_keyframe", payload={"wait": True})
            await asyncio.wait_for(started.wait(), timeout=1.0)
            job2 = await queue.enqueue("stage1_keyframe", payload={"wait": False})

            resp_list = await client.get("/api/jobs")
            assert resp_list.status_code == 200
            listed = resp_list.json()
            assert {item["id"] for item in listed} == {job1.id, job2.id}

            resp_cancel = await client.post(f"/api/jobs/{job2.id}/cancel")
            assert resp_cancel.status_code == 200
            assert resp_cancel.json()["status"] == "cancelled"

            resp_missing = await client.post("/api/jobs/does-not-exist/cancel")
            assert resp_missing.status_code == 404

            gate.set()
            await asyncio.wait_for(queue.join(), timeout=2.0)

            resp_terminal = await client.post(f"/api/jobs/{job1.id}/cancel")
            assert resp_terminal.status_code == 409

            # Filter by status
            resp_filtered = await client.get("/api/jobs", params={"status": "cancelled"})
            assert resp_filtered.status_code == 200
            assert [j["id"] for j in resp_filtered.json()] == [job2.id]
    finally:
        await queue.stop()


@pytest.mark.asyncio
async def test_jobs_router_cancel_running_and_project_filter(test_settings: Settings) -> None:
    interrupt_called = asyncio.Event()

    def http_handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/interrupt":
            interrupt_called.set()
            return httpx.Response(200, json={})
        return httpx.Response(404)

    app, queue = _build_test_app(test_settings, http_handler=http_handler)

    conn = get_connection(test_settings.db_path)
    try:
        conn.execute("INSERT INTO projects (id, name) VALUES ('proj-1', 'Project 1')")
        conn.execute(
            "INSERT INTO shots (id, project_id, order_index, prompt) VALUES ('shot-1', 'proj-1', 0, 'test')"
        )
        conn.commit()
    finally:
        conn.close()

    running = asyncio.Event()

    async def stage_handler(ctx: JobContext) -> None:
        running.set()
        await ctx.cancel_event.wait()
        raise ComfyInterruptedError("Interrupted")

    queue.register_handler("stage1_keyframe", stage_handler)
    await queue.start()
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            job = await queue.enqueue("stage1_keyframe", shot_id="shot-1", project_id="proj-1")
            await asyncio.wait_for(running.wait(), timeout=1.0)

            resp = await client.post(f"/api/jobs/{job.id}/cancel")
            assert resp.status_code == 200
            await asyncio.wait_for(interrupt_called.wait(), timeout=1.0)
            await asyncio.wait_for(queue.join(), timeout=2.0)

            resp_proj = await client.get("/api/jobs", params={"project_id": "proj-1"})
            assert resp_proj.status_code == 200
            rows = resp_proj.json()
            assert len(rows) == 1
            assert rows[0]["id"] == job.id
            assert rows[0]["status"] == "cancelled"
    finally:
        await queue.stop()


@pytest.mark.asyncio
async def test_jobs_sse_stream_emits_live_events(test_settings: Settings) -> None:
    app, queue = _build_test_app(test_settings)

    async def stage_handler(ctx: JobContext) -> None:
        await ctx.update_progress(0.5)
        await ctx.emit_event("shot_update", {"shot_id": "shot-1", "status": "keyframe_ready"})

    queue.register_handler("stage1_keyframe", stage_handler)
    await queue.start()

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()

    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    server = uvicorn.Server(config)
    server_task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.01)

    try:
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}") as client:
            collected_lines: list[str] = []

            async with client.stream("GET", "/api/jobs/stream") as response:
                assert response.status_code == 200
                assert response.headers["content-type"].startswith("text/event-stream")

                line_iter = response.aiter_lines()
                first_line = await asyncio.wait_for(line_iter.__anext__(), timeout=2.0)
                assert first_line.startswith(":")

                job = await queue.enqueue("stage1_keyframe")

                async def read_until_completed() -> None:
                    async for line in line_iter:
                        if line:
                            collected_lines.append(line)
                            parsed = _parse_sse_events(collected_lines)
                            if any(
                                ev["event"] == "job_update"
                                and ev["data"].get("id") == job.id
                                and ev["data"].get("status") == "completed"
                                for ev in parsed
                            ):
                                break

                await asyncio.wait_for(read_until_completed(), timeout=3.0)

            events = _parse_sse_events(collected_lines)
            job_events = [
                ev["data"]
                for ev in events
                if ev["event"] == "job_update" and ev["data"].get("id") == job.id
            ]
            statuses = [ev["status"] for ev in job_events]
            assert "queued" in statuses
            assert "running" in statuses
            assert "completed" in statuses
            assert any(ev["progress"] == 0.5 for ev in job_events)

            shot_events = [ev["data"] for ev in events if ev["event"] == "shot_update"]
            assert shot_events == [{"shot_id": "shot-1", "status": "keyframe_ready"}]
    finally:
        server.should_exit = True
        await asyncio.wait_for(server_task, timeout=3.0)
        await queue.stop()
    assert len(queue._subscribers) == 0


def test_default_data_root_db_never_created(test_settings: Settings) -> None:
    default_db = Path(r"C:\Higgs_clone_data\db\higgs_clone.db")
    assert str(test_settings.db_path) != str(default_db)
    before_stat = default_db.stat() if default_db.exists() else None

    app = create_app(test_settings)
    with TestClient(app) as client:
        assert client.get("/api/jobs").status_code == 200

    assert test_settings.db_path.is_file()
    if before_stat is None:
        assert not default_db.exists()
    else:
        after_stat = default_db.stat()
        assert after_stat.st_mtime_ns == before_stat.st_mtime_ns
        assert after_stat.st_size == before_stat.st_size
