from __future__ import annotations

import asyncio
import io
import json
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
import pytest
from PIL import Image

from app.comfy_client import (
    ComfyClient,
    ComfyExecutionError,
    ComfyInterruptedError,
)
from app.config import Settings
from app.db import get_connection, init_db
from app.main import create_app
from app.queue import GpuJobQueue


def _make_png_bytes(width: int = 64, height: int = 64, color: tuple[int, int, int] = (20, 120, 200)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color=color).save(buf, format="PNG")
    return buf.getvalue()


def _is_comfyui_reachable(url: str = "http://127.0.0.1:8188") -> bool:
    if os.environ.get("RUN_LIVE_COMFYUI") == "0":
        return False
    if os.environ.get("RUN_LIVE_COMFYUI") == "1":
        return True
    try:
        resp = httpx.get(f"{url.rstrip('/')}/system_stats", timeout=0.5)
        return resp.status_code == 200
    except Exception:
        return False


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


class StubComfyRuntime:
    """Mock ComfyUI HTTP + WebSocket backend recording submissions and serving PNGs."""

    def __init__(
        self,
        *,
        output_pngs: list[bytes] | None = None,
        fail_message: str | None = None,
        interrupt_on_wait: bool = False,
    ) -> None:
        self.output_pngs = list(output_pngs or [_make_png_bytes(1024, 576)])
        self.fail_message = fail_message
        self.interrupt_on_wait = interrupt_on_wait
        self.submitted_prompts: list[dict[str, Any]] = []
        self.uploaded_files: list[str] = []
        self.interrupt_called = asyncio.Event()
        self.prompt_started = asyncio.Event()
        self._run_count = 0

    def build_client(self, base_url: str = "http://127.0.0.1:8188") -> ComfyClient:
        runtime = self

        def http_handler(request: httpx.Request) -> httpx.Response:
            if request.method == "POST" and request.url.path == "/upload/image":
                content_disp = request.content.decode("latin-1", errors="ignore")
                name = f"uploaded_{len(runtime.uploaded_files)}.png"
                for token in content_disp.split('filename="'):
                    if '"' in token:
                        candidate = token.split('"', 1)[0]
                        if candidate:
                            name = candidate
                subfolder = "higgs_stage1" if "higgs_stage1" in content_disp else ""
                runtime.uploaded_files.append(f"{subfolder}/{name}" if subfolder else name)
                return httpx.Response(200, json={"name": name, "subfolder": subfolder, "type": "input"})

            if request.method == "POST" and request.url.path == "/prompt":
                body = json.loads(request.content.decode("utf-8"))
                runtime._run_count += 1
                prompt_id = f"prompt-{runtime._run_count}"
                runtime.submitted_prompts.append(
                    {"prompt_id": prompt_id, "prompt": body["prompt"], "client_id": body["client_id"]}
                )
                return httpx.Response(200, json={"prompt_id": prompt_id, "number": runtime._run_count})

            if request.method == "GET" and request.url.path.startswith("/history/"):
                pid = request.url.path.rsplit("/", 1)[-1]
                idx = int(pid.rsplit("-", 1)[-1]) - 1
                filename = f"stage1_out_{idx}.png"
                return httpx.Response(
                    200,
                    json={
                        pid: {
                            "outputs": {
                                "13": {
                                    "images": [
                                        {"filename": filename, "subfolder": "", "type": "output"}
                                    ]
                                }
                            }
                        }
                    },
                )

            if request.method == "GET" and request.url.path == "/view":
                filename = request.url.params.get("filename", "")
                idx = 0
                if "stage1_out_" in filename:
                    idx = int(filename.split("stage1_out_", 1)[1].split(".", 1)[0])
                png_bytes = runtime.output_pngs[min(idx, len(runtime.output_pngs) - 1)]
                return httpx.Response(200, content=png_bytes, headers={"content-type": "image/png"})

            if request.method == "POST" and request.url.path == "/interrupt":
                runtime.interrupt_called.set()
                return httpx.Response(200, json={})

            if request.method == "GET" and request.url.path == "/system_stats":
                return httpx.Response(200, json={"system": {"os": "nt"}})

            return httpx.Response(404, json={"error": f"Unhandled {request.method} {request.url.path}"})

        @asynccontextmanager
        async def ws_connect(url: str) -> AsyncIterator[FakeWebSocket]:
            async def message_stream() -> AsyncIterator[str | bytes]:
                yield b"\x00\x01"
                pid = f"prompt-{runtime._run_count}"
                runtime.prompt_started.set()

                if runtime.interrupt_on_wait:
                    await runtime.interrupt_called.wait()
                    yield json.dumps({"type": "execution_interrupted", "data": {"prompt_id": pid}})
                    return

                if runtime.fail_message is not None:
                    yield json.dumps(
                        {
                            "type": "execution_error",
                            "data": {"prompt_id": pid, "exception_message": runtime.fail_message},
                        }
                    )
                    return

                yield json.dumps({"type": "progress", "data": {"value": 1, "max": 2, "prompt_id": pid}})
                yield json.dumps({"type": "progress", "data": {"value": 2, "max": 2, "prompt_id": pid}})
                yield json.dumps({"type": "execution_success", "data": {"prompt_id": pid}})

            class _StreamWS:
                async def __aenter__(self) -> _StreamWS:
                    return self

                async def __aexit__(self, exc_type, exc, tb) -> None:
                    return None

                def __aiter__(self) -> AsyncIterator[str | bytes]:
                    return message_stream()

            yield _StreamWS()  # type: ignore[misc]

        return ComfyClient(
            base_url=base_url,
            http_transport=httpx.MockTransport(http_handler),
            ws_connect=ws_connect,
        )


