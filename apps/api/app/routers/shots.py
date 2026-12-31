from __future__ import annotations

import sqlite3
import uuid
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Request, Response, status

from app.db import get_db
from app.models import AnimateShotRequest, GenerateKeyframeRequest, JobRead, JobStage, ShotCreate, ShotRead, ShotUpdate
from app.routers._uploads import apply_patch_updates, delete_by_id, ensure_exists, fetch_or_404, get_job_queue

router = APIRouter(tags=["shots"])
_REQ_FIELDS = ("order_index", "prompt", "negative_prompt", "camera_preset", "duration_sec")
_OPT_FIELDS = ("character_id", "location_id", "seed")
_KEYFRAME_ALLOWED = frozenset({"draft", "keyframe_ready", "keyframe_approved", "failed"})
_ANIMATE_ALLOWED = frozenset({"keyframe_approved", "animated"})


async def _transition_and_enqueue(
    conn: sqlite3.Connection, request: Request, shot_id: str, prev_status: str, next_status: str,
    project_id: str, stage: JobStage, payload: dict[str, Any],
) -> JobRead:
    jq = get_job_queue(request)
    with conn:
        conn.execute("UPDATE shots SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (next_status, shot_id))
    try:
        job = await jq.enqueue(stage, shot_id=shot_id, project_id=project_id, payload=payload)
    except Exception:
        with conn:
            conn.execute("UPDATE shots SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (prev_status, shot_id))
        raise
    jq._broadcast("shot_update", {"shot_id": shot_id, "project_id": project_id, "status": next_status})
    return job


@router.post("/api/projects/{project_id}/shots", response_model=ShotRead, status_code=status.HTTP_201_CREATED)
def create_shot(project_id: str, payload: ShotCreate, conn: sqlite3.Connection = Depends(get_db)) -> ShotRead:
    ensure_exists(conn, "projects", project_id, "Project")
    if payload.character_id is not None: ensure_exists(conn, "characters", payload.character_id, "Character")
    if payload.location_id is not None: ensure_exists(conn, "locations", payload.location_id, "Location")
    sid = str(uuid.uuid4())
    with conn:
        conn.execute(
            "INSERT INTO shots (id, project_id, order_index, prompt, negative_prompt, character_id, location_id, camera_preset, duration_sec, seed, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'draft')",
            (sid, project_id, payload.order_index, payload.prompt, payload.negative_prompt, payload.character_id, payload.location_id, payload.camera_preset, payload.duration_sec, payload.seed),
        )
    return ShotRead(**dict(fetch_or_404(conn, "shots", sid, "Shot")))


@router.patch("/api/shots/{shot_id}", response_model=ShotRead)
def update_shot(shot_id: str, payload: ShotUpdate, conn: sqlite3.Connection = Depends(get_db)) -> ShotRead:
    ensure_exists(conn, "shots", shot_id, "Shot")
    updates = payload.model_dump(exclude_unset=True)
    if updates.get("character_id") is not None: ensure_exists(conn, "characters", updates["character_id"], "Character")
    if updates.get("location_id") is not None: ensure_exists(conn, "locations", updates["location_id"], "Location")
    apply_patch_updates(conn, "shots", shot_id, updates, required_fields=_REQ_FIELDS, optional_fields=_OPT_FIELDS)
    return ShotRead(**dict(fetch_or_404(conn, "shots", shot_id, "Shot")))


@router.delete("/api/shots/{shot_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_shot(shot_id: str, conn: sqlite3.Connection = Depends(get_db)) -> Response:
    return delete_by_id(conn, "shots", shot_id, "Shot")


@router.post("/api/shots/{shot_id}/generate-keyframe", response_model=JobRead, status_code=status.HTTP_202_ACCEPTED)
async def generate_keyframe(shot_id: str, request: Request, payload: GenerateKeyframeRequest | None = Body(default=None), conn: sqlite3.Connection = Depends(get_db)) -> JobRead:
    row = fetch_or_404(conn, "shots", shot_id, "Shot")
    if (cur := row["status"]) not in _KEYFRAME_ALLOWED:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Cannot generate keyframe while shot '{shot_id}' is in '{cur}' state.")
    return await _transition_and_enqueue(conn, request, shot_id, cur, "keyframe_pending", row["project_id"], "stage1_keyframe", (payload or GenerateKeyframeRequest()).model_dump())


@router.post("/api/shots/{shot_id}/approve-keyframe", response_model=ShotRead)
def approve_keyframe(shot_id: str, request: Request, conn: sqlite3.Connection = Depends(get_db)) -> ShotRead:
    row = fetch_or_404(conn, "shots", shot_id, "Shot")
    if (cur := row["status"]) == "keyframe_approved": return ShotRead(**dict(row))
    if cur != "keyframe_ready":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Cannot approve keyframe when shot status is '{cur}'; expected 'keyframe_ready'.")
    if not row["start_frame_path"]:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot approve keyframe without a generated start frame.")
    with conn:
        conn.execute("UPDATE shots SET status = 'keyframe_approved', updated_at = CURRENT_TIMESTAMP WHERE id = ?", (shot_id,))
    updated = fetch_or_404(conn, "shots", shot_id, "Shot")
    if (jq := getattr(request.app.state, "job_queue", None)) is not None:
        jq._broadcast("shot_update", {"shot_id": shot_id, "project_id": updated["project_id"], "status": "keyframe_approved", "start_frame_path": updated["start_frame_path"], "end_frame_path": updated["end_frame_path"]})
    return ShotRead(**dict(updated))


@router.post("/api/shots/{shot_id}/animate", response_model=JobRead, status_code=status.HTTP_202_ACCEPTED)
async def animate_shot(shot_id: str, request: Request, payload: AnimateShotRequest | None = Body(default=None), conn: sqlite3.Connection = Depends(get_db)) -> JobRead:
    row = fetch_or_404(conn, "shots", shot_id, "Shot")
    if (cur := row["status"]) == "animating":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Shot '{shot_id}' is already animating.")
    if cur not in _ANIMATE_ALLOWED:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Cannot animate shot '{shot_id}' in status '{cur}'; keyframe must be approved first.")
    if not (start_path := row["start_frame_path"]):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot animate shot without a generated start frame.")
    if (s := getattr(request.app.state, "settings", None)) is not None and not (s.media_dir / start_path).is_file():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Start frame file not found on disk: '{start_path}'.")
    return await _transition_and_enqueue(conn, request, shot_id, cur, "animating", row["project_id"], "stage2_animate", (payload or AnimateShotRequest()).model_dump())
