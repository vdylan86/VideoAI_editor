from __future__ import annotations

import asyncio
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
from conftest import StubComfyRuntime, is_comfyui_reachable, make_png_bytes, setup_app_with_queue


async def _create_shot_fixtures(
    client: httpx.AsyncClient, *, with_character: bool = True, with_location: bool = True, seed: int | None = 4242
) -> dict[str, str]:
    pid = (await client.post("/api/projects", json={"name": "Test Film", "description": "Stage 1"})).json()["id"]
    cid = (await client.post("/api/characters", data={"name": "Maya", "prompt_tokens": "woman in red jacket", "face_weight": "0.85"}, files=[("files", ("maya.png", make_png_bytes(128, 128, (200, 40, 40)), "image/png"))])).json()["id"] if with_character else None
    lid = (await client.post("/api/locations", data={"name": "Cyber Diner", "prompt_tokens": "neon diner interior", "scene_weight": "0.65"}, files={"file": ("diner.png", make_png_bytes(128, 72, (40, 40, 200)), "image/png")})).json()["id"] if with_location else None
    shot = await client.post(f"/api/projects/{pid}/shots", json={"order_index": 0, "prompt": "medium shot of Maya in the neon diner", "negative_prompt": "blurry, deformed", "character_id": cid, "location_id": lid, "seed": seed})
    assert shot.status_code == 201
    return {"project_id": pid, "shot_id": shot.json()["id"], "character_id": cid or "", "location_id": lid or ""}


@pytest.mark.asyncio
async def test_generate_keyframe_start_only_no_body_and_empty_body(test_settings: Settings) -> None:
    start_png = make_png_bytes(1024, 576, (10, 180, 90))
    rt = StubComfyRuntime(mode="stage1", output_pngs=[start_png])
    app, queue = setup_app_with_queue(test_settings, comfy=rt.build_client(test_settings.COMFYUI_URL), stages=("stage1_keyframe",))
    sub_q = queue.subscribe()
    await queue.start()
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
            ids = await _create_shot_fixtures(client)
            sid, pid = ids["shot_id"], ids["project_id"]

            resp = await client.post(f"/api/shots/{sid}/generate-keyframe")
            assert resp.status_code == 202
            job = resp.json()
            assert job["stage"] == "stage1_keyframe" and job["shot_id"] == sid and job["project_id"] == pid
            await asyncio.wait_for(queue.join(), timeout=3.0)

            assert len(rt.submitted_prompts) == 1 and len(rt.uploaded_files) >= 2
            wf = rt.submitted_prompts[0]["prompt"]
            assert "woman in red jacket" in wf["8"]["inputs"]["text"] and "medium shot of Maya in the neon diner" in wf["8"]["inputs"]["text"] and "neon diner interior" in wf["8"]["inputs"]["text"]
            assert wf["9"]["inputs"]["text"] == "blurry, deformed" and wf["11"]["inputs"]["seed"] == 4242
            assert wf["5"]["inputs"]["weight"] == 0.85 and wf["7"]["inputs"]["weight"] == 0.65
            assert wf["2"]["inputs"]["image"] == f"higgs_stage1/char_{ids['character_id']}.png"
            assert wf["3"]["inputs"]["image"] == f"higgs_stage1/loc_{ids['location_id']}.png"

            start_file = test_settings.keyframes_dir / f"{sid}_start.png"
            assert start_file.is_file() and start_file.read_bytes() == start_png and not (test_settings.keyframes_dir / f"{sid}_end.png").exists()

            shot_data = (await client.get(f"/api/projects/{pid}")).json()["shots"][0]
            assert shot_data["status"] == "keyframe_ready" and shot_data["start_frame_path"] == f"keyframes/{sid}_start.png" and shot_data["end_frame_path"] is None
            media_resp = await client.get(f"/media/{shot_data['start_frame_path']}")
            assert media_resp.status_code == 200 and media_resp.content == start_png

            assert (await client.post(f"/api/shots/{sid}/generate-keyframe", json={})).status_code == 202
            await asyncio.wait_for(queue.join(), timeout=3.0)
            assert len(rt.submitted_prompts) == 2

            events: list[dict[str, Any]] = []
            while not sub_q.empty(): events.append(sub_q.get_nowait())
            updates = [e["data"] for e in events if e["event"] == "shot_update"]
            assert any(u["shot_id"] == sid and u["status"] == "keyframe_pending" for u in updates)
            assert any(u["shot_id"] == sid and u["status"] == "keyframe_ready" for u in updates)
    finally:
        queue.unsubscribe(sub_q); await queue.stop()