def _setup_app_with_runtime(
    test_settings: Settings,
    runtime: StubComfyRuntime | None = None,
) -> tuple[Any, GpuJobQueue, StubComfyRuntime]:
    test_settings.ensure_data_dirs()
    init_db(test_settings.db_path)

    rt = runtime or StubComfyRuntime()
    comfy = rt.build_client(test_settings.COMFYUI_URL)

    app = create_app(test_settings)
    app.state.comfy_client = comfy
    queue = GpuJobQueue(db_path=test_settings.db_path, comfy_client=comfy)
    app.state.job_queue = queue

    from app.stage1 import make_stage1_handler

    queue.register_handler("stage1_keyframe", make_stage1_handler(test_settings))
    return app, queue, rt


async def _create_shot_fixtures(
    client: httpx.AsyncClient,
    *,
    with_character: bool = True,
    with_location: bool = True,
    seed: int | None = 4242,
) -> dict[str, str]:
    proj_resp = await client.post("/api/projects", json={"name": "Test Film", "description": "Stage 1"})
    assert proj_resp.status_code == 201
    project_id = proj_resp.json()["id"]

    character_id = None
    if with_character:
        char_resp = await client.post(
            "/api/characters",
            data={"name": "Maya", "prompt_tokens": "woman in red jacket", "face_weight": "0.85"},
            files=[("files", ("maya.png", _make_png_bytes(128, 128, (200, 40, 40)), "image/png"))],
        )
        assert char_resp.status_code == 201
        character_id = char_resp.json()["id"]

    location_id = None
    if with_location:
        loc_resp = await client.post(
            "/api/locations",
            data={"name": "Cyber Diner", "prompt_tokens": "neon diner interior", "scene_weight": "0.65"},
            files={"file": ("diner.png", _make_png_bytes(128, 72, (40, 40, 200)), "image/png")},
        )
        assert loc_resp.status_code == 201
        location_id = loc_resp.json()["id"]

    shot_resp = await client.post(
        f"/api/projects/{project_id}/shots",
        json={
            "order_index": 0,
            "prompt": "medium shot of Maya in the neon diner",
            "negative_prompt": "blurry, deformed",
            "character_id": character_id,
            "location_id": location_id,
            "seed": seed,
        },
    )
    assert shot_resp.status_code == 201
    return {
        "project_id": project_id,
        "shot_id": shot_resp.json()["id"],
        "character_id": character_id or "",
        "location_id": location_id or "",
    }


