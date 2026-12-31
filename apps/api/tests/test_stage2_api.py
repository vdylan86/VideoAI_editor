from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.comfy_client import ComfyClient
from app.config import Settings
from app.db import get_connection
from conftest import StubComfyRuntime, is_comfyui_reachable, make_png_bytes, setup_app_with_queue


async def _create_shot_in_state(
    client: httpx.AsyncClient, test_settings: Settings, *, status: str = "keyframe_approved",
    with_start_file: bool = True, with_end_file: bool = False, camera_preset: str = "pan_left",
    duration_sec: int = 3, seed: int | None = 7001,
) -> tuple[str, str]:
    pid = (await client.post("/api/projects", json={"name": "Stage2 Film"})).json()["id"]
    shot_resp = await client.post(f"/api/projects/{pid}/shots", json={
        "order_index": 0, "prompt": "woman slowly turns toward the rain-streaked window",
        "negative_prompt": "blurry, jitter", "camera_preset": camera_preset, "duration_sec": duration_sec, "seed": seed,
    })
    assert shot_resp.status_code == 201
    sid = shot_resp.json()["id"]
    test_settings.keyframes_dir.mkdir(parents=True, exist_ok=True)
    start_rel = f"keyframes/{sid}_start.png" if with_start_file else None
    end_rel = f"keyframes/{sid}_end.png" if with_end_file else None
    if with_start_file: (test_settings.keyframes_dir / f"{sid}_start.png").write_bytes(make_png_bytes(640, 360))
    if with_end_file: (test_settings.keyframes_dir / f"{sid}_end.png").write_bytes(make_png_bytes(640, 360, (180, 50, 40)))
    conn = get_connection(test_settings.db_path)
    try:
        with conn:
            conn.execute("UPDATE shots SET status = ?, start_frame_path = ?, end_frame_path = ? WHERE id = ?", (status, start_rel, end_rel, sid))
    finally:
        conn.close()
    return pid, sid


@pytest.mark.asyncio
async def test_animate_shot_single_frame_i2v_and_reanimate(test_settings: Settings) -> None:
    fake_mp4 = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isomSTAGE2CLIP"
    rt = StubComfyRuntime(mode="stage2", output_mp4=fake_mp4)
    app, queue = setup_app_with_queue(test_settings, comfy=rt.build_client(test_settings.COMFYUI_URL), stages=("stage2_animate",))
    sub_q = queue.subscribe()
    await queue.start()
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
            pid, sid = await _create_shot_in_state(client, test_settings)
            resp = await client.post(f"/api/shots/{sid}/animate")
            assert resp.status_code == 202
            job = resp.json()
            assert job["stage"] == "stage2_animate" and job["shot_id"] == sid and job["project_id"] == pid
            await asyncio.wait_for(queue.join(), timeout=3.0)

            assert len(rt.submitted_prompts) == 1 and rt.uploaded_files == [f"higgs_stage2/shot_{sid}_start.png"]
            wf = rt.submitted_prompts[0]["prompt"]
            assert wf["11"]["class_type"] == "WanImageToVideo" and wf["11"]["inputs"]["width"] == 640 and wf["11"]["inputs"]["height"] == 360 and wf["11"]["inputs"]["length"] == 49
            assert wf["10"]["inputs"]["image"] == f"higgs_stage2/shot_{sid}_start.png" and wf["12"]["inputs"]["noise_seed"] == 7001

            clip_file = test_settings.clips_dir / f"{sid}.mp4"
            assert clip_file.is_file() and clip_file.read_bytes() == fake_mp4 and list(test_settings.temp_dir.iterdir()) == []
            shot = (await client.get(f"/api/projects/{pid}")).json()["shots"][0]
            assert shot["status"] == "animated" and shot["base_clip_path"] == f"clips/{sid}.mp4"

            media_resp = await client.get(f"/media/{shot['base_clip_path']}", headers={"Range": "bytes=0-15"})
            assert media_resp.status_code == 206 and media_resp.content == fake_mp4[:16]

            re_resp = await client.post(f"/api/shots/{sid}/animate", json={"width": 832, "height": 480, "steps": 6, "cfg": 1.2, "seed": 9999})
            assert re_resp.status_code == 202
            await asyncio.wait_for(queue.join(), timeout=3.0)
            assert len(rt.submitted_prompts) == 2
            wf2 = rt.submitted_prompts[1]["prompt"]
            assert wf2["11"]["inputs"]["width"] == 832 and wf2["11"]["inputs"]["height"] == 480 and wf2["12"]["inputs"]["steps"] == 6 and wf2["12"]["inputs"]["noise_seed"] == 9999

            events: list[dict[str, Any]] = []
            while not sub_q.empty(): events.append(sub_q.get_nowait())
            updates = [e["data"] for e in events if e["event"] == "shot_update"]
            assert any(u["shot_id"] == sid and u["status"] == "animating" for u in updates)
            assert any(u["shot_id"] == sid and u["status"] == "animated" and u.get("base_clip_path") == f"clips/{sid}.mp4" for u in updates)
    finally:
        queue.unsubscribe(sub_q); await queue.stop()


