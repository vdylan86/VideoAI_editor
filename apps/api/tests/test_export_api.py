from __future__ import annotations

import asyncio
import subprocess
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.comfy_client import ComfyClient
from app.config import Settings
from app.db import connection_ctx, init_db
from app.main import create_app
from app.postprocess import probe_video, resolve_ffmpeg_binaries
from app.queue import GpuJobQueue
from app.routers import exports as exports_router
from app.stage3 import make_stage3_handler


def _setup_export_app(test_settings: Settings) -> tuple[Any, GpuJobQueue]:
    test_settings.ensure_data_dirs()
    init_db(test_settings.db_path)

    app = create_app(test_settings)
    existing_paths = {getattr(route, "path", None) for route in app.routes}
    if "/api/projects/{project_id}/export" not in existing_paths:
        app.include_router(exports_router.router)

    comfy = ComfyClient(base_url=test_settings.COMFYUI_URL)
    queue = GpuJobQueue(db_path=test_settings.db_path, comfy_client=comfy)
    app.state.comfy_client = comfy
    app.state.job_queue = queue
    queue.register_handler("stage3_export", make_stage3_handler(test_settings))
    return app, queue


def _create_synthetic_clip(
    dest: Path,
    *,
    width: int = 320,
    height: int = 180,
    fps: int = 16,
    duration_sec: float = 0.5,
    color: str = "teal",
) -> Path:
    ffmpeg, _ = resolve_ffmpeg_binaries()
    dest.parent.mkdir(parents=True, exist_ok=True)
    res = subprocess.run(
        [
            ffmpeg,
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"color=c={color}:s={width}x{height}:r={fps}:d={duration_sec}",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(dest),
        ],
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, f"FFmpeg failed creating clip: {res.stderr}"
    return dest


async def _create_project_and_shot(
    client: httpx.AsyncClient,
    project_id: str,
    *,
    order_index: int,
    prompt: str = "test shot",
) -> str:
    resp = await client.post(
        f"/api/projects/{project_id}/shots",
        json={"order_index": order_index, "prompt": prompt},
    )
    assert resp.status_code == 201
    return resp.json()["id"]


def _mark_shot_animated(
    db_path: Path,
    shot_id: str,
    rel_clip_path: str | None,
    *,
    status: str = "animated",
) -> None:
    with connection_ctx(db_path) as conn:
        conn.execute(
            """
            UPDATE shots
            SET status = ?, base_clip_path = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (status, rel_clip_path, shot_id),
        )


@pytest.mark.asyncio
async def test_export_missing_project_returns_404(test_settings: Settings) -> None:
    app, _queue = _setup_export_app(test_settings)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        post_resp = await client.post("/api/projects/nonexistent-project/export")
        assert post_resp.status_code == 404

        get_resp = await client.get("/api/projects/nonexistent-project/exports")
        assert get_resp.status_code == 404


@pytest.mark.asyncio
async def test_export_zero_animated_shots_returns_400(test_settings: Settings) -> None:
    app, _queue = _setup_export_app(test_settings)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        proj_resp = await client.post(
            "/api/projects",
            json={"name": "Empty Export", "description": ""},
        )
        assert proj_resp.status_code == 201
        project_id = proj_resp.json()["id"]

        # No shots at all -> 400
        resp_empty_proj = await client.post(f"/api/projects/{project_id}/export")
        assert resp_empty_proj.status_code == 400

        # Shot in draft / keyframe_approved (not animated) -> 400
        shot_id = await _create_project_and_shot(client, project_id, order_index=0)
        _mark_shot_animated(
            test_settings.db_path,
            shot_id,
            None,
            status="keyframe_approved",
        )
        resp_no_animated = await client.post(f"/api/projects/{project_id}/export")
        assert resp_no_animated.status_code == 400

        # Explicit empty shot_ids list -> 400
        resp_empty_list = await client.post(
            f"/api/projects/{project_id}/export",
            json={"shot_ids": []},
        )
        assert resp_empty_list.status_code == 400


@pytest.mark.asyncio
async def test_export_rejects_unanimated_foreign_and_invalid_params(
    test_settings: Settings,
) -> None:
    app, _queue = _setup_export_app(test_settings)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        proj_a = (
            await client.post("/api/projects", json={"name": "Project A"})
        ).json()["id"]
        proj_b = (
            await client.post("/api/projects", json={"name": "Project B"})
        ).json()["id"]

        shot_a1 = await _create_project_and_shot(client, proj_a, order_index=0)
        shot_a2 = await _create_project_and_shot(client, proj_a, order_index=1)
        shot_b1 = await _create_project_and_shot(client, proj_b, order_index=0)

        _mark_shot_animated(test_settings.db_path, shot_a1, f"clips/{shot_a1}.mp4")
        _mark_shot_animated(
            test_settings.db_path,
            shot_a2,
            None,
            status="keyframe_ready",
        )
        _mark_shot_animated(test_settings.db_path, shot_b1, f"clips/{shot_b1}.mp4")

        # Un-animated shot in shot_ids -> 400
        resp_unanimated = await client.post(
            f"/api/projects/{proj_a}/export",
            json={"shot_ids": [shot_a1, shot_a2]},
        )
        assert resp_unanimated.status_code == 400

        # Shot belonging to another project -> 400
        resp_foreign = await client.post(
            f"/api/projects/{proj_a}/export",
            json={"shot_ids": [shot_a1, shot_b1]},
        )
        assert resp_foreign.status_code == 400

        # Invalid resolution -> 400
        resp_bad_res = await client.post(
            f"/api/projects/{proj_a}/export",
            json={"resolution": "invalid_res"},
        )
        assert resp_bad_res.status_code == 400


@pytest.mark.asyncio
async def test_export_enqueue_executes_stage3_and_serves_media(
    test_settings: Settings,
) -> None:
    app, queue = _setup_export_app(test_settings)
    sub_q = queue.subscribe()
    await queue.start()
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            project_id = (
                await client.post(
                    "/api/projects",
                    json={"name": "Export Film", "description": "Stage 3 E2E"},
                )
            ).json()["id"]

            shot1_id = await _create_project_and_shot(
                client, project_id, order_index=0, prompt="Opening shot"
            )
            shot2_id = await _create_project_and_shot(
                client, project_id, order_index=1, prompt="Closing shot"
            )
            draft_shot_id = await _create_project_and_shot(
                client, project_id, order_index=2, prompt="Unfinished shot"
            )

            _create_synthetic_clip(
                test_settings.clips_dir / f"{shot1_id}.mp4",
                width=320,
                height=180,
                fps=16,
                duration_sec=0.5,
                color="indigo",
            )
            _create_synthetic_clip(
                test_settings.clips_dir / f"{shot2_id}.mp4",
                width=320,
                height=180,
                fps=16,
                duration_sec=0.5,
                color="maroon",
            )
            _mark_shot_animated(
                test_settings.db_path, shot1_id, f"clips/{shot1_id}.mp4"
            )
            _mark_shot_animated(
                test_settings.db_path, shot2_id, f"clips/{shot2_id}.mp4"
            )

            # Default export selects animated shots in order_index order (skipping draft_shot_id)
            resp = await client.post(f"/api/projects/{project_id}/export")
            assert resp.status_code == 202
            job = resp.json()
            assert job["stage"] == "stage3_export"
            assert job["status"] == "queued"
            assert job["project_id"] == project_id

            await asyncio.wait_for(queue.join(), timeout=60.0)

            completed_job = queue.get_job(job["id"])
            assert completed_job is not None
            assert completed_job.status == "completed"
            assert completed_job.progress == 1.0

            exports_resp = await client.get(f"/api/projects/{project_id}/exports")
            assert exports_resp.status_code == 200
            exports_list = exports_resp.json()
            assert len(exports_list) == 1
            export_row = exports_list[0]
            assert export_row["project_id"] == project_id
            assert export_row["shot_ids"] == [shot1_id, shot2_id]
            assert draft_shot_id not in export_row["shot_ids"]
            assert export_row["resolution"] == "1920x1080"
            assert export_row["fps"] == 24
            assert export_row["output_path"].startswith("exports/")

            export_file = test_settings.media_dir / export_row["output_path"]
            assert export_file.is_file()

            _, ffprobe = resolve_ffmpeg_binaries()
            info = probe_video(ffprobe, export_file)
            assert info.codec_name == "h264"
            assert info.width == 1920
            assert info.height == 1080
            assert round(info.fps, 2) == 24.0

            # Verify /media/ serves the export with range support for <video>
            media_resp = await client.get(f"/media/{export_row['output_path']}")
            assert media_resp.status_code == 200
            assert media_resp.headers["content-type"] == "video/mp4"
            assert len(media_resp.content) == export_file.stat().st_size

            range_resp = await client.get(
                f"/media/{export_row['output_path']}",
                headers={"Range": "bytes=0-1023"},
            )
            assert range_resp.status_code == 206
            assert range_resp.headers["content-range"].startswith("bytes 0-1023/")
            assert len(range_resp.content) == 1024

            # Verify SSE events emitted
            events: list[dict[str, Any]] = []
            while not sub_q.empty():
                events.append(sub_q.get_nowait())
            export_events = [
                e["data"] for e in events if e["event"] == "export_complete"
            ]
            assert len(export_events) == 1
            assert export_events[0]["export_id"] == export_row["id"]
            assert export_events[0]["output_path"] == export_row["output_path"]
            assert list(test_settings.temp_dir.iterdir()) == []
    finally:
        queue.unsubscribe(sub_q)
        await queue.stop()


@pytest.mark.asyncio
async def test_export_explicit_shot_ids_preserves_requested_order(
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorded_calls: list[dict[str, Any]] = []

    async def fake_run_postprocess(
        clip_paths: list[Path],
        settings: Settings,
        *,
        export_id: str | None = None,
        resolution: str = "1920x1080",
        fps: int = 24,
        progress_callback=None,
        cancel_check=None,
    ) -> Path:
        recorded_calls.append(
            {
                "clip_paths": [Path(p).name for p in clip_paths],
                "resolution": resolution,
                "fps": fps,
            }
        )
        if progress_callback is not None:
            await progress_callback(0.5)
        settings.exports_dir.mkdir(parents=True, exist_ok=True)
        out = settings.exports_dir / f"{export_id}.mp4"
        out.write_bytes(b"fake-mp4-data")
        return out

    monkeypatch.setattr("app.stage3.run_postprocess", fake_run_postprocess)

    app, queue = _setup_export_app(test_settings)
    await queue.start()
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            project_id = (
                await client.post("/api/projects", json={"name": "Order Test"})
            ).json()["id"]

            s1 = await _create_project_and_shot(client, project_id, order_index=0)
            s2 = await _create_project_and_shot(client, project_id, order_index=1)
            test_settings.clips_dir.mkdir(parents=True, exist_ok=True)
            (test_settings.clips_dir / f"{s1}.mp4").write_bytes(b"clip1")
            (test_settings.clips_dir / f"{s2}.mp4").write_bytes(b"clip2")
            _mark_shot_animated(test_settings.db_path, s1, f"clips/{s1}.mp4")
            _mark_shot_animated(test_settings.db_path, s2, f"clips/{s2}.mp4")

            resp = await client.post(
                f"/api/projects/{project_id}/export",
                json={"shot_ids": [s2, s1], "fps": 30},
            )
            assert resp.status_code == 202
            await asyncio.wait_for(queue.join(), timeout=5.0)

            assert len(recorded_calls) == 1
            assert recorded_calls[0]["clip_paths"] == [f"{s2}.mp4", f"{s1}.mp4"]
            assert recorded_calls[0]["fps"] == 30

            exports_list = (
                await client.get(f"/api/projects/{project_id}/exports")
            ).json()
            assert len(exports_list) == 1
            assert exports_list[0]["shot_ids"] == [s2, s1]
            assert exports_list[0]["fps"] == 30
    finally:
        await queue.stop()
