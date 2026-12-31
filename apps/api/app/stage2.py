from __future__ import annotations

import asyncio
import os
import shutil
from pathlib import Path
from typing import Any

from app.comfy_client import ComfyClient, ComfyInterruptedError
from app.config import Settings
from app.db import connection_ctx, get_connection
from app.queue import JobContext, JobHandler
from app.workflows import build_stage2_workflow


def _extract_first_output_video(
    history: dict[str, Any],
    prompt_id: str,
) -> dict[str, Any]:
    """Return the first ComfyUI output video descriptor for prompt_id."""
    entry = history.get(prompt_id)
    if not isinstance(entry, dict):
        raise RuntimeError(f"ComfyUI history missing entry for prompt '{prompt_id}'.")

    outputs = entry.get("outputs") or {}
    preferred = outputs.get("15")
    candidates = [preferred] if isinstance(preferred, dict) else []
    candidates.extend(
        node_out
        for node_id, node_out in outputs.items()
        if node_id != "15" and isinstance(node_out, dict)
    )

    for node_out in candidates:
        for key in ("gifs", "videos"):
            items = node_out.get(key) or []
            if items and isinstance(items[0], dict) and items[0].get("filename"):
                return items[0]

    raise RuntimeError(f"ComfyUI prompt '{prompt_id}' produced no output videos.")


async def _upload_stage2_frame(
    comfy_client: ComfyClient,
    media_dir: Path,
    rel_path: str,
    upload_name: str,
) -> str:
    """Read a Stage 1 keyframe under media_dir and upload it to ComfyUI input/."""
    local_path = media_dir / rel_path
    if not local_path.is_file():
        raise FileNotFoundError(f"Referenced keyframe asset not found: {local_path}")
    return await comfy_client.upload_image(
        local_path.read_bytes(),
        upload_name,
        subfolder="higgs_stage2",
    )


def _load_shot(db_path: Path, shot_id: str) -> dict[str, Any]:
    """Load the shot row from SQLite or raise RuntimeError if missing."""
    conn = get_connection(db_path)
    try:
        row = conn.execute("SELECT * FROM shots WHERE id = ?", (shot_id,)).fetchone()
        if row is None:
            raise RuntimeError(f"Shot '{shot_id}' not found.")
        return dict(row)
    finally:
        conn.close()