@pytest.mark.asyncio
async def test_generate_keyframe_start_only_no_body_and_empty_body(test_settings: Settings) -> None:
    start_png = _make_png_bytes(1024, 576, (10, 180, 90))
    app, queue, rt = _setup_app_with_runtime(
        test_settings, StubComfyRuntime(output_pngs=[start_png])
    )
    sub_q = queue.subscribe()
    await queue.start()
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            ids = await _create_shot_fixtures(client)
            shot_id = ids["shot_id"]
            project_id = ids["project_id"]

            # No body at all should default to start-frame only
            resp = await client.post(f"/api/shots/{shot_id}/generate-keyframe")
            assert resp.status_code == 202
            job = resp.json()
            assert job["stage"] == "stage1_keyframe"
            assert job["shot_id"] == shot_id
            assert job["project_id"] == project_id

            await asyncio.wait_for(queue.join(), timeout=3.0)

            assert len(rt.submitted_prompts) == 1
            assert len(rt.uploaded_files) >= 2
            wf = rt.submitted_prompts[0]["prompt"]
            assert "woman in red jacket" in wf["8"]["inputs"]["text"]
            assert "medium shot of Maya in the neon diner" in wf["8"]["inputs"]["text"]
            assert "neon diner interior" in wf["8"]["inputs"]["text"]
            assert wf["9"]["inputs"]["text"] == "blurry, deformed"
            assert wf["11"]["inputs"]["seed"] == 4242
            assert wf["5"]["inputs"]["weight"] == 0.85
            assert wf["7"]["inputs"]["weight"] == 0.65
            assert wf["2"]["inputs"]["image"] == f"higgs_stage1/char_{ids['character_id']}.png"
            assert wf["3"]["inputs"]["image"] == f"higgs_stage1/loc_{ids['location_id']}.png"

            # Verify PNG saved to DATA_ROOT/media/keyframes/{shot_id}_start.png
            expected_file = test_settings.keyframes_dir / f"{shot_id}_start.png"
            assert expected_file.is_file()
            assert expected_file.read_bytes() == start_png
            assert not (test_settings.keyframes_dir / f"{shot_id}_end.png").exists()

            # Verify shot updated in DB and readable via project endpoint
            proj_detail = await client.get(f"/api/projects/{project_id}")
            assert proj_detail.status_code == 200
            shot_data = proj_detail.json()["shots"][0]
            assert shot_data["status"] == "keyframe_ready"
            assert shot_data["start_frame_path"] == f"keyframes/{shot_id}_start.png"
            assert shot_data["end_frame_path"] is None

            # Verify /media/ serves the generated keyframe
            media_resp = await client.get(f"/media/{shot_data['start_frame_path']}")
            assert media_resp.status_code == 200
            assert media_resp.content == start_png

            # Regenerate with explicit empty JSON {} from keyframe_ready
            resp_regen = await client.post(f"/api/shots/{shot_id}/generate-keyframe", json={})
            assert resp_regen.status_code == 202
            await asyncio.wait_for(queue.join(), timeout=3.0)
            assert len(rt.submitted_prompts) == 2

            # Verify SSE shot_update events emitted
            events: list[dict[str, Any]] = []
            while not sub_q.empty():
                events.append(sub_q.get_nowait())
            shot_updates = [e["data"] for e in events if e["event"] == "shot_update"]
            assert any(u["shot_id"] == shot_id and u["status"] == "keyframe_pending" for u in shot_updates)
            assert any(u["shot_id"] == shot_id and u["status"] == "keyframe_ready" for u in shot_updates)
    finally:
        queue.unsubscribe(sub_q)
        await queue.stop()


@pytest.mark.asyncio
async def test_generate_keyframe_with_optional_end_frame_and_clear_on_regen(
    test_settings: Settings,
) -> None:
    start_png = _make_png_bytes(1024, 576, (10, 20, 30))
    end_png = _make_png_bytes(1024, 576, (210, 220, 230))
    app, queue, rt = _setup_app_with_runtime(
        test_settings, StubComfyRuntime(output_pngs=[start_png, end_png, start_png])
    )
    await queue.start()
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            ids = await _create_shot_fixtures(client, with_character=False, with_location=False)
            shot_id = ids["shot_id"]
            project_id = ids["project_id"]

            resp = await client.post(
                f"/api/shots/{shot_id}/generate-keyframe",
                json={
                    "include_end_frame": True,
                    "end_frame_prompt": "close up reaction shot",
                    "end_frame_seed": 9001,
                },
            )
            assert resp.status_code == 202
            await asyncio.wait_for(queue.join(), timeout=3.0)

            assert len(rt.submitted_prompts) == 2
            start_wf = rt.submitted_prompts[0]["prompt"]
            end_wf = rt.submitted_prompts[1]["prompt"]
            assert "2" not in start_wf and "4" not in start_wf and "5" not in start_wf
            assert "3" not in start_wf and "6" not in start_wf and "7" not in start_wf
            assert end_wf["8"]["inputs"]["text"] == "close up reaction shot"
            assert end_wf["11"]["inputs"]["seed"] == 9001
            assert (test_settings.keyframes_dir / f"{shot_id}_start.png").read_bytes() == start_png
            assert (test_settings.keyframes_dir / f"{shot_id}_end.png").read_bytes() == end_png

            proj_detail = await client.get(f"/api/projects/{project_id}")
            shot_data = proj_detail.json()["shots"][0]
            assert shot_data["status"] == "keyframe_ready"
            assert shot_data["start_frame_path"] == f"keyframes/{shot_id}_start.png"
            assert shot_data["end_frame_path"] == f"keyframes/{shot_id}_end.png"

            # Regenerating without end frame clears end_frame_path
            resp2 = await client.post(
                f"/api/shots/{shot_id}/generate-keyframe",
                json={"include_end_frame": False},
            )
            assert resp2.status_code == 202
            await asyncio.wait_for(queue.join(), timeout=3.0)

            proj_detail2 = await client.get(f"/api/projects/{project_id}")
            shot_data2 = proj_detail2.json()["shots"][0]
            assert shot_data2["end_frame_path"] is None
    finally:
        await queue.stop()


