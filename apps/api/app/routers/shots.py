from __future__ import annotations

import sqlite3
import uuid

from fastapi import APIRouter, Body, Depends, HTTPException, Request, Response, status

from app.db import get_db
from app.models import (
    AnimateShotRequest,
    GenerateKeyframeRequest,
    JobRead,
    ShotCreate,
    ShotRead,
    ShotUpdate,
)
from app.queue import GpuJobQueue

router = APIRouter(tags=["shots"])

_REQUIRED_SHOT_FIELDS = frozenset(
    {"order_index", "prompt", "negative_prompt", "camera_preset", "duration_sec"}
)
_OPTIONAL_SHOT_FIELDS = frozenset({"character_id", "location_id", "seed"})
_GENERATE_KEYFRAME_ALLOWED_STATUSES = frozenset(
    {"draft", "keyframe_ready", "keyframe_approved", "failed"}
)
_ANIMATE_ALLOWED_STATUSES = frozenset({"keyframe_approved", "animated"})


def _get_job_queue(request: Request) -> GpuJobQueue:
    """Retrieve the GpuJobQueue instance attached to app.state."""
    queue = getattr(request.app.state, "job_queue", None)
    if queue is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="GPU job queue is not initialized.",
        )
    return queue


def _ensure_record_exists(
    conn: sqlite3.Connection, table: str, record_id: str, label: str
) -> None:
    row = conn.execute(f"SELECT 1 FROM {table} WHERE id = ?", (record_id,)).fetchone()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"{label} '{record_id}' not found.",
        )


@router.post(
    "/api/projects/{project_id}/shots",
    response_model=ShotRead,
    status_code=status.HTTP_201_CREATED,
)
def create_shot(
    project_id: str,
    payload: ShotCreate,
    conn: sqlite3.Connection = Depends(get_db),
) -> ShotRead:
    _ensure_record_exists(conn, "projects", project_id, "Project")
    if payload.character_id is not None:
        _ensure_record_exists(conn, "characters", payload.character_id, "Character")
    if payload.location_id is not None:
        _ensure_record_exists(conn, "locations", payload.location_id, "Location")

    shot_id = str(uuid.uuid4())
    with conn:
        conn.execute(
            """
            INSERT INTO shots (
                id, project_id, order_index, prompt, negative_prompt,
                character_id, location_id, camera_preset, duration_sec, seed, status
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'draft')
            """,
            (
                shot_id,
                project_id,
                payload.order_index,
                payload.prompt,
                payload.negative_prompt,
                payload.character_id,
                payload.location_id,
                payload.camera_preset,
                payload.duration_sec,
                payload.seed,
            ),
        )

    row = conn.execute("SELECT * FROM shots WHERE id = ?", (shot_id,)).fetchone()
    assert row is not None
    return ShotRead(**dict(row))


@router.patch("/api/shots/{shot_id}", response_model=ShotRead)
def update_shot(
    shot_id: str,
    payload: ShotUpdate,
    conn: sqlite3.Connection = Depends(get_db),
) -> ShotRead:
    _ensure_record_exists(conn, "shots", shot_id, "Shot")
    updates = payload.model_dump(exclude_unset=True)

    if "character_id" in updates and updates["character_id"] is not None:
        _ensure_record_exists(
            conn, "characters", updates["character_id"], "Character"
        )
    if "location_id" in updates and updates["location_id"] is not None:
        _ensure_record_exists(conn, "locations", updates["location_id"], "Location")

    assignments: list[str] = []
    params: list[object] = []

    for field, value in updates.items():
        if field in _REQUIRED_SHOT_FIELDS:
            if value is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=f"Field '{field}' cannot be null.",
                )
            assignments.append(f"{field} = ?")
            params.append(value)
        elif field in _OPTIONAL_SHOT_FIELDS:
            assignments.append(f"{field} = ?")
            params.append(value)

    if assignments:
        assignments.append("updated_at = CURRENT_TIMESTAMP")
        params.append(shot_id)
        with conn:
            conn.execute(
                f"UPDATE shots SET {', '.join(assignments)} WHERE id = ?",
                params,
            )

    row = conn.execute("SELECT * FROM shots WHERE id = ?", (shot_id,)).fetchone()
    assert row is not None
    return ShotRead(**dict(row))


