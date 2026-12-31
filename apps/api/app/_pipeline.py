from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import Any

from app.comfy_client import ComfyClient, ComfyInterruptedError
from app.config import Settings
from app.db import connection_ctx
from app.queue import JobContext, JobHandler


def extract_first_output(
    history: dict[str, Any], prompt_id: str, *, preferred_node: str, output_keys: Sequence[str], kind_label: str
) -> dict[str, Any]:
    if not isinstance(entry := history.get(prompt_id), dict):
        raise RuntimeError(f"ComfyUI history missing entry for prompt '{prompt_id}'.")
    outputs = entry.get("outputs") or {}
    pref = outputs.get(preferred_node)
    candidates = ([pref] if isinstance(pref, dict) else []) + [o for nid, o in outputs.items() if nid != preferred_node and isinstance(o, dict)]
    for node_out in candidates:
        for key in output_keys:
            if (items := node_out.get(key) or []) and isinstance(items[0], dict) and items[0].get("filename"):
                return items[0]
    raise RuntimeError(f"ComfyUI prompt '{prompt_id}' produced no output {kind_label}.")


async def upload_media_asset(
    comfy_client: ComfyClient, media_dir: Path, rel_path: str, upload_name: str, *, subfolder: str, missing_label: str = "media asset"
) -> str:
    local_path = media_dir / rel_path
    if not local_path.is_file():
        raise FileNotFoundError(f"Referenced {missing_label} not found: {local_path}")
    return await comfy_client.upload_image(local_path.read_bytes(), upload_name, subfolder=subfolder)


async def run_comfy_and_download(
    ctx: JobContext, workflow: dict[str, Any], *, preferred_node: str, output_keys: Sequence[str],
    kind_label: str, progress_offset: float = 0.0, progress_span: float = 1.0, stage_label: str = "Stage",
) -> bytes:
    async def on_progress(pct: float, data: dict[str, Any]) -> None:
        pid = data.get("prompt_id")
        await ctx.update_progress(progress_offset + pct * progress_span, comfy_prompt_id=pid if isinstance(pid, str) else None)

    prompt_id, _ = await ctx.comfy_client.run_prompt(workflow, on_progress=on_progress)
    await ctx.set_comfy_prompt_id(prompt_id)
    if ctx.is_cancelled:
        raise ComfyInterruptedError(f"{stage_label} job cancelled before downloading output.")
    meta = extract_first_output(await ctx.comfy_client.get_history(prompt_id), prompt_id, preferred_node=preferred_node, output_keys=output_keys, kind_label=kind_label)
    data = await ctx.comfy_client.get_view(meta["filename"], subfolder=meta.get("subfolder", ""), folder_type=meta.get("type", "output"))
    if not data:
        raise RuntimeError(f"Downloaded empty {kind_label} output for ComfyUI prompt '{prompt_id}'.")
    return data


async def mark_shot_failed_and_emit(ctx: JobContext, shot_id: str, project_id: str | None) -> None:
    with connection_ctx(ctx.db_path) as conn:
        conn.execute("UPDATE shots SET status = 'failed', updated_at = CURRENT_TIMESTAMP WHERE id = ?", (shot_id,))
    await ctx.emit_event("shot_update", {"shot_id": shot_id, "project_id": project_id, "status": "failed"})


def make_stage_handler(fn: Callable[[JobContext, Settings], Awaitable[None]], settings: Settings) -> JobHandler:
    async def _handler(ctx: JobContext) -> None: await fn(ctx, settings)
    return _handler
