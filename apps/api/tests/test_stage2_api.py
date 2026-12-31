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

from app.comfy_client import ComfyClient
from app.config import Settings
from app.db import get_connection, init_db
from app.main import create_app
from app.queue import GpuJobQueue


def _make_png_bytes(width: int = 640, height: int = 360, color: tuple[int, int, int] = (30, 90, 160)) -> bytes:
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


class StubStage2ComfyRuntime:
    """Mock ComfyUI HTTP + WebSocket backend for Stage 2 Wan 2.2 video generation."""

    def __init__(
        self,
        *,
        output_mp4: bytes = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isomFAKEVIDEO",
        history_output_key: str = "gifs",
        fail_message: str | None = None,
        fail_on_view: bool = False,
        interrupt_on_wait: bool = False,
        on_prompt_submitted: Any = None,
    ) -> None:
        self.output_mp4 = output_mp4
        self.history_output_key = history_output_key
        self.fail_message = fail_message
        self.fail_on_view = fail_on_view
        self.interrupt_on_wait = interrupt_on_wait
        self.on_prompt_submitted = on_prompt_submitted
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
                subfolder = "higgs_stage2" if "higgs_stage2" in content_disp else ""
                runtime.uploaded_files.append(f"{subfolder}/{name}" if subfolder else name)
                return httpx.Response(200, json={"name": name, "subfolder": subfolder, "type": "input"})

            if request.method == "POST" and request.url.path == "/prompt":
                body = json.loads(request.content.decode("utf-8"))
                runtime._run_count += 1
                prompt_id = f"stage2-prompt-{runtime._run_count}"
                runtime.submitted_prompts.append(
                    {"prompt_id": prompt_id, "prompt": body["prompt"], "client_id": body["client_id"]}
                )
                if runtime.on_prompt_submitted is not None:
                    runtime.on_prompt_submitted(prompt_id)
                return httpx.Response(200, json={"prompt_id": prompt_id, "number": runtime._run_count})

            if request.method == "GET" and request.url.path.startswith("/history/"):
                pid = request.url.path.rsplit("/", 1)[-1]
                return httpx.Response(
                    200,
                    json={
                        pid: {
                            "outputs": {
                                "15": {
                                    runtime.history_output_key: [
                                        {
                                            "filename": f"{pid}_out.mp4",
                                            "subfolder": "",
                                            "type": "output",
                                            "format": "video/h264-mp4",
                                        }
                                    ]
                                }
                            }
                        }
                    },
                )

            if request.method == "GET" and request.url.path == "/view":
                if runtime.fail_on_view:
                    return httpx.Response(500, text="Failed to read video output")
                return httpx.Response(
                    200,
                    content=runtime.output_mp4,
                    headers={"content-type": "video/mp4"},
                )

            if request.method == "POST" and request.url.path == "/interrupt":
                runtime.interrupt_called.set()
                return httpx.Response(200, json={})

            if request.method == "GET" and request.url.path == "/system_stats":
                return httpx.Response(200, json={"system": {"os": "nt"}})

            return httpx.Response(404, json={"error": f"Unhandled {request.method} {request.url.path}"})

        @asynccontextmanager
        async def ws_connect(url: str) -> AsyncIterator[Any]:
            async def message_stream() -> AsyncIterator[str | bytes]:
                yield b"\x00\x01"
                pid = f"stage2-prompt-{runtime._run_count}"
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

                yield json.dumps({"type": "progress", "data": {"value": 2, "max": 4, "prompt_id": pid}})
                yield json.dumps({"type": "progress", "data": {"value": 4, "max": 4, "prompt_id": pid}})
                yield json.dumps({"type": "execution_success", "data": {"prompt_id": pid}})

            class _StreamWS:
                async def __aenter__(self) -> _StreamWS:
                    return self

                async def __aexit__(self, exc_type, exc, tb) -> None:
                    return None

                def __aiter__(self) -> AsyncIterator[str | bytes]:
                    return message_stream()

            yield _StreamWS()

        return ComfyClient(
            base_url=base_url,
            http_transport=httpx.MockTransport(http_handler),
            ws_connect=ws_connect,
        )


