from __future__ import annotations

import asyncio
import json
import sqlite3
from pathlib import Path
from typing import Any

from app.comfy_client import ComfyClient, ComfyInterruptedError
from app.config import Settings
from app.db import connection_ctx, get_connection
from app.queue import JobContext, JobHandler
from app.workflows import (
    CharacterRef,
    LocationRef,
    build_stage1_workflow,
    compose_stage1_prompt,
)


def _extract_first_output_image(
    history: dict[str, Any],
    prompt_id: str,
) -> dict[str, Any]:
    """Return the first ComfyUI output image descriptor for prompt_id."""
    entry = history.get(prompt_id)
    if not isinstance(entry, dict):
        raise RuntimeError(f"ComfyUI history missing entry for prompt '{prompt_id}'.")

    outputs = entry.get("outputs") or {}
    preferred = outputs.get("13")
    candidates = [preferred] if isinstance(preferred, dict) else []
    candidates.extend(
        node_out
        for node_id, node_out in outputs.items()
        if node_id != "13" and isinstance(node_out, dict)
    )

    for node_out in candidates:
        images = node_out.get("images") or []
        if images and isinstance(images[0], dict) and images[0].get("filename"):
            return images[0]

    raise RuntimeError(f"ComfyUI prompt '{prompt_id}' produced no output images.")


async def _upload_media_ref(
    comfy_client: ComfyClient,
    media_dir: Path,
    rel_path: str,
    upload_name: str,
) -> str:
    """Read a local media file under media_dir and upload it to ComfyUI input/."""
    local_path = media_dir / rel_path
    if not local_path.is_file():
        raise FileNotFoundError(f"Referenced media asset not found: {local_path}")
    return await comfy_client.upload_image(
        local_path.read_bytes(),
        upload_name,
        subfolder="higgs_stage1",
    )


async def _execute_stage1_prompt(
    ctx: JobContext,
    workflow: dict[str, Any],
    *,
    progress_offset: float,
    progress_span: float,
) -> bytes:
    """Run a single Stage 1 ComfyUI prompt and download the resulting PNG bytes."""

    async def on_progress(pct: float, data: dict[str, Any]) -> None:
        scaled = progress_offset + pct * progress_span
        pid = data.get("prompt_id")
        await ctx.update_progress(
            scaled,
            comfy_prompt_id=pid if isinstance(pid, str) else None,
        )

    prompt_id, _result = await ctx.comfy_client.run_prompt(
        workflow,
        on_progress=on_progress,
    )
    await ctx.set_comfy_prompt_id(prompt_id)

    if ctx.is_cancelled:
        raise ComfyInterruptedError("Stage 1 job cancelled before downloading output.")

    history = await ctx.comfy_client.get_history(prompt_id)
    img_meta = _extract_first_output_image(history, prompt_id)
    return await ctx.comfy_client.get_view(
        img_meta["filename"],
        subfolder=img_meta.get("subfolder", ""),
        folder_type=img_meta.get("type", "output"),
    )


def _load_shot_context(
    db_path: Path,
    shot_id: str,
) -> tuple[dict[str, Any], dict[str, Any] | None, dict[str, Any] | None]:
    """Load the shot row plus optional linked character and location rows."""
    conn = get_connection(db_path)
    try:
        shot_row = conn.execute(
            "SELECT * FROM shots WHERE id = ?", (shot_id,)
        ).fetchone()
        if shot_row is None:
            raise RuntimeError(f"Shot '{shot_id}' not found.")

        char_row: sqlite3.Row | None = None
        if shot_row["character_id"]:
            char_row = conn.execute(
                "SELECT * FROM characters WHERE id = ?",
                (shot_row["character_id"],),
            ).fetchone()

        loc_row: sqlite3.Row | None = None
        if shot_row["location_id"]:
            loc_row = conn.execute(
                "SELECT * FROM locations WHERE id = ?",
                (shot_row["location_id"],),
            ).fetchone()

        return (
            dict(shot_row),
            dict(char_row) if char_row is not None else None,
            dict(loc_row) if loc_row is not None else None,
        )
    finally:
        conn.close()