@pytest.mark.asyncio
async def test_approve_keyframe_and_state_machine_validation(test_settings: Settings) -> None:
    app, queue, _rt = _setup_app_with_runtime(test_settings)
    await queue.start()
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            # Missing shot returns 404 for both endpoints
            assert (await client.post("/api/shots/missing/generate-keyframe")).status_code == 404
            assert (await client.post("/api/shots/missing/approve-keyframe")).status_code == 404

            ids = await _create_shot_fixtures(client)
            shot_id = ids["shot_id"]

            # Approving a draft shot must return 400
            bad_approve = await client.post(f"/api/shots/{shot_id}/approve-keyframe")
            assert bad_approve.status_code == 400

            # Invalid active states cannot trigger generate-keyframe
            conn = get_connection(test_settings.db_path)
            try:
                for active_state in ("keyframe_pending", "animating"):
                    conn.execute(
                        "UPDATE shots SET status = ? WHERE id = ?",
                        (active_state, shot_id),
                    )
                    conn.commit()
                    res = await client.post(f"/api/shots/{shot_id}/generate-keyframe")
                    assert res.status_code in (400, 409)

                    bad_app = await client.post(f"/api/shots/{shot_id}/approve-keyframe")
                    assert bad_app.status_code == 400

                conn.execute("UPDATE shots SET status = 'failed' WHERE id = ?", (shot_id,))
                conn.commit()
                assert (await client.post(f"/api/shots/{shot_id}/approve-keyframe")).status_code == 400
            finally:
                conn.close()

            # Failed shot can retry generate-keyframe -> keyframe_ready -> keyframe_approved
            gen_res = await client.post(f"/api/shots/{shot_id}/generate-keyframe")
            assert gen_res.status_code == 202
            await asyncio.wait_for(queue.join(), timeout=3.0)

            app_res = await client.post(f"/api/shots/{shot_id}/approve-keyframe")
            assert app_res.status_code == 200
            assert app_res.json()["status"] == "keyframe_approved"

            # Approving an already approved shot is idempotent
            app_res2 = await client.post(f"/api/shots/{shot_id}/approve-keyframe")
            assert app_res2.status_code == 200
            assert app_res2.json()["status"] == "keyframe_approved"

            # Approved shot can be regenerated back to keyframe_pending -> keyframe_ready
            regen_res = await client.post(f"/api/shots/{shot_id}/generate-keyframe")
            assert regen_res.status_code == 202
            await asyncio.wait_for(queue.join(), timeout=3.0)

            proj_detail = await client.get(f"/api/projects/{ids['project_id']}")
            assert proj_detail.json()["shots"][0]["status"] == "keyframe_ready"
    finally:
        await queue.stop()


@pytest.mark.asyncio
async def test_stage1_worker_error_and_interrupt_sets_shot_failed(
    test_settings: Settings,
) -> None:
    # 1. Execution error
    err_runtime = StubComfyRuntime(fail_message="SDXL OOM during sampling")
    app, queue, _ = _setup_app_with_runtime(test_settings, err_runtime)
    await queue.start()
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            ids = await _create_shot_fixtures(client, with_character=False, with_location=False)
            shot_id = ids["shot_id"]

            res = await client.post(f"/api/shots/{shot_id}/generate-keyframe")
            assert res.status_code == 202
            job_id = res.json()["id"]
            await asyncio.wait_for(queue.join(), timeout=3.0)

            job_row = queue.get_job(job_id)
            assert job_row is not None
            assert job_row.status == "failed"
            assert "SDXL OOM" in (job_row.error_message or "")

            proj = (await client.get(f"/api/projects/{ids['project_id']}")).json()
            assert proj["shots"][0]["status"] == "failed"
    finally:
        await queue.stop()

    # 2. Interrupt / cancellation
    int_runtime = StubComfyRuntime(interrupt_on_wait=True)
    app2, queue2, _ = _setup_app_with_runtime(test_settings, int_runtime)
    await queue2.start()
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app2),
            base_url="http://testserver",
        ) as client:
            ids = await _create_shot_fixtures(client, with_character=False, with_location=False)
            shot_id = ids["shot_id"]

            res = await client.post(f"/api/shots/{shot_id}/generate-keyframe")
            assert res.status_code == 202
            job_id = res.json()["id"]

            await asyncio.wait_for(int_runtime.prompt_started.wait(), timeout=2.0)
            cancel_res = await client.post(f"/api/jobs/{job_id}/cancel")
            assert cancel_res.status_code == 200
            await asyncio.wait_for(int_runtime.interrupt_called.wait(), timeout=2.0)
            await asyncio.wait_for(queue2.join(), timeout=3.0)

            job_row = queue2.get_job(job_id)
            assert job_row is not None
            assert job_row.status == "cancelled"

            proj = (await client.get(f"/api/projects/{ids['project_id']}")).json()
            assert proj["shots"][0]["status"] == "failed"
    finally:
        await queue2.stop()


