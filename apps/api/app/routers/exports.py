from __future__ import annotations

import json
import sqlite3

from fastapi import APIRouter, Body, Depends, HTTPException, Request, status

from app.db import get_db
from app.models import ExportCreate, ExportRead, JobRead
from app.postprocess import parse_resolution
from app.routers._uploads import ensure_exists, get_job_queue

router = APIRouter(tags=["exports"])


@router.post("/api/projects/{project_id}/export", response_model=JobRead, status_code=status.HTTP_202_ACCEPTED)
async def export_project(project_id: str, request: Request, payload: ExportCreate | None = Body(default=None), conn: sqlite3.Connection = Depends(get_db)) -> JobRead:
    ensure_exists(conn, "projects", project_id, "Project")
    req = payload or ExportCreate()
    try: parse_resolution(req.resolution)
    except RuntimeError as exc: raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    shot_rows = conn.execute("SELECT * FROM shots WHERE project_id = ? ORDER BY order_index ASC, created_at ASC, rowid ASC", (project_id,)).fetchall()
    by_id = {row["id"]: row for row in shot_rows}
    if req.shot_ids is not None:
        if not req.shot_ids: raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="shot_ids cannot be empty when provided.")
        selected = []
        for sid in req.shot_ids:
            if (sr := by_id.get(sid)) is None: raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Shot '{sid}' does not belong to project '{project_id}'.")
            if sr["status"] != "animated" or not sr["base_clip_path"]: raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Shot '{sid}' must be 'animated' with a generated base_clip_path (current status: '{sr['status']}').")
            selected.append(sid)
    else:
        selected = [r["id"] for r in shot_rows if r["status"] == "animated" and r["base_clip_path"]]
    if not selected: raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No animated shots available for export.")

    return await get_job_queue(request).enqueue("stage3_export", project_id=project_id, payload={"shot_ids": selected, "resolution": req.resolution, "fps": req.fps})


@router.get("/api/projects/{project_id}/exports", response_model=list[ExportRead])
def list_project_exports(project_id: str, conn: sqlite3.Connection = Depends(get_db)) -> list[ExportRead]:
    ensure_exists(conn, "projects", project_id, "Project")
    rows = conn.execute("SELECT * FROM exports WHERE project_id = ? ORDER BY created_at DESC, rowid DESC", (project_id,)).fetchall()
    return [ExportRead(id=r["id"], project_id=r["project_id"], output_path=r["output_path"], shot_ids=json.loads(r["shot_ids_json"]), resolution=r["resolution"], fps=int(r["fps"]), created_at=r["created_at"]) for r in rows]
