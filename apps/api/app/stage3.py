from __future__ import annotations

import asyncio
import json
import uuid
from pathlib import Path
from typing import Any

from app.comfy_client import ComfyInterruptedError
from app.config import Settings
from app.db import connection_ctx, get_connection
from app.postprocess import PostprocessCancelledError, run_postprocess
from app.queue import JobContext, JobHandler


def _load_export_shots(
    db_path: Path,
    project_id: str,
    requested_shot_ids: list[str] | None,
) -> list[dict[str, Any]]:
    """Load validated animated shots for a project export in playback order."""
    conn = get_connection(db_path)
    try:
        project_row = conn.execute(
            "SELECT 1 FROM projects WHERE id = ?", (project_id,)
        ).fetchone()
        if project_row is None:
            raise RuntimeError(f"Project '{project_id}' not found.")

        rows = conn.execute(
            """
            SELECT * FROM shots
            WHERE project_id = ?
            ORDER BY order_index ASC, created_at ASC, rowid ASC
            """,
            (project_id,),
        ).fetchall()
        shots = [dict(row) for row in rows]
    finally:
        conn.close()

    if requested_shot_ids is not None:
        if not requested_shot_ids:
            raise RuntimeError("No shot_ids provided for export.")
        by_id = {s["id"]: s for s in shots}
        selected: list[dict[str, Any]] = []
        for sid in requested_shot_ids:
            shot = by_id.get(sid)
            if shot is None:
                raise RuntimeError(
                    f"Shot '{sid}' does not belong to project '{project_id}'."
                )
            if shot["status"] != "animated" or not shot.get("base_clip_path"):
                raise RuntimeError(
                    f"Shot '{sid}' is not animated with a base clip."
                )
            selected.append(shot)
        return selected

    selected = [
        s for s in shots if s["status"] == "animated" and s.get("base_clip_path")
    ]
    if not selected:
        raise RuntimeError(
            f"Project '{project_id}' has no animated shots ready for export."
        )
    return selected


async def handle_stage3_export(ctx: JobContext, settings: Settings) -> None:
    """Execute a Stage 3 RIFE + Real-ESRGAN + FFmpeg export job for a project."""
    if not ctx.project_id:
        raise ValueError("stage3_export job requires a project_id.")

    project_id = ctx.project_id
    raw_shot_ids = ctx.payload.get("shot_ids")
    requested_shot_ids = list(raw_shot_ids) if raw_shot_ids is not None else None
    resolution = str(ctx.payload.get("resolution") or "1920x1080")
    fps = int(ctx.payload.get("fps") or 24)
    export_id = str(ctx.payload.get("export_id") or uuid.uuid4())

    selected_shots = _load_export_shots(ctx.db_path, project_id, requested_shot_ids)
    resolved_shot_ids = [s["id"] for s in selected_shots]

    clip_paths: list[Path] = []
    for shot in selected_shots:
        rel_path = str(shot["base_clip_path"])
        clip_path = settings.media_dir / rel_path
        if not clip_path.is_file():
            raise RuntimeError(
                f"Animated clip file not found for shot '{shot['id']}': {clip_path}"
            )
        clip_paths.append(clip_path)

    async def on_progress(pct: float) -> None:
        await ctx.update_progress(pct)

    output_path: Path | None = None
    try:
        output_path = await run_postprocess(
            clip_paths,
            settings,
            export_id=export_id,
            resolution=resolution,
            fps=fps,
            progress_callback=on_progress,
            cancel_check=lambda: ctx.is_cancelled,
        )
        if ctx.is_cancelled:
            raise PostprocessCancelledError("Stage 3 export cancelled.")
    except (PostprocessCancelledError, asyncio.CancelledError) as exc:
        if output_path is not None:
            output_path.unlink(missing_ok=True)
        else:
            (settings.exports_dir / f"{export_id}.mp4").unlink(missing_ok=True)
        if isinstance(exc, PostprocessCancelledError) or ctx.is_cancelled:
            raise ComfyInterruptedError("Stage 3 export cancelled.") from exc
        raise

    output_rel = f"exports/{export_id}.mp4"
    shot_ids_json = json.dumps(resolved_shot_ids)

    with connection_ctx(ctx.db_path) as conn:
        conn.execute(
            """
            INSERT INTO exports (
                id, project_id, output_path, shot_ids_json, resolution, fps
            )
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (export_id, project_id, output_rel, shot_ids_json, resolution, fps),
        )
        row = conn.execute(
            "SELECT * FROM exports WHERE id = ?", (export_id,)
        ).fetchone()

    await ctx.emit_event(
        "export_complete",
        {
            "export_id": export_id,
            "id": export_id,
            "project_id": project_id,
            "job_id": ctx.job_id,
            "output_path": output_rel,
            "shot_ids": resolved_shot_ids,
            "resolution": resolution,
            "fps": fps,
            "created_at": row["created_at"] if row is not None else None,
        },
    )


def make_stage3_handler(settings: Settings) -> JobHandler:
    """Create a GpuJobQueue handler bound to the provided Settings."""

    async def _handler(ctx: JobContext) -> None:
        await handle_stage3_export(ctx, settings)

    return _handler