def test_create_app_registers_stage1_handler(test_settings: Settings) -> None:
    from fastapi.testclient import TestClient

    app = create_app(test_settings)
    with TestClient(app):
        assert "stage1_keyframe" in app.state.job_queue._handlers


@pytest.mark.live_comfyui
@pytest.mark.skipif(
    not _is_comfyui_reachable(),
    reason="Live ComfyUI server is not running on 127.0.0.1:8188",
)
@pytest.mark.asyncio
async def test_live_comfyui_stage1_generate_and_approve(tmp_path: Path) -> None:
    """Live integration test verifying ComfyUI generates a 1024x576 PNG and saves it."""
    live_settings = Settings(
        DATA_ROOT=tmp_path / "live_higgs_data",
        COMFYUI_URL="http://127.0.0.1:8188",
    )
    live_settings.ensure_data_dirs()
    init_db(live_settings.db_path)

    app = create_app(live_settings)
    comfy = ComfyClient(base_url=live_settings.COMFYUI_URL, timeout=120.0)
    queue = GpuJobQueue(db_path=live_settings.db_path, comfy_client=comfy)
    app.state.comfy_client = comfy
    app.state.job_queue = queue

    from app.stage1 import make_stage1_handler

    queue.register_handler("stage1_keyframe", make_stage1_handler(live_settings))
    await queue.start()
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
            timeout=120.0,
        ) as client:
            t04_char = Path(r"C:\Higgs_clone_data\comfyui\input\t04_test_char.png")
            t04_loc = Path(r"C:\Higgs_clone_data\comfyui\input\t04_test_loc.png")
            use_refs = t04_char.is_file() and t04_loc.is_file()

            proj = (await client.post("/api/projects", json={"name": "Live Stage1"})).json()
            char_id = None
            loc_id = None
            if use_refs:
                c_res = await client.post(
                    "/api/characters",
                    data={"name": "Maya", "prompt_tokens": "woman in red leather jacket", "face_weight": "0.85"},
                    files=[("files", ("char.png", t04_char.read_bytes(), "image/png"))],
                )
                assert c_res.status_code == 201
                char_id = c_res.json()["id"]

                l_res = await client.post(
                    "/api/locations",
                    data={"name": "Diner", "prompt_tokens": "retro diner interior", "scene_weight": "0.65"},
                    files={"file": ("loc.png", t04_loc.read_bytes(), "image/png")},
                )
                assert l_res.status_code == 201
                loc_id = l_res.json()["id"]

            shot = (
                await client.post(
                    f"/api/projects/{proj['id']}/shots",
                    json={
                        "order_index": 0,
                        "prompt": "cinematic medium shot in a retro diner, warm amber lighting, 35mm film still",
                        "negative_prompt": "blurry, deformed, watermark",
                        "character_id": char_id,
                        "location_id": loc_id,
                        "seed": 4242,
                    },
                )
            ).json()
            shot_id = shot["id"]

            gen_res = await client.post(f"/api/shots/{shot_id}/generate-keyframe")
            assert gen_res.status_code == 202
            job_id = gen_res.json()["id"]

            await asyncio.wait_for(queue.join(), timeout=120.0)

            job_row = queue.get_job(job_id)
            assert job_row is not None and job_row.status == "completed", f"Job failed: {job_row}"

            keyframe_file = live_settings.keyframes_dir / f"{shot_id}_start.png"
            assert keyframe_file.is_file()
            with Image.open(keyframe_file) as im:
                assert im.format == "PNG"
                assert im.size == (1024, 576)

            app_res = await client.post(f"/api/shots/{shot_id}/approve-keyframe")
            assert app_res.status_code == 200
            assert app_res.json()["status"] == "keyframe_approved"
    finally:
        await queue.stop()