@router.delete("/api/shots/{shot_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_shot(
    shot_id: str,
    conn: sqlite3.Connection = Depends(get_db),
) -> Response:
    with conn:
        cursor = conn.execute("DELETE FROM shots WHERE id = ?", (shot_id,))
    if cursor.rowcount == 0:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Shot '{shot_id}' not found.",
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/api/shots/{shot_id}/generate-keyframe",
    response_model=JobRead,
    status_code=status.HTTP_202_ACCEPTED,
)
async def generate_keyframe(
    shot_id: str,
    request: Request,
    payload: GenerateKeyframeRequest | None = Body(default=None),
    conn: sqlite3.Connection = Depends(get_db),
) -> JobRead:
    """Transition a shot to keyframe_pending and enqueue a Stage 1 GPU job."""
    row = conn.execute("SELECT * FROM shots WHERE id = ?", (shot_id,)).fetchone()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Shot '{shot_id}' not found.",
        )

    current_status = row["status"]
    if current_status not in _GENERATE_KEYFRAME_ALLOWED_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Cannot generate keyframe while shot '{shot_id}' is in "
                f"'{current_status}' state."
            ),
        )

    job_queue = _get_job_queue(request)
    req = payload or GenerateKeyframeRequest()
    project_id = row["project_id"]

    with conn:
        conn.execute(
            """
            UPDATE shots
            SET status = 'keyframe_pending', updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (shot_id,),
        )

    try:
        job = await job_queue.enqueue(
            "stage1_keyframe",
            shot_id=shot_id,
            project_id=project_id,
            payload=req.model_dump(),
        )
    except Exception:
        with conn:
            conn.execute(
                """
                UPDATE shots
                SET status = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (current_status, shot_id),
            )
        raise

    job_queue._broadcast(
        "shot_update",
        {
            "shot_id": shot_id,
            "project_id": project_id,
            "status": "keyframe_pending",
        },
    )
    return job


@router.post(
    "/api/shots/{shot_id}/approve-keyframe",
    response_model=ShotRead,
)
def approve_keyframe(
    shot_id: str,
    request: Request,
    conn: sqlite3.Connection = Depends(get_db),
) -> ShotRead:
    """Approve a generated keyframe, unlocking Stage 2 animation."""
    row = conn.execute("SELECT * FROM shots WHERE id = ?", (shot_id,)).fetchone()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Shot '{shot_id}' not found.",
        )

    current_status = row["status"]
    if current_status == "keyframe_approved":
        return ShotRead(**dict(row))

    if current_status != "keyframe_ready":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Cannot approve keyframe when shot status is '{current_status}'; "
                "expected 'keyframe_ready'."
            ),
        )

    if not row["start_frame_path"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot approve keyframe without a generated start frame.",
        )

    with conn:
        conn.execute(
            """
            UPDATE shots
            SET status = 'keyframe_approved', updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (shot_id,),
        )

    updated = conn.execute("SELECT * FROM shots WHERE id = ?", (shot_id,)).fetchone()
    assert updated is not None

    job_queue = getattr(request.app.state, "job_queue", None)
    if job_queue is not None:
        job_queue._broadcast(
            "shot_update",
            {
                "shot_id": shot_id,
                "project_id": updated["project_id"],
                "status": "keyframe_approved",
                "start_frame_path": updated["start_frame_path"],
                "end_frame_path": updated["end_frame_path"],
            },
        )
    return ShotRead(**dict(updated))


@router.post(
    "/api/shots/{shot_id}/animate",
    response_model=JobRead,
    status_code=status.HTTP_202_ACCEPTED,
)
async def animate_shot(
    shot_id: str,
    request: Request,
    payload: AnimateShotRequest | None = Body(default=None),
    conn: sqlite3.Connection = Depends(get_db),
) -> JobRead:
    """Enforce keyframe_approved gate, transition to animating, and enqueue Stage 2 job."""
    row = conn.execute("SELECT * FROM shots WHERE id = ?", (shot_id,)).fetchone()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Shot '{shot_id}' not found.",
        )

    current_status = row["status"]
    if current_status == "animating":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Shot '{shot_id}' is already animating.",
        )
    if current_status not in _ANIMATE_ALLOWED_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Cannot animate shot '{shot_id}' in status '{current_status}'; "
                "keyframe must be approved first."
            ),
        )

    start_frame_path = row["start_frame_path"]
    if not start_frame_path:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot animate shot without a generated start frame.",
        )

    settings = getattr(request.app.state, "settings", None)
    if settings is not None and not (settings.media_dir / start_frame_path).is_file():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Start frame file not found on disk: '{start_frame_path}'.",
        )

    job_queue = _get_job_queue(request)
    req = payload or AnimateShotRequest()
    project_id = row["project_id"]

    with conn:
        conn.execute(
            """
            UPDATE shots
            SET status = 'animating', updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (shot_id,),
        )

    try:
        job = await job_queue.enqueue(
            "stage2_animate",
            shot_id=shot_id,
            project_id=project_id,
            payload=req.model_dump(),
        )
    except Exception:
        with conn:
            conn.execute(
                """
                UPDATE shots
                SET status = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (current_status, shot_id),
            )
        raise

    job_queue._broadcast(
        "shot_update",
        {
            "shot_id": shot_id,
            "project_id": project_id,
            "status": "animating",
        },
    )
    return job