@pytest.mark.asyncio
async def test_animate_shot_flf2v_with_end_frame_and_videos_output_key(test_settings: Settings) -> None:
    fake_mp4 = b"FTYPMP4_FLF2V"
    rt = StubComfyRuntime(mode="stage2", output_mp4=fake_mp4, history_output_key="videos")
    app, queue = setup_app_with_queue(test_settings, comfy=rt.build_client(test_settings.COMFYUI_URL), stages=("stage2_animate",))
    await queue.start()
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
            pid, sid = await _create_shot_in_state(client, test_settings, with_end_file=True, camera_preset="dolly_in", duration_sec=5)
            assert (await client.post(f"/api/shots/{sid}/animate", json={})).status_code == 202
            await asyncio.wait_for(queue.join(), timeout=3.0)
            assert len(rt.submitted_prompts) == 1
            assert rt.uploaded_files == [f"higgs_stage2/shot_{sid}_start.png", f"higgs_stage2/shot_{sid}_end.png"]
            wf = rt.submitted_prompts[0]["prompt"]
            assert wf["11"]["class_type"] == "WanFirstLastFrameToVideo" and wf["11"]["inputs"]["length"] == 81
            assert wf["10"]["inputs"]["image"] == f"higgs_stage2/shot_{sid}_start.png" and wf["17"]["inputs"]["image"] == f"higgs_stage2/shot_{sid}_end.png"
            assert (test_settings.clips_dir / f"{sid}.mp4").read_bytes() == fake_mp4
            assert (await client.get(f"/api/projects/{pid}")).json()["shots"][0]["status"] == "animated"
    finally:
        await queue.stop()


@pytest.mark.asyncio
async def test_animate_shot_approval_gate_and_validation(test_settings: Settings) -> None:
    app, queue = setup_app_with_queue(test_settings, comfy=StubComfyRuntime(mode="stage2").build_client(test_settings.COMFYUI_URL), stages=("stage2_animate",))
    await queue.start()
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
            assert (await client.post("/api/shots/missing-shot/animate")).status_code == 404
            for st in ("draft", "keyframe_pending", "keyframe_ready", "failed"):
                _p, sid = await _create_shot_in_state(client, test_settings, status=st)
                assert (await client.post(f"/api/shots/{sid}/animate")).status_code == 400
            _p, anim_sid = await _create_shot_in_state(client, test_settings, status="animating")
            assert (await client.post(f"/api/shots/{anim_sid}/animate")).status_code == 409
            _p, no_path = await _create_shot_in_state(client, test_settings, status="keyframe_approved", with_start_file=False)
            assert (await client.post(f"/api/shots/{no_path}/animate")).status_code == 400
            _p, miss_file = await _create_shot_in_state(client, test_settings, status="keyframe_approved")
            (test_settings.keyframes_dir / f"{miss_file}_start.png").unlink()
            assert (await client.post(f"/api/shots/{miss_file}/animate")).status_code == 400
    finally:
        await queue.stop()