def _setup_app_with_stage2(
    test_settings: Settings,
    runtime: StubStage2ComfyRuntime | None = None,
) -> tuple[Any, GpuJobQueue, StubStage2ComfyRuntime]:
    test_settings.ensure_data_dirs()
    init_db(test_settings.db_path)

    rt = runtime or StubStage2ComfyRuntime()
    comfy = rt.build_client(test_settings.COMFYUI_URL)

    app = create_app(test_settings)
    app.state.comfy_client = comfy
    queue = GpuJobQueue(db_path=test_settings.db_path, comfy_client=comfy)
    app.state.job_queue = queue

    from app.stage2 import make_stage2_handler

    queue.register_handler("stage2_animate", make_stage2_handler(test_settings))
    return app, queue, rt


async def _create_shot_in_state(
    client: httpx.AsyncClient,
    test_settings: Settings,
    *,
    status: str = "keyframe_approved",
    with_start_file: bool = True,
    with_end_file: bool = False,
    camera_preset: str = "pan_left",
    duration_sec: int = 3,
    seed: int | None = 7001,
) -> tuple[str, str]:
    proj_resp = await client.post("/api/projects", json={"name": "Stage2 Film"})
    assert proj_resp.status_code == 201
    project_id = proj_resp.json()["id"]

    shot_resp = await client.post(
        f"/api/projects/{project_id}/shots",
        json={
            "order_index": 0,
            "prompt": "woman slowly turns toward the rain-streaked window",
            "negative_prompt": "blurry, jitter",
            "camera_preset": camera_preset,
            "duration_sec": duration_sec,
            "seed": seed,
        },
    )
    assert shot_resp.status_code == 201
    shot_id = shot_resp.json()["id"]

    start_rel: str | None = None
    end_rel: str | None = None
    test_settings.keyframes_dir.mkdir(parents=True, exist_ok=True)
    if with_start_file:
        start_rel = f"keyframes/{shot_id}_start.png"
        (test_settings.keyframes_dir / f"{shot_id}_start.png").write_bytes(_make_png_bytes())
    if with_end_file:
        end_rel = f"keyframes/{shot_id}_end.png"
        (test_settings.keyframes_dir / f"{shot_id}_end.png").write_bytes(
            _make_png_bytes(color=(180, 50, 40))
        )

    conn = get_connection(test_settings.db_path)
    try:
        conn.execute(
            """
            UPDATE shots
            SET status = ?, start_frame_path = ?, end_frame_path = ?
            WHERE id = ?
            """,
            (status, start_rel, end_rel, shot_id),
        )
        conn.commit()
    finally:
        conn.close()

    return project_id, shot_id


@pytest.mark.asyncio
async def test_animate_shot_single_frame_i2v_and_reanimate(test_settings: Settings) -> None:
    fake_mp4 = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isomSTAGE2CLIP"
    app, queue, rt = _setup_app_with_stage2(
        test_settings, StubStage2ComfyRuntime(output_mp4=fake_mp4)
    )
    sub_q = queue.subscribe()
    await queue.start()
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            project_id, shot_id = await _create_shot_in_state(
                client,
                test_settings,
                status="keyframe_approved",
                with_start_file=True,
                with_end_file=False,
                camera_preset="pan_left",
                duration_sec=3,
                seed=7001,
            )

            resp = await client.post(f"/api/shots/{shot_id}/animate")
            assert resp.status_code == 202
            job = resp.json()
            assert job["stage"] == "stage2_animate"
            assert job["shot_id"] == shot_id
            assert job["project_id"] == project_id

            await asyncio.wait_for(queue.join(), timeout=3.0)

            assert len(rt.submitted_prompts) == 1
            assert rt.uploaded_files == [f"higgs_stage2/shot_{shot_id}_start.png"]
            wf = rt.submitted_prompts[0]["prompt"]
            assert wf["11"]["class_type"] == "WanImageToVideo"
            assert wf["11"]["inputs"]["width"] == 640
            assert wf["11"]["inputs"]["height"] == 360
            assert wf["11"]["inputs"]["length"] == 49
            assert wf["10"]["inputs"]["image"] == f"higgs_stage2/shot_{shot_id}_start.png"
            assert wf["12"]["inputs"]["noise_seed"] == 7001

            clip_file = test_settings.clips_dir / f"{shot_id}.mp4"
            assert clip_file.is_file()
            assert clip_file.read_bytes() == fake_mp4
            assert list(test_settings.temp_dir.iterdir()) == []

            proj = (await client.get(f"/api/projects/{project_id}")).json()
            shot = proj["shots"][0]
            assert shot["status"] == "animated"
            assert shot["base_clip_path"] == f"clips/{shot_id}.mp4"

            # Verify /media/ serves the generated MP4 with range support
            media_resp = await client.get(
                f"/media/{shot['base_clip_path']}",
                headers={"Range": "bytes=0-15"},
            )
            assert media_resp.status_code == 206
            assert media_resp.content == fake_mp4[:16]

            # Re-animate from animated state with custom overrides
            re_resp = await client.post(
                f"/api/shots/{shot_id}/animate",
                json={"width": 832, "height": 480, "steps": 6, "cfg": 1.2, "seed": 9999},
            )
            assert re_resp.status_code == 202
            await asyncio.wait_for(queue.join(), timeout=3.0)
            assert len(rt.submitted_prompts) == 2
            wf2 = rt.submitted_prompts[1]["prompt"]
            assert wf2["11"]["inputs"]["width"] == 832
            assert wf2["11"]["inputs"]["height"] == 480
            assert wf2["12"]["inputs"]["steps"] == 6
            assert wf2["12"]["inputs"]["noise_seed"] == 9999

            events: list[dict[str, Any]] = []
            while not sub_q.empty():
                events.append(sub_q.get_nowait())
            shot_updates = [e["data"] for e in events if e["event"] == "shot_update"]
            assert any(u["shot_id"] == shot_id and u["status"] == "animating" for u in shot_updates)
            assert any(
                u["shot_id"] == shot_id
                and u["status"] == "animated"
                and u.get("base_clip_path") == f"clips/{shot_id}.mp4"
                for u in shot_updates
            )
    finally:
        queue.unsubscribe(sub_q)
        await queue.stop()


