from __future__ import annotations

import asyncio
import os
import shutil
from pathlib import Path

from app._pipeline import make_stage_handler, mark_shot_failed_and_emit, run_comfy_and_download, upload_media_asset
from app.comfy_client import ComfyInterruptedError
from app.config import Settings
from app.db import connection_ctx
from app.queue import JobContext, JobHandler
from app.workflows import build_stage2_workflow


def _cleanup_job_temp_files(temp_dir: Path, job_id: str, extra_paths: list[Path] | None = None) -> None:
    candidates = list(extra_paths or []) + (list(temp_dir.glob(f"{job_id}_*")) if temp_dir.is_dir() else [])
    for path in dict.fromkeys(candidates):
        shutil.rmtree(path, ignore_errors=True) if path.is_dir() else path.unlink(missing_ok=True)


def _move_file_atomic(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    try: os.replace(src, dst)
    except OSError: shutil.move(str(src), str(dst))


async def handle_stage2_animate(ctx: JobContext, settings: Settings) -> None:
    if not ctx.shot_id: raise ValueError("stage2_animate job requires a shot_id.")
    shot_id, project_id = ctx.shot_id, ctx.project_id
    settings.temp_dir.mkdir(parents=True, exist_ok=True)
    temp_clip_path = settings.temp_dir / f"{ctx.job_id}_{shot_id}.mp4"

    try:
        with connection_ctx(ctx.db_path) as conn:
            if (row := conn.execute("SELECT * FROM shots WHERE id = ?", (shot_id,)).fetchone()) is None:
                raise RuntimeError(f"Shot '{shot_id}' not found.")
            shot = dict(row)
        project_id = shot["project_id"]
        if not (start_rel := shot.get("start_frame_path")):
            raise ValueError(f"Shot '{shot_id}' has no start_frame_path.")

        up_start = await upload_media_asset(ctx.comfy_client, settings.media_dir, start_rel, f"shot_{shot_id}_start{Path(start_rel).suffix or '.png'}", subfolder="higgs_stage2", missing_label="keyframe asset")
        up_end = await upload_media_asset(ctx.comfy_client, settings.media_dir, end_rel, f"shot_{shot_id}_end{Path(end_rel).suffix or '.png'}", subfolder="higgs_stage2", missing_label="keyframe asset") if (end_rel := shot.get("end_frame_path")) else None

        p = ctx.payload
        seed = p.get("seed") if p.get("seed") is not None else shot.get("seed")
        wf = build_stage2_workflow(
            prompt=shot["prompt"], start_image=up_start, end_image=up_end,
            camera_preset=str(p.get("camera_preset") or shot.get("camera_preset") or "static"),
            negative_prompt=shot.get("negative_prompt") or None,
            duration_sec=int(p.get("duration_sec") or shot.get("duration_sec") or 3),
            width=int(p.get("width", 640)), height=int(p.get("height", 360)),
            seed=int(seed) if seed is not None else None, steps=int(p.get("steps", 4)),
            cfg=float(p.get("cfg", 1.0)), shift=float(p.get("shift", 5.0)), filename_prefix=f"stage2_{shot_id}",
        )
        video_bytes = await run_comfy_and_download(ctx, wf, preferred_node="15", output_keys=("gifs", "videos"), kind_label="videos", progress_offset=0.0, progress_span=0.95, stage_label="Stage 2")
        if ctx.is_cancelled: raise ComfyInterruptedError("Stage 2 job cancelled after downloading output.")
        temp_clip_path.write_bytes(video_bytes)
        if ctx.is_cancelled: raise ComfyInterruptedError("Stage 2 job cancelled before finalizing clip.")

        _move_file_atomic(temp_clip_path, settings.clips_dir / f"{shot_id}.mp4")
        clip_rel = f"clips/{shot_id}.mp4"
        with connection_ctx(ctx.db_path) as conn:
            conn.execute("UPDATE shots SET base_clip_path = ?, status = 'animated', updated_at = CURRENT_TIMESTAMP WHERE id = ?", (clip_rel, shot_id))
        await ctx.emit_event("shot_update", {"shot_id": shot_id, "project_id": project_id, "status": "animated", "base_clip_path": clip_rel})
    except (Exception, asyncio.CancelledError):
        _cleanup_job_temp_files(settings.temp_dir, ctx.job_id, [temp_clip_path])
        await mark_shot_failed_and_emit(ctx, shot_id, project_id)
        raise


def make_stage2_handler(settings: Settings) -> JobHandler: return make_stage_handler(handle_stage2_animate, settings)