@pytest.mark.asyncio
async def test_stage2_failure_and_cancellation_cleanup_temp_files(test_settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    created_partial: list[Path] = []

    def _create_partial(_pid: str) -> None:
        active = queue.list_jobs(status="running")
        assert active
        p = test_settings.temp_dir / f"{active[0].id}_partial.mp4"
        p.write_bytes(b"partial-corrupt-mp4"); created_partial.append(p)

    err_rt = StubComfyRuntime(mode="stage2", fail_message="Wan2.2 VRAM allocation error", on_prompt_submitted=_create_partial)
    app, queue = setup_app_with_queue(test_settings, comfy=err_rt.build_client(test_settings.COMFYUI_URL), stages=("stage2_animate",))
    await queue.start()
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
            pid, sid = await _create_shot_in_state(client, test_settings)
            resp = await client.post(f"/api/shots/{sid}/animate")
            assert resp.status_code == 202
            await asyncio.wait_for(queue.join(), timeout=3.0)
            jr = queue.get_job(resp.json()["id"])
            assert jr is not None and jr.status == "failed" and "Wan2.2 VRAM" in (jr.error_message or "")
            assert len(created_partial) == 1 and not created_partial[0].exists() and list(test_settings.temp_dir.iterdir()) == []
            assert not (test_settings.clips_dir / f"{sid}.mp4").exists()
            assert (await client.get(f"/api/projects/{pid}")).json()["shots"][0]["status"] == "failed"
    finally:
        await queue.stop()

    app2, queue2 = setup_app_with_queue(test_settings, comfy=StubComfyRuntime(mode="stage2", fail_on_view=True).build_client(test_settings.COMFYUI_URL), stages=("stage2_animate",))
    await queue2.start()
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app2), base_url="http://testserver") as client:
            pid, sid = await _create_shot_in_state(client, test_settings)
            assert (await client.post(f"/api/shots/{sid}/animate")).status_code == 202
            await asyncio.wait_for(queue2.join(), timeout=3.0)
            assert list(test_settings.temp_dir.iterdir()) == [] and not (test_settings.clips_dir / f"{sid}.mp4").exists()
            assert (await client.get(f"/api/projects/{pid}")).json()["shots"][0]["status"] == "failed"
    finally:
        await queue2.stop()

    from app import stage2 as stage2_mod
    def _boom_move(src: Path, _dst: Path) -> None:
        assert src.is_file()
        raise OSError("Simulated disk full during move")
    monkeypatch.setattr(stage2_mod, "_move_file_atomic", _boom_move)
    app2b, queue2b = setup_app_with_queue(test_settings, comfy=StubComfyRuntime(mode="stage2").build_client(test_settings.COMFYUI_URL), stages=("stage2_animate",))
    await queue2b.start()
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app2b), base_url="http://testserver") as client:
            pid, sid = await _create_shot_in_state(client, test_settings)
            assert (await client.post(f"/api/shots/{sid}/animate")).status_code == 202
            await asyncio.wait_for(queue2b.join(), timeout=3.0)
            assert list(test_settings.temp_dir.iterdir()) == [] and not (test_settings.clips_dir / f"{sid}.mp4").exists()
            assert (await client.get(f"/api/projects/{pid}")).json()["shots"][0]["status"] == "failed"
    finally:
        await queue2b.stop(); monkeypatch.undo()

    int_rt = StubComfyRuntime(mode="stage2", interrupt_on_wait=True)
    app3, queue3 = setup_app_with_queue(test_settings, comfy=int_rt.build_client(test_settings.COMFYUI_URL), stages=("stage2_animate",))
    await queue3.start()
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app3), base_url="http://testserver") as client:
            pid, sid = await _create_shot_in_state(client, test_settings)
            resp = await client.post(f"/api/shots/{sid}/animate")
            assert resp.status_code == 202
            job_id = resp.json()["id"]
            await asyncio.wait_for(int_rt.prompt_started.wait(), timeout=2.0)
            partial = test_settings.temp_dir / f"{job_id}_{sid}.mp4"; partial.write_bytes(b"partial-cancelled")
            assert (await client.post(f"/api/jobs/{job_id}/cancel")).status_code == 200
            await asyncio.wait_for(int_rt.interrupt_called.wait(), timeout=2.0); await asyncio.wait_for(queue3.join(), timeout=3.0)
            assert (jr := queue3.get_job(job_id)) is not None and jr.status == "cancelled"
            assert not partial.exists() and list(test_settings.temp_dir.iterdir()) == [] and not (test_settings.clips_dir / f"{sid}.mp4").exists()
            assert (await client.get(f"/api/projects/{pid}")).json()["shots"][0]["status"] == "failed"
    finally:
        await queue3.stop()


@pytest.mark.live_comfyui
@pytest.mark.skipif(not is_comfyui_reachable(), reason="Live ComfyUI server is not running on 127.0.0.1:8188")
@pytest.mark.asyncio
async def test_live_comfyui_stage2_animate_shot(tmp_path: Path) -> None:
    live_settings = Settings(DATA_ROOT=tmp_path / "live_stage2_data", COMFYUI_URL="http://127.0.0.1:8188")
    comfy = ComfyClient(base_url=live_settings.COMFYUI_URL, timeout=1800.0)
    app, queue = setup_app_with_queue(live_settings, comfy=comfy, stages=("stage2_animate",))
    await queue.start()
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver", timeout=1800.0) as client:
            t05_start = Path(r"C:\Higgs_clone_data\comfyui\input\t05_start_frame.png")
            start_bytes = t05_start.read_bytes() if t05_start.is_file() else make_png_bytes(1024, 576, (40, 120, 180))
            proj = (await client.post("/api/projects", json={"name": "Live Stage2"})).json()
            sid = (await client.post(f"/api/projects/{proj['id']}/shots", json={"order_index": 0, "prompt": "woman slowly turns her head toward the rain-streaked window", "negative_prompt": "blurry, static freeze frame, watermark", "camera_preset": "pan_left", "duration_sec": 3, "seed": 7001})).json()["id"]
            live_settings.keyframes_dir.mkdir(parents=True, exist_ok=True)
            (live_settings.keyframes_dir / f"{sid}_start.png").write_bytes(start_bytes)
            conn = get_connection(live_settings.db_path)
            try:
                with conn: conn.execute("UPDATE shots SET status = 'keyframe_approved', start_frame_path = ? WHERE id = ?", (f"keyframes/{sid}_start.png", sid))
            finally:
                conn.close()
            anim = await client.post(f"/api/shots/{sid}/animate", json={"width": 640, "height": 360, "steps": 4, "cfg": 1.0})
            assert anim.status_code == 202
            await asyncio.wait_for(queue.join(), timeout=1800.0)
            jr = queue.get_job(anim.json()["id"])
            assert jr is not None and jr.status == "completed", f"Job failed: {jr}"
            clip_path = live_settings.clips_dir / f"{sid}.mp4"
            assert clip_path.is_file() and clip_path.stat().st_size > 10_000
    finally:
        await queue.stop()