@pytest.mark.asyncio
async def test_animate_shot_flf2v_with_end_frame_and_videos_output_key(
    test_settings: Settings,
) -> None:
    fake_mp4 = b"FTYPMP4_FLF2V"
    app, queue, rt = _setup_app_with_stage2(
        test_settings,
        StubStage2ComfyRuntime(output_mp4=fake_mp4, history_output_key="videos"),
    )
    await queue.start()
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            project_id, shot_id = await _create_shot_in_state(
                client,
                test_settings,
                status="keyframe_approved",
                with_start_file=True,
                with_end_file=True,
                camera_preset="dolly_in",
                duration_sec=5,
            )

            resp = await client.post(f"/api/shots/{shot_id}/animate", json={})
            assert resp.status_code == 202
            await asyncio.wait_for(queue.join(), timeout=3.0)

            assert len(rt.submitted_prompts) == 1
            assert rt.uploaded_files == [
                f"higgs_stage2/shot_{shot_id}_start.png",
                f"higgs_stage2/shot_{shot_id}_end.png",
            ]
            wf = rt.submitted_prompts[0]["prompt"]
            assert wf["11"]["class_type"] == "WanFirstLastFrameToVideo"
            assert wf["11"]["inputs"]["length"] == 81
            assert wf["10"]["inputs"]["image"] == f"higgs_stage2/shot_{shot_id}_start.png"
            assert wf["17"]["inputs"]["image"] == f"higgs_stage2/shot_{shot_id}_end.png"

            assert (test_settings.clips_dir / f"{shot_id}.mp4").read_bytes() == fake_mp4
            proj = (await client.get(f"/api/projects/{project_id}")).json()
            assert proj["shots"][0]["status"] == "animated"
    finally:
        await queue.stop()


@pytest.mark.asyncio
async def test_animate_shot_approval_gate_and_validation(test_settings: Settings) -> None:
    app, queue, _ = _setup_app_with_stage2(test_settings)
    await queue.start()
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            assert (await client.post("/api/shots/missing-shot/animate")).status_code == 404

            for unapproved in ("draft", "keyframe_pending", "keyframe_ready", "failed"):
                _pid, sid = await _create_shot_in_state(
                    client, test_settings, status=unapproved, with_start_file=True
                )
                res = await client.post(f"/api/shots/{sid}/animate")
                assert res.status_code == 400, f"Expected 400 for status {unapproved}, got {res.status_code}"

            # Currently animating returns 409
            _pid, anim_sid = await _create_shot_in_state(
                client, test_settings, status="animating", with_start_file=True
            )
            assert (await client.post(f"/api/shots/{anim_sid}/animate")).status_code == 409

            # Approved shot without start_frame_path or missing file on disk returns 400
            _pid, no_path_sid = await _create_shot_in_state(
                client, test_settings, status="keyframe_approved", with_start_file=False
            )
            assert (await client.post(f"/api/shots/{no_path_sid}/animate")).status_code == 400

            _pid, missing_file_sid = await _create_shot_in_state(
                client, test_settings, status="keyframe_approved", with_start_file=True
            )
            (test_settings.keyframes_dir / f"{missing_file_sid}_start.png").unlink()
            assert (await client.post(f"/api/shots/{missing_file_sid}/animate")).status_code == 400
    finally:
        await queue.stop()