def _mark_shot_failed(db_path: Path, shot_id: str) -> None:
    """Persist failed status on a shot after Stage 1 error or interruption."""
    with connection_ctx(db_path) as conn:
        conn.execute(
            """
            UPDATE shots
            SET status = 'failed', updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (shot_id,),
        )


async def handle_stage1_keyframe(ctx: JobContext, settings: Settings) -> None:
    """Execute a Stage 1 keyframe generation job for a shot."""
    if not ctx.shot_id:
        raise ValueError("stage1_keyframe job requires a shot_id.")

    shot_id = ctx.shot_id
    project_id = ctx.project_id

    try:
        shot, character, location = _load_shot_context(ctx.db_path, shot_id)
        project_id = shot["project_id"]

        char_refs: list[CharacterRef] = []
        char_tokens: list[str] = []
        if character is not None:
            if character.get("prompt_tokens"):
                char_tokens.append(character["prompt_tokens"])
            ref_paths = json.loads(character["reference_paths_json"])
            if ref_paths:
                first_rel = ref_paths[0]
                ext = Path(first_rel).suffix or ".png"
                uploaded_char = await _upload_media_ref(
                    ctx.comfy_client,
                    settings.media_dir,
                    first_rel,
                    f"char_{character['id']}{ext}",
                )
                char_refs.append(
                    CharacterRef(
                        image=uploaded_char,
                        weight=float(character["face_weight"]),
                    )
                )

        loc_ref: LocationRef | None = None
        loc_tokens: str | None = None
        if location is not None:
            loc_tokens = location.get("prompt_tokens") or None
            anchor_rel = location["anchor_image_path"]
            ext = Path(anchor_rel).suffix or ".png"
            uploaded_loc = await _upload_media_ref(
                ctx.comfy_client,
                settings.media_dir,
                anchor_rel,
                f"loc_{location['id']}{ext}",
            )
            loc_ref = LocationRef(
                image=uploaded_loc,
                weight=float(location["scene_weight"]),
            )

        composed_start_prompt = compose_stage1_prompt(
            shot["prompt"],
            character_tokens=char_tokens,
            location_tokens=loc_tokens,
        )
        negative_prompt = shot["negative_prompt"] or None
        seed = shot["seed"]

        include_end_frame = bool(ctx.payload.get("include_end_frame", False))
        start_span = 0.48 if include_end_frame else 0.95

        start_workflow = build_stage1_workflow(
            prompt=composed_start_prompt,
            negative_prompt=negative_prompt,
            seed=seed,
            characters=char_refs,
            location=loc_ref,
            filename_prefix=f"stage1_{shot_id}_start",
        )
        start_bytes = await _execute_stage1_prompt(
            ctx,
            start_workflow,
            progress_offset=0.0,
            progress_span=start_span,
        )

        settings.keyframes_dir.mkdir(parents=True, exist_ok=True)
        start_file = settings.keyframes_dir / f"{shot_id}_start.png"
        start_file.write_bytes(start_bytes)
        start_rel_path = f"keyframes/{shot_id}_start.png"

        end_file = settings.keyframes_dir / f"{shot_id}_end.png"
        end_rel_path: str | None = None

        if include_end_frame:
            raw_end_prompt = ctx.payload.get("end_frame_prompt")
            if isinstance(raw_end_prompt, str) and raw_end_prompt.strip():
                composed_end_prompt = compose_stage1_prompt(
                    raw_end_prompt,
                    character_tokens=char_tokens,
                    location_tokens=loc_tokens,
                )
            else:
                composed_end_prompt = composed_start_prompt

            raw_end_seed = ctx.payload.get("end_frame_seed")
            if raw_end_seed is not None:
                end_seed = int(raw_end_seed)
            else:
                base_seed = int(seed) if seed is not None else 4242
                end_seed = base_seed + 1

            end_workflow = build_stage1_workflow(
                prompt=composed_start_prompt,
                negative_prompt=negative_prompt,
                seed=seed,
                characters=char_refs,
                location=loc_ref,
                end_frame_prompt=composed_end_prompt,
                end_frame_seed=end_seed,
                filename_prefix=f"stage1_{shot_id}_end",
            )
            end_bytes = await _execute_stage1_prompt(
                ctx,
                end_workflow,
                progress_offset=0.5,
                progress_span=0.48,
            )
            end_file.write_bytes(end_bytes)
            end_rel_path = f"keyframes/{shot_id}_end.png"
        else:
            end_file.unlink(missing_ok=True)

        if ctx.is_cancelled:
            raise ComfyInterruptedError("Stage 1 job cancelled before saving state.")

        with connection_ctx(ctx.db_path) as conn:
            conn.execute(
                """
                UPDATE shots
                SET start_frame_path = ?,
                    end_frame_path = ?,
                    status = 'keyframe_ready',
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (start_rel_path, end_rel_path, shot_id),
            )

        await ctx.emit_event(
            "shot_update",
            {
                "shot_id": shot_id,
                "project_id": project_id,
                "status": "keyframe_ready",
                "start_frame_path": start_rel_path,
                "end_frame_path": end_rel_path,
            },
        )
    except (Exception, asyncio.CancelledError):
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


def make_stage1_handler(settings: Settings) -> JobHandler:
    """Create a GpuJobQueue handler bound to the provided Settings."""

    async def _handler(ctx: JobContext) -> None:
        await handle_stage1_keyframe(ctx, settings)

    return _handler
