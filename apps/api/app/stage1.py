from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from app._pipeline import make_stage_handler, mark_shot_failed_and_emit, run_comfy_and_download, upload_media_asset
from app.comfy_client import ComfyInterruptedError
from app.config import Settings
from app.db import connection_ctx
from app.queue import JobContext, JobHandler
from app.workflows import CharacterRef, LocationRef, build_stage1_workflow, compose_stage1_prompt


def _load_shot_context(db_path: Path, shot_id: str) -> tuple[dict[str, Any], dict[str, Any] | None, dict[str, Any] | None]:
    with connection_ctx(db_path) as conn:
        if (shot_row := conn.execute("SELECT * FROM shots WHERE id = ?", (shot_id,)).fetchone()) is None:
            raise RuntimeError(f"Shot '{shot_id}' not found.")
        char_row = conn.execute("SELECT * FROM characters WHERE id = ?", (shot_row["character_id"],)).fetchone() if shot_row["character_id"] else None
        loc_row = conn.execute("SELECT * FROM locations WHERE id = ?", (shot_row["location_id"],)).fetchone() if shot_row["location_id"] else None
        return dict(shot_row), dict(char_row) if char_row is not None else None, dict(loc_row) if loc_row is not None else None


async def handle_stage1_keyframe(ctx: JobContext, settings: Settings) -> None:
    if not ctx.shot_id: raise ValueError("stage1_keyframe job requires a shot_id.")
    shot_id, project_id = ctx.shot_id, ctx.project_id
    try:
        shot, character, location = _load_shot_context(ctx.db_path, shot_id)
        project_id = shot["project_id"]
        char_refs, char_tokens = [], []
        if character is not None:
            if character.get("prompt_tokens"): char_tokens.append(character["prompt_tokens"])
            if ref_paths := json.loads(character["reference_paths_json"]):
                up = await upload_media_asset(ctx.comfy_client, settings.media_dir, ref_paths[0], f"char_{character['id']}{Path(ref_paths[0]).suffix or '.png'}", subfolder="higgs_stage1")
                char_refs.append(CharacterRef(image=up, weight=float(character["face_weight"])))

        loc_ref, loc_tokens = None, None
        if location is not None:
            loc_tokens, anchor_rel = location.get("prompt_tokens") or None, location["anchor_image_path"]
            up = await upload_media_asset(ctx.comfy_client, settings.media_dir, anchor_rel, f"loc_{location['id']}{Path(anchor_rel).suffix or '.png'}", subfolder="higgs_stage1")
            loc_ref = LocationRef(image=up, weight=float(location["scene_weight"]))

        composed_start = compose_stage1_prompt(shot["prompt"], character_tokens=char_tokens, location_tokens=loc_tokens)
        neg, seed, include_end = shot["negative_prompt"] or None, shot["seed"], bool(ctx.payload.get("include_end_frame", False))
        start_wf = build_stage1_workflow(prompt=composed_start, negative_prompt=neg, seed=seed, characters=char_refs, location=loc_ref, filename_prefix=f"stage1_{shot_id}_start")
        start_bytes = await run_comfy_and_download(ctx, start_wf, preferred_node="13", output_keys=("images",), kind_label="images", progress_offset=0.0, progress_span=0.48 if include_end else 0.95, stage_label="Stage 1")

        settings.keyframes_dir.mkdir(parents=True, exist_ok=True)
        (settings.keyframes_dir / f"{shot_id}_start.png").write_bytes(start_bytes)
        start_rel, end_file, end_rel = f"keyframes/{shot_id}_start.png", settings.keyframes_dir / f"{shot_id}_end.png", None

        if include_end:
            raw_ep, raw_es = ctx.payload.get("end_frame_prompt"), ctx.payload.get("end_frame_seed")
            composed_end = compose_stage1_prompt(raw_ep, character_tokens=char_tokens, location_tokens=loc_tokens) if isinstance(raw_ep, str) and raw_ep.strip() else composed_start
            end_seed = int(raw_es) if raw_es is not None else (int(seed) if seed is not None else 4242) + 1
            end_wf = build_stage1_workflow(prompt=composed_start, negative_prompt=neg, seed=seed, characters=char_refs, location=loc_ref, end_frame_prompt=composed_end, end_frame_seed=end_seed, filename_prefix=f"stage1_{shot_id}_end")
            end_bytes = await run_comfy_and_download(ctx, end_wf, preferred_node="13", output_keys=("images",), kind_label="images", progress_offset=0.5, progress_span=0.48, stage_label="Stage 1")
            end_file.write_bytes(end_bytes)
            end_rel = f"keyframes/{shot_id}_end.png"
        else:
            end_file.unlink(missing_ok=True)

        if ctx.is_cancelled: raise ComfyInterruptedError("Stage 1 job cancelled before saving state.")
        with connection_ctx(ctx.db_path) as conn:
            conn.execute("UPDATE shots SET start_frame_path = ?, end_frame_path = ?, status = 'keyframe_ready', updated_at = CURRENT_TIMESTAMP WHERE id = ?", (start_rel, end_rel, shot_id))
        await ctx.emit_event("shot_update", {"shot_id": shot_id, "project_id": project_id, "status": "keyframe_ready", "start_frame_path": start_rel, "end_frame_path": end_rel})
    except (Exception, asyncio.CancelledError):
        await mark_shot_failed_and_emit(ctx, shot_id, project_id)
        raise


def make_stage1_handler(settings: Settings) -> JobHandler: return make_stage_handler(handle_stage1_keyframe, settings)