@pytest.mark.asyncio
async def test_stage2_failure_and_cancellation_cleanup_temp_files(
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 1. ComfyUI execution_error cleans up temp files and marks shot failed
    created_partial: list[Path] = []

    def _create_partial_during_run(_prompt_id: str) -> None:
        active = queue.list_jobs(status="running")
        assert active, "Expected an active running job"
        p = test_settings.temp_dir / f"{active[0].id}_partial.mp4"
        p.write_bytes(b"partial-corrupt-mp4")
        created_partial.append(p)

    err_rt = StubStage2ComfyRuntime(
        fail_message="Wan2.2 VRAM allocation error",
        on_prompt_submitted=_create_partial_during_run,
    )
    app, queue, _ = _setup_app_with_stage2(test_settings, err_rt)
    await queue.start()
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            project_id, shot_id = await _create_shot_in_state(
                client, test_settings, status="keyframe_approved", with_start_file=True
            )
            resp = await client.post(f"/api/shots/{shot_id}/animate")
            assert resp.status_code == 202
            job_id = resp.json()["id"]

            await asyncio.wait_for(queue.join(), timeout=3.0)

            job_row = queue.get_job(job_id)
            assert job_row is not None and job_row.status == "failed"
            assert "Wan2.2 VRAM" in (job_row.error_message or "")
            assert len(created_partial) == 1
            assert not created_partial[0].exists()
            assert list(test_settings.temp_dir.iterdir()) == []
            assert not (test_settings.clips_dir / f"{shot_id}.mp4").exists()

            proj = (await client.get(f"/api/projects/{project_id}")).json()
            assert proj["shots"][0]["status"] == "failed"
    finally:
        await queue.stop()

    # 2. Download error / atomic move error cleans up real temp_clip_path and leaves clips/ clean
    view_err_rt = StubStage2ComfyRuntime(fail_on_view=True)
    app2, queue2, _ = _setup_app_with_stage2(test_settings, view_err_rt)
    await queue2.start()
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app2),
            base_url="http://testserver",
        ) as client:
            project_id, shot_id = await _create_shot_in_state(
                client, test_settings, status="keyframe_approved", with_start_file=True
            )
            resp = await client.post(f"/api/shots/{shot_id}/animate")
            assert resp.status_code == 202
            await asyncio.wait_for(queue2.join(), timeout=3.0)

            assert list(test_settings.temp_dir.iterdir()) == []
            assert not (test_settings.clips_dir / f"{shot_id}.mp4").exists()
            proj = (await client.get(f"/api/projects/{project_id}")).json()
            assert proj["shots"][0]["status"] == "failed"
    finally:
        await queue2.stop()

    # 2b. Move failure after temp_clip_path.write_bytes purges temp_clip_path
    from app import stage2 as stage2_mod

    def _boom_move(src: Path, dst: Path) -> None:
        assert src.is_file(), "Expected temp clip to be written before move"
        raise OSError("Simulated disk full during move")

    monkeypatch.setattr(stage2_mod, "_move_file_atomic", _boom_move)
    move_err_rt = StubStage2ComfyRuntime()
    app2b, queue2b, _ = _setup_app_with_stage2(test_settings, move_err_rt)
    await queue2b.start()
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app2b),
            base_url="http://testserver",
        ) as client:
            project_id, shot_id = await _create_shot_in_state(
                client, test_settings, status="keyframe_approved", with_start_file=True
            )
            resp = await client.post(f"/api/shots/{shot_id}/animate")
            assert resp.status_code == 202
            await asyncio.wait_for(queue2b.join(), timeout=3.0)

            assert list(test_settings.temp_dir.iterdir()) == []
            assert not (test_settings.clips_dir / f"{shot_id}.mp4").exists()
            proj = (await client.get(f"/api/projects/{project_id}")).json()
            assert proj["shots"][0]["status"] == "failed"
    finally:
        await queue2b.stop()
        monkeypatch.undo()

    # 3. Interrupt / cancellation cleans up temp files and marks shot failed
    int_rt = StubStage2ComfyRuntime(interrupt_on_wait=True)
    app3, queue3, _ = _setup_app_with_stage2(test_settings, int_rt)
    await queue3.start()
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app3),
            base_url="http://testserver",
        ) as client:
            project_id, shot_id = await _create_shot_in_state(
                client, test_settings, status="keyframe_approved", with_start_file=True
            )
            resp = await client.post(f"/api/shots/{shot_id}/animate")
            assert resp.status_code == 202
            job_id = resp.json()["id"]

            await asyncio.wait_for(int_rt.prompt_started.wait(), timeout=2.0)
            partial_temp = test_settings.temp_dir / f"{job_id}_{shot_id}.mp4"
            partial_temp.write_bytes(b"partial-cancelled")

            cancel_res = await client.post(f"/api/jobs/{job_id}/cancel")
            assert cancel_res.status_code == 200
            await asyncio.wait_for(int_rt.interrupt_called.wait(), timeout=2.0)
            await asyncio.wait_for(queue3.join(), timeout=3.0)

            job_row = queue3.get_job(job_id)
            assert job_row is not None and job_row.status == "cancelled"
            assert not partial_temp.exists()
            assert list(test_settings.temp_dir.iterdir()) == []
            assert not (test_settings.clips_dir / f"{shot_id}.mp4").exists()
            proj = (await client.get(f"/api/projects/{project_id}")).json()
            assert proj["shots"][0]["status"] == "failed"
    finally:
        await queue3.stop()


