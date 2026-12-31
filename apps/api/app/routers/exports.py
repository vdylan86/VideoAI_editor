from __future__ import annotations

import json
import sqlite3

from fastapi import APIRouter, Body, Depends, HTTPException, Request, status

from app.db import get_db
from app.models import ExportCreate, ExportRead, JobRead
from app.postprocess import parse_resolution
from app.queue import GpuJobQueue

router = APIRouter(tags=["exports"])


def _get_job_queue(request: Request) -> GpuJobQueue:
    """Retrieve the GpuJobQueue instance attached to app.state."""
    queue = getattr(request.app.state, "job_queue", None)
    if queue is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="GPU job queue is not initialized.",
        )
    return queue


def _ensure_project_exists(conn: sqlite3.Connection, project_id: str) -> None:
    row = conn.execute(
        "SELECT 1 FROM projects WHERE id = ?", (project_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project '{project_id}' not found.",
        )


def _row_to_export(row: sqlite3.Row) -> ExportRead:
    return ExportRead(
        id=row["id"],
        project_id=row["project_id"],
        output_path=row["output_path"],
        shot_ids=json.loads(row["shot_ids_json"]),
        resolution=row["resolution"],
        fps=int(row["fps"]),
        created_at=row["created_at"],
    )


@router.post(
    "/api/projects/{project_id}/export",
    response_model=JobRead,
    status_code=status.HTTP_202_ACCEPTED,
)
async def export_project(
    project_id: str,
    request: Request,
    payload: ExportCreate | None = Body(default=None),
    conn: sqlite3.Connection = Depends(get_db),
) -> JobRead:
    """Validate animated shots and enqueue a Stage 3 post-processing export job."""
    _ensure_project_exists(conn, project_id)
    req = payload or ExportCreate()

    try:
        parse_resolution(req.resolution)
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    shot_rows = conn.execute(
        """
        SELECT * FROM shots
        WHERE project_id = ?
        ORDER BY order_index ASC, created_at ASC, rowid ASC
        """,
        (project_id,),
    ).fetchall()

    shots_by_id = {row["id"]: row for row in shot_rows}

    if req.shot_ids is not None:
        if len(req.shot_ids) == 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="shot_ids cannot be empty when provided.",
            )
        selected_shot_ids: list[str] = []
        for sid in req.shot_ids:
            shot_row = shots_by_id.get(sid)
            if shot_row is None:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Shot '{sid}' does not belong to project '{project_id}'.",
                )
            if shot_row["status"] != "animated" or not shot_row["base_clip_path"]:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"Shot '{sid}' must be 'animated' with a generated base_clip_path "
                        f"(current status: '{shot_row['status']}')."
                    ),
                )
            selected_shot_ids.append(sid)
    else:
        selected_shot_ids = [
            row["id"]
            for row in shot_rows
            if row["status"] == "animated" and row["base_clip_path"]
        ]

    if not selected_shot_ids:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No animated shots available for export.",
        )

    job_queue = _get_job_queue(request)
    return await job_queue.enqueue(
        "stage3_export",
        project_id=project_id,
        payload={
            "shot_ids": selected_shot_ids,
            "resolution": req.resolution,
            "fps": req.fps,
        },
    )


@router.get("/api/projects/{project_id}/exports", response_model=list[ExportRead])
def list_project_exports(
    project_id: str,
    conn: sqlite3.Connection = Depends(get_db),
) -> list[ExportRead]:
    """List completed exports for a project ordered newest first."""
    _ensure_project_exists(conn, project_id)
    rows = conn.execute(
        """
        SELECT * FROM exports
        WHERE project_id = ?
        ORDER BY created_at DESC, rowid DESC
        """,
        (project_id,),
    ).fetchall()
    return [_row_to_export(row) for row in rows]
