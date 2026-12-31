from __future__ import annotations

import sqlite3
import uuid

from fastapi import APIRouter, Depends, HTTPException, Response, status

from app.db import get_db
from app.models import ProjectCreate, ProjectRead, ProjectUpdate, ShotRead

router = APIRouter(prefix="/api/projects", tags=["projects"])


class ProjectDetailRead(ProjectRead):
    """Project detail response including ordered shots."""

    shots: list[ShotRead] = []


def _fetch_project_or_404(conn: sqlite3.Connection, project_id: str) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM projects WHERE id = ?", (project_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project '{project_id}' not found.",
        )
    return row


@router.get("", response_model=list[ProjectRead])
def list_projects(conn: sqlite3.Connection = Depends(get_db)) -> list[ProjectRead]:
    rows = conn.execute(
        "SELECT * FROM projects ORDER BY created_at DESC, rowid DESC"
    ).fetchall()
    return [ProjectRead(**dict(row)) for row in rows]


@router.post("", response_model=ProjectRead, status_code=status.HTTP_201_CREATED)
def create_project(
    payload: ProjectCreate,
    conn: sqlite3.Connection = Depends(get_db),
) -> ProjectRead:
    project_id = str(uuid.uuid4())
    with conn:
        conn.execute(
            "INSERT INTO projects (id, name, description) VALUES (?, ?, ?)",
            (project_id, payload.name, payload.description),
        )
    row = _fetch_project_or_404(conn, project_id)
    return ProjectRead(**dict(row))


@router.get("/{project_id}", response_model=ProjectDetailRead)
def get_project(
    project_id: str,
    conn: sqlite3.Connection = Depends(get_db),
) -> ProjectDetailRead:
    proj_row = _fetch_project_or_404(conn, project_id)
    shot_rows = conn.execute(
        """
        SELECT * FROM shots
        WHERE project_id = ?
        ORDER BY order_index ASC, created_at ASC, rowid ASC
        """,
        (project_id,),
    ).fetchall()
    shots = [ShotRead(**dict(s)) for s in shot_rows]
    return ProjectDetailRead(**dict(proj_row), shots=shots)


@router.patch("/{project_id}", response_model=ProjectRead)
def update_project(
    project_id: str,
    payload: ProjectUpdate,
    conn: sqlite3.Connection = Depends(get_db),
) -> ProjectRead:
    _fetch_project_or_404(conn, project_id)
    updates = payload.model_dump(exclude_unset=True)

    assignments: list[str] = []
    params: list[object] = []
    for field in ("name", "description"):
        if field in updates:
            value = updates[field]
            if value is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=f"Field '{field}' cannot be null.",
                )
            assignments.append(f"{field} = ?")
            params.append(value)

    if assignments:
        assignments.append("updated_at = CURRENT_TIMESTAMP")
        params.append(project_id)
        with conn:
            conn.execute(
                f"UPDATE projects SET {', '.join(assignments)} WHERE id = ?",
                params,
            )

    row = _fetch_project_or_404(conn, project_id)
    return ProjectRead(**dict(row))


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(
    project_id: str,
    conn: sqlite3.Connection = Depends(get_db),
) -> Response:
    with conn:
        cursor = conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))
    if cursor.rowcount == 0:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project '{project_id}' not found.",
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