@pytest.mark.live_comfyui
@pytest.mark.skipif(
    not _is_comfyui_reachable(),
    reason="Live ComfyUI server is not running on 127.0.0.1:8188",
)
@pytest.mark.asyncio
async def test_live_comfyui_stage2_animate_shot(tmp_path: Path) -> None:
    """Live integration test verifying Wan 2.2 I2V animates an approved keyframe to MP4."""
    live_settings = Settings(
        DATA_ROOT=tmp_path / "live_stage2_data",
        COMFYUI_URL="http://127.0.0.1:8188",
    )
    live_settings.ensure_data_dirs()
    init_db(live_settings.db_path)

    app = create_app(live_settings)
    comfy = ComfyClient(base_url=live_settings.COMFYUI_URL, timeout=1800.0)
    queue = GpuJobQueue(db_path=live_settings.db_path, comfy_client=comfy)
    app.state.comfy_client = comfy
    app.state.job_queue = queue

    from app.stage2 import make_stage2_handler

    queue.register_handler("stage2_animate", make_stage2_handler(live_settings))
    await queue.start()
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
            timeout=1800.0,
        ) as client:
            t05_start = Path(r"C:\Higgs_clone_data\comfyui\input\t05_start_frame.png")
            start_bytes = (
                t05_start.read_bytes()
                if t05_start.is_file()
                else _make_png_bytes(1024, 576, (40, 120, 180))
            )

            proj = (await client.post("/api/projects", json={"name": "Live Stage2"})).json()
            shot = (
                await client.post(
                    f"/api/projects/{proj['id']}/shots",
                    json={
                        "order_index": 0,
                        "prompt": "woman slowly turns her head toward the rain-streaked window",
                        "negative_prompt": "blurry, static freeze frame, watermark",
                        "camera_preset": "pan_left",
                        "duration_sec": 3,
                        "seed": 7001,
                    },
                )
            ).json()
            shot_id = shot["id"]

            live_settings.keyframes_dir.mkdir(parents=True, exist_ok=True)
            (live_settings.keyframes_dir / f"{shot_id}_start.png").write_bytes(start_bytes)
            conn = get_connection(live_settings.db_path)
            try:
                conn.execute(
                    """
                    UPDATE shots
                    SET status = 'keyframe_approved',
                        start_frame_path = ?
                    WHERE id = ?
                    """,
                    (f"keyframes/{shot_id}_start.png", shot_id),
                )
                conn.commit()
            finally:
                conn.close()

            anim_res = await client.post(
                f"/api/shots/{shot_id}/animate",
                json={"width": 640, "height": 360, "steps": 4, "cfg": 1.0},
            )
            assert anim_res.status_code == 202
            job_id = anim_res.json()["id"]

            await asyncio.wait_for(queue.join(), timeout=1800.0)

            job_row = queue.get_job(job_id)
            assert job_row is not None and job_row.status == "completed", f"Job failed: {job_row}"

            clip_path = live_settings.clips_dir / f"{shot_id}.mp4"
            assert clip_path.is_file() and clip_path.stat().st_size > 10_000
    finally:
        await queue.stop()