@pytest.mark.asyncio
async def test_generate_keyframe_with_optional_end_frame_and_clear_on_regen(test_settings: Settings) -> None:
    start_png, end_png = make_png_bytes(1024, 576, (10, 20, 30)), make_png_bytes(1024, 576, (210, 220, 230))
    rt = StubComfyRuntime(mode="stage1", output_pngs=[start_png, end_png, start_png])
    app, queue = setup_app_with_queue(test_settings, comfy=rt.build_client(test_settings.COMFYUI_URL), stages=("stage1_keyframe",))
    await queue.start()
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
            ids = await _create_shot_fixtures(client, with_character=False, with_location=False)
            sid, pid = ids["shot_id"], ids["project_id"]

            resp = await client.post(f"/api/shots/{sid}/generate-keyframe", json={"include_end_frame": True, "end_frame_prompt": "close up reaction shot", "end_frame_seed": 9001})
            assert resp.status_code == 202
            await asyncio.wait_for(queue.join(), timeout=3.0)

            assert len(rt.submitted_prompts) == 2
            start_wf, end_wf = rt.submitted_prompts[0]["prompt"], rt.submitted_prompts[1]["prompt"]
            for nid in ("2", "3", "4", "5", "6", "7"): assert nid not in start_wf
            assert end_wf["8"]["inputs"]["text"] == "close up reaction shot" and end_wf["11"]["inputs"]["seed"] == 9001
            assert (test_settings.keyframes_dir / f"{sid}_start.png").read_bytes() == start_png
            assert (test_settings.keyframes_dir / f"{sid}_end.png").read_bytes() == end_png

            shot_data = (await client.get(f"/api/projects/{pid}")).json()["shots"][0]
            assert shot_data["status"] == "keyframe_ready" and shot_data["start_frame_path"] == f"keyframes/{sid}_start.png" and shot_data["end_frame_path"] == f"keyframes/{sid}_end.png"

            assert (await client.post(f"/api/shots/{sid}/generate-keyframe", json={"include_end_frame": False})).status_code == 202
            await asyncio.wait_for(queue.join(), timeout=3.0)
            assert (await client.get(f"/api/projects/{pid}")).json()["shots"][0]["end_frame_path"] is None
    finally:
        await queue.stop()


@pytest.mark.asyncio
async def test_approve_keyframe_and_state_machine_validation(test_settings: Settings) -> None:
    app, queue = setup_app_with_queue(test_settings, comfy=StubComfyRuntime(mode="stage1").build_client(test_settings.COMFYUI_URL), stages=("stage1_keyframe",))
    await queue.start()
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
            assert (await client.post("/api/shots/missing/generate-keyframe")).status_code == 404
            assert (await client.post("/api/shots/missing/approve-keyframe")).status_code == 404

            ids = await _create_shot_fixtures(client)
            sid = ids["shot_id"]
            assert (await client.post(f"/api/shots/{sid}/approve-keyframe")).status_code == 400

            conn = get_connection(test_settings.db_path)
            try:
                for st in ("keyframe_pending", "animating"):
                    conn.execute("UPDATE shots SET status = ? WHERE id = ?", (st, sid)); conn.commit()
                    assert (await client.post(f"/api/shots/{sid}/generate-keyframe")).status_code in (400, 409)
                    assert (await client.post(f"/api/shots/{sid}/approve-keyframe")).status_code == 400
                conn.execute("UPDATE shots SET status = 'failed' WHERE id = ?", (sid,)); conn.commit()
                assert (await client.post(f"/api/shots/{sid}/approve-keyframe")).status_code == 400
            finally:
                conn.close()

            assert (await client.post(f"/api/shots/{sid}/generate-keyframe")).status_code == 202
            await asyncio.wait_for(queue.join(), timeout=3.0)
            assert (await client.post(f"/api/shots/{sid}/approve-keyframe")).json()["status"] == "keyframe_approved"
            assert (await client.post(f"/api/shots/{sid}/approve-keyframe")).json()["status"] == "keyframe_approved"

            assert (await client.post(f"/api/shots/{sid}/generate-keyframe")).status_code == 202
            await asyncio.wait_for(queue.join(), timeout=3.0)
            assert (await client.get(f"/api/projects/{ids['project_id']}")).json()["shots"][0]["status"] == "keyframe_ready"
    finally:
        await queue.stop()


