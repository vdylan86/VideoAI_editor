from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.config import Settings
from app.db import connection_ctx
from app.postprocess import probe_video, resolve_ffmpeg_binaries
from conftest import create_synthetic_clip, setup_app_with_queue


async def _add_shot(client: httpx.AsyncClient, project_id: str, order_index: int, prompt: str = "test shot") -> str:
    resp = await client.post(f"/api/projects/{project_id}/shots", json={"order_index": order_index, "prompt": prompt})
    assert resp.status_code == 201
    return resp.json()["id"]


def _mark_shot(db_path: Path, shot_id: str, rel_clip_path: str | None, *, status: str = "animated") -> None:
    with connection_ctx(db_path) as conn:
        conn.execute("UPDATE shots SET status = ?, base_clip_path = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (status, rel_clip_path, shot_id))


@pytest.mark.asyncio
async def test_export_missing_project_returns_404(test_settings: Settings) -> None:
    app, _q = setup_app_with_queue(test_settings, stages=("stage3_export",))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
        assert (await client.post("/api/projects/nonexistent-project/export")).status_code == 404
        assert (await client.get("/api/projects/nonexistent-project/exports")).status_code == 404


@pytest.mark.asyncio
async def test_export_zero_animated_shots_returns_400(test_settings: Settings) -> None:
    app, _q = setup_app_with_queue(test_settings, stages=("stage3_export",))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
        pid = (await client.post("/api/projects", json={"name": "Empty Export", "description": ""})).json()["id"]
        assert (await client.post(f"/api/projects/{pid}/export")).status_code == 400
        sid = await _add_shot(client, pid, 0)
        _mark_shot(test_settings.db_path, sid, None, status="keyframe_approved")
        assert (await client.post(f"/api/projects/{pid}/export")).status_code == 400
        assert (await client.post(f"/api/projects/{pid}/export", json={"shot_ids": []})).status_code == 400


@pytest.mark.asyncio
async def test_export_rejects_unanimated_foreign_and_invalid_params(test_settings: Settings) -> None:
    app, _q = setup_app_with_queue(test_settings, stages=("stage3_export",))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
        pa = (await client.post("/api/projects", json={"name": "Project A"})).json()["id"]
        pb = (await client.post("/api/projects", json={"name": "Project B"})).json()["id"]
        a1, a2, b1 = await _add_shot(client, pa, 0), await _add_shot(client, pa, 1), await _add_shot(client, pb, 0)
        _mark_shot(test_settings.db_path, a1, f"clips/{a1}.mp4")
        _mark_shot(test_settings.db_path, a2, None, status="keyframe_ready")
        _mark_shot(test_settings.db_path, b1, f"clips/{b1}.mp4")
        assert (await client.post(f"/api/projects/{pa}/export", json={"shot_ids": [a1, a2]})).status_code == 400
        assert (await client.post(f"/api/projects/{pa}/export", json={"shot_ids": [a1, b1]})).status_code == 400
        assert (await client.post(f"/api/projects/{pa}/export", json={"resolution": "invalid_res"})).status_code == 400


@pytest.mark.asyncio
async def test_export_enqueue_executes_stage3_and_serves_media(test_settings: Settings) -> None:
    app, queue = setup_app_with_queue(test_settings, stages=("stage3_export",))
    sub_q = queue.subscribe()
    await queue.start()
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
            pid = (await client.post("/api/projects", json={"name": "Export Film", "description": "Stage 3 E2E"})).json()["id"]
            s1, s2, draft = await _add_shot(client, pid, 0, "Opening shot"), await _add_shot(client, pid, 1, "Closing shot"), await _add_shot(client, pid, 2, "Unfinished shot")
            create_synthetic_clip(test_settings.clips_dir / f"{s1}.mp4", color="indigo")
            create_synthetic_clip(test_settings.clips_dir / f"{s2}.mp4", color="maroon")
            _mark_shot(test_settings.db_path, s1, f"clips/{s1}.mp4")
            _mark_shot(test_settings.db_path, s2, f"clips/{s2}.mp4")

            resp = await client.post(f"/api/projects/{pid}/export")
            assert resp.status_code == 202
            job = resp.json()
            assert job["stage"] == "stage3_export" and job["status"] == "queued" and job["project_id"] == pid
            await asyncio.wait_for(queue.join(), timeout=60.0)

            done = queue.get_job(job["id"])
            assert done is not None and done.status == "completed" and done.progress == 1.0

            exports_list = (await client.get(f"/api/projects/{pid}/exports")).json()
            assert len(exports_list) == 1
            exp = exports_list[0]
            assert exp["project_id"] == pid and exp["shot_ids"] == [s1, s2] and draft not in exp["shot_ids"]
            assert exp["resolution"] == "1920x1080" and exp["fps"] == 24 and exp["output_path"].startswith("exports/")

            exp_file = test_settings.media_dir / exp["output_path"]
            assert exp_file.is_file()
            _, ffprobe = resolve_ffmpeg_binaries()
            info = probe_video(ffprobe, exp_file)
            assert info.codec_name == "h264" and info.width == 1920 and info.height == 1080 and round(info.fps, 2) == 24.0

            m_resp = await client.get(f"/media/{exp['output_path']}")
            assert m_resp.status_code == 200 and m_resp.headers["content-type"] == "video/mp4" and len(m_resp.content) == exp_file.stat().st_size
            r_resp = await client.get(f"/media/{exp['output_path']}", headers={"Range": "bytes=0-1023"})
            assert r_resp.status_code == 206 and r_resp.headers["content-range"].startswith("bytes 0-1023/") and len(r_resp.content) == 1024

            events: list[dict[str, Any]] = []
            while not sub_q.empty(): events.append(sub_q.get_nowait())
            exp_events = [e["data"] for e in events if e["event"] == "export_complete"]
            assert len(exp_events) == 1 and exp_events[0]["export_id"] == exp["id"] and exp_events[0]["output_path"] == exp["output_path"]
            assert list(test_settings.temp_dir.iterdir()) == []
    finally:
        queue.unsubscribe(sub_q); await queue.stop()


@pytest.mark.asyncio
async def test_export_explicit_shot_ids_preserves_requested_order(test_settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    recorded: list[dict[str, Any]] = []

    async def fake_run_postprocess(clip_paths: list[Path], settings: Settings, *, export_id: str | None = None, resolution: str = "1920x1080", fps: int = 24, progress_callback=None, cancel_check=None) -> Path:
        recorded.append({"clip_paths": [Path(p).name for p in clip_paths], "resolution": resolution, "fps": fps})
        if progress_callback is not None: await progress_callback(0.5)
        settings.exports_dir.mkdir(parents=True, exist_ok=True)
        out = settings.exports_dir / f"{export_id}.mp4"; out.write_bytes(b"fake-mp4-data"); return out

    monkeypatch.setattr("app.stage3.run_postprocess", fake_run_postprocess)
    app, queue = setup_app_with_queue(test_settings, stages=("stage3_export",))
    await queue.start()
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
            pid = (await client.post("/api/projects", json={"name": "Order Test"})).json()["id"]
            s1, s2 = await _add_shot(client, pid, 0), await _add_shot(client, pid, 1)
            test_settings.clips_dir.mkdir(parents=True, exist_ok=True)
            (test_settings.clips_dir / f"{s1}.mp4").write_bytes(b"clip1")
            (test_settings.clips_dir / f"{s2}.mp4").write_bytes(b"clip2")
            _mark_shot(test_settings.db_path, s1, f"clips/{s1}.mp4")
            _mark_shot(test_settings.db_path, s2, f"clips/{s2}.mp4")

            assert (await client.post(f"/api/projects/{pid}/export", json={"shot_ids": [s2, s1], "fps": 30})).status_code == 202
            await asyncio.wait_for(queue.join(), timeout=5.0)
            assert len(recorded) == 1 and recorded[0]["clip_paths"] == [f"{s2}.mp4", f"{s1}.mp4"] and recorded[0]["fps"] == 30
            exports_list = (await client.get(f"/api/projects/{pid}/exports")).json()
            assert len(exports_list) == 1 and exports_list[0]["shot_ids"] == [s2, s1] and exports_list[0]["fps"] == 30
    finally:
        await queue.stop()