def _mark_shot_failed(db_path: Path, shot_id: str) -> None:
    """Persist failed status on a shot after Stage 2 error or interruption."""
    with connection_ctx(db_path) as conn:
        conn.execute(
            """
            UPDATE shots
            SET status = 'failed', updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (shot_id,),
        )


def _cleanup_job_temp_files(
    temp_dir: Path,
    job_id: str,
    extra_paths: list[Path] | None = None,
) -> None:
    """Delete any partial or temporary artifacts created for a Stage 2 job."""
    candidates: list[Path] = list(extra_paths or [])
    if temp_dir.is_dir():
        candidates.extend(temp_dir.glob(f"{job_id}_*"))

    seen: set[Path] = set()
    for path in candidates:
        if path in seen:
            continue
        seen.add(path)
        if path.is_dir():
            shutil.rmtree(path, ignore_errors=True)
        else:
            path.unlink(missing_ok=True)


def _move_file_atomic(src: Path, dst: Path) -> None:
    """Atomically move src to dst on same filesystem, falling back to shutil.move."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.replace(src, dst)
    except OSError:
        shutil.move(str(src), str(dst))


async def handle_stage2_animate(ctx: JobContext, settings: Settings) -> None:
    """Execute a Stage 2 Wan 2.2 I2V / FLF2V animation job for an approved shot."""
    if not ctx.shot_id:
        raise ValueError("stage2_animate job requires a shot_id.")

    shot_id = ctx.shot_id
    project_id = ctx.project_id
    settings.temp_dir.mkdir(parents=True, exist_ok=True)
    temp_clip_path = settings.temp_dir / f"{ctx.job_id}_{shot_id}.mp4"

    try:
        shot = _load_shot(ctx.db_path, shot_id)
        project_id = shot["project_id"]

        start_rel = shot.get("start_frame_path")
        if not start_rel:
            raise ValueError(f"Shot '{shot_id}' has no start_frame_path.")

        start_ext = Path(start_rel).suffix or ".png"
        uploaded_start = await _upload_stage2_frame(
            ctx.comfy_client,
            settings.media_dir,
            start_rel,
            f"shot_{shot_id}_start{start_ext}",
        )

        uploaded_end: str | None = None
        end_rel = shot.get("end_frame_path")
        if end_rel:
            end_ext = Path(end_rel).suffix or ".png"
            uploaded_end = await _upload_stage2_frame(
                ctx.comfy_client,
                settings.media_dir,
                end_rel,
                f"shot_{shot_id}_end{end_ext}",
            )

        payload = ctx.payload
        camera_preset = str(
            payload.get("camera_preset") or shot.get("camera_preset") or "static"
        )
        duration_sec = int(
            payload.get("duration_sec") or shot.get("duration_sec") or 3
        )
        seed = payload.get("seed") if payload.get("seed") is not None else shot.get("seed")

        workflow = build_stage2_workflow(
            prompt=shot["prompt"],
            start_image=uploaded_start,
            end_image=uploaded_end,
            camera_preset=camera_preset,
            negative_prompt=shot.get("negative_prompt") or None,
            duration_sec=duration_sec,
            width=int(payload.get("width", 640)),
            height=int(payload.get("height", 360)),
            seed=int(seed) if seed is not None else None,
            steps=int(payload.get("steps", 4)),
            cfg=float(payload.get("cfg", 1.0)),
            shift=float(payload.get("shift", 5.0)),
            filename_prefix=f"stage2_{shot_id}",
        )

        async def on_progress(pct: float, data: dict[str, Any]) -> None:
            pid = data.get("prompt_id")
            await ctx.update_progress(
                pct * 0.95,
                comfy_prompt_id=pid if isinstance(pid, str) else None,
            )

        prompt_id, _result = await ctx.comfy_client.run_prompt(
            workflow,
            on_progress=on_progress,
        )
        await ctx.set_comfy_prompt_id(prompt_id)

        if ctx.is_cancelled:
            raise ComfyInterruptedError("Stage 2 job cancelled before downloading output.")

        history = await ctx.comfy_client.get_history(prompt_id)
        vid_meta = _extract_first_output_video(history, prompt_id)
        video_bytes = await ctx.comfy_client.get_view(
            vid_meta["filename"],
            subfolder=vid_meta.get("subfolder", ""),
            folder_type=vid_meta.get("type", "output"),
        )
        if not video_bytes:
            raise RuntimeError(
                f"Downloaded empty video output for ComfyUI prompt '{prompt_id}'."
            )

        if ctx.is_cancelled:
            raise ComfyInterruptedError("Stage 2 job cancelled after downloading output.")

        temp_clip_path.write_bytes(video_bytes)
        if ctx.is_cancelled:
            raise ComfyInterruptedError("Stage 2 job cancelled before finalizing clip.")

        final_clip_path = settings.clips_dir / f"{shot_id}.mp4"
        _move_file_atomic(temp_clip_path, final_clip_path)
        clip_rel_path = f"clips/{shot_id}.mp4"

        with connection_ctx(ctx.db_path) as conn:
            conn.execute(
                """
                UPDATE shots
                SET base_clip_path = ?,
                    status = 'animated',
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (clip_rel_path, shot_id),
            )

        await ctx.emit_event(
            "shot_update",
            {
                "shot_id": shot_id,
                "project_id": project_id,
                "status": "animated",
                "base_clip_path": clip_rel_path,
            },
        )
    except (Exception, asyncio.CancelledError):
        _cleanup_job_temp_files(settings.temp_dir, ctx.job_id, [temp_clip_path])
        _mark_shot_failed(ctx.db_path, shot_id)
        await ctx.emit_event(
            "shot_update",
            {
                "shot_id": shot_id,
                "project_id": project_id,
                "status": "failed",
            },
        )
        raise


def make_stage2_handler(settings: Settings) -> JobHandler:
    """Create a GpuJobQueue handler bound to the provided Settings."""

    async def _handler(ctx: JobContext) -> None:
        await handle_stage2_animate(ctx, settings)

    return _handler