@pytest.mark.asyncio
async def test_stage1_worker_error_and_interrupt_sets_shot_failed(test_settings: Settings) -> None:
    app, queue = setup_app_with_queue(test_settings, comfy=StubComfyRuntime(mode="stage1", fail_message="SDXL OOM during sampling").build_client(test_settings.COMFYUI_URL), stages=("stage1_keyframe",))
    await queue.start()
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
            ids = await _create_shot_fixtures(client, with_character=False, with_location=False)
            res = await client.post(f"/api/shots/{ids['shot_id']}/generate-keyframe")
            assert res.status_code == 202
            await asyncio.wait_for(queue.join(), timeout=3.0)
            job_row = queue.get_job(res.json()["id"])
            assert job_row is not None and job_row.status == "failed" and "SDXL OOM" in (job_row.error_message or "")
            assert (await client.get(f"/api/projects/{ids['project_id']}")).json()["shots"][0]["status"] == "failed"
    finally:
        await queue.stop()

    int_rt = StubComfyRuntime(mode="stage1", interrupt_on_wait=True)
    app2, queue2 = setup_app_with_queue(test_settings, comfy=int_rt.build_client(test_settings.COMFYUI_URL), stages=("stage1_keyframe",))
    await queue2.start()
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app2), base_url="http://testserver") as client:
            ids = await _create_shot_fixtures(client, with_character=False, with_location=False)
            res = await client.post(f"/api/shots/{ids['shot_id']}/generate-keyframe")
            assert res.status_code == 202
            job_id = res.json()["id"]
            await asyncio.wait_for(int_rt.prompt_started.wait(), timeout=2.0)
            assert (await client.post(f"/api/jobs/{job_id}/cancel")).status_code == 200
            await asyncio.wait_for(int_rt.interrupt_called.wait(), timeout=2.0)
            await asyncio.wait_for(queue2.join(), timeout=3.0)
            assert (jr := queue2.get_job(job_id)) is not None and jr.status == "cancelled"
            assert (await client.get(f"/api/projects/{ids['project_id']}")).json()["shots"][0]["status"] == "failed"
    finally:
        await queue2.stop()


def test_create_app_registers_stage1_handler(test_settings: Settings) -> None:
    from fastapi.testclient import TestClient
    app = create_app(test_settings)
    with TestClient(app):
        assert "stage1_keyframe" in app.state.job_queue._handlers


@pytest.mark.live_comfyui
@pytest.mark.skipif(not is_comfyui_reachable(), reason="Live ComfyUI server is not running on 127.0.0.1:8188")
@pytest.mark.asyncio
async def test_live_comfyui_stage1_generate_and_approve(tmp_path: Path) -> None:
    live_settings = Settings(DATA_ROOT=tmp_path / "live_higgs_data", COMFYUI_URL="http://127.0.0.1:8188")
    comfy = ComfyClient(base_url=live_settings.COMFYUI_URL, timeout=120.0)
    app, queue = setup_app_with_queue(live_settings, comfy=comfy, stages=("stage1_keyframe",))
    await queue.start()
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver", timeout=120.0) as client:
            t04_char, t04_loc = Path(r"C:\Higgs_clone_data\comfyui\input\t04_test_char.png"), Path(r"C:\Higgs_clone_data\comfyui\input\t04_test_loc.png")
            proj = (await client.post("/api/projects", json={"name": "Live Stage1"})).json()
            char_id = loc_id = None
            if t04_char.is_file() and t04_loc.is_file():
                char_id = (await client.post("/api/characters", data={"name": "Maya", "prompt_tokens": "woman in red leather jacket", "face_weight": "0.85"}, files=[("files", ("char.png", t04_char.read_bytes(), "image/png"))])).json()["id"]
                loc_id = (await client.post("/api/locations", data={"name": "Diner", "prompt_tokens": "retro diner interior", "scene_weight": "0.65"}, files={"file": ("loc.png", t04_loc.read_bytes(), "image/png")})).json()["id"]
            shot_id = (await client.post(f"/api/projects/{proj['id']}/shots", json={"order_index": 0, "prompt": "cinematic medium shot in a retro diner, warm amber lighting, 35mm film still", "negative_prompt": "blurry, deformed, watermark", "character_id": char_id, "location_id": loc_id, "seed": 4242})).json()["id"]
            gen = await client.post(f"/api/shots/{shot_id}/generate-keyframe")
            assert gen.status_code == 202
            await asyncio.wait_for(queue.join(), timeout=120.0)
            jr = queue.get_job(gen.json()["id"])
            assert jr is not None and jr.status == "completed", f"Job failed: {jr}"
            kf = live_settings.keyframes_dir / f"{shot_id}_start.png"
            assert kf.is_file()
            with Image.open(kf) as im: assert im.format == "PNG" and im.size == (1024, 576)
            app_res = await client.post(f"/api/shots/{shot_id}/approve-keyframe")
            assert app_res.status_code == 200 and app_res.json()["status"] == "keyframe_approved"
    finally:
        await queue.stop()
