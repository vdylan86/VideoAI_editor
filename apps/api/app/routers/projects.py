from __future__ import annotations

import json
import shutil
import sqlite3
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, Request, Response, status

from app.db import get_db
from app.models import LocationRead, ProjectCreate, ProjectRead, ProjectUpdate, ShotRead, StoryboardImportRequest, StoryboardImportResponse
from app.routers._uploads import apply_patch_updates, delete_by_id, ensure_exists, fetch_or_404, read_validated_local_image, row_to_character

router = APIRouter(prefix="/api/projects", tags=["projects"])


class ProjectDetailRead(ProjectRead):
    shots: list[ShotRead] = []


def _fetch_project_shots(conn: sqlite3.Connection, project_id: str) -> list[ShotRead]:
    rows = conn.execute("SELECT * FROM shots WHERE project_id = ? ORDER BY order_index ASC, created_at ASC, rowid ASC", (project_id,)).fetchall()
    return [ShotRead(**dict(s)) for s in rows]


@router.get("", response_model=list[ProjectRead])
def list_projects(conn: sqlite3.Connection = Depends(get_db)) -> list[ProjectRead]:
    return [ProjectRead(**dict(r)) for r in conn.execute("SELECT * FROM projects ORDER BY created_at DESC, rowid DESC").fetchall()]


@router.post("", response_model=ProjectRead, status_code=status.HTTP_201_CREATED)
def create_project(payload: ProjectCreate, conn: sqlite3.Connection = Depends(get_db)) -> ProjectRead:
    pid = str(uuid.uuid4())
    with conn:
        conn.execute("INSERT INTO projects (id, name, description) VALUES (?, ?, ?)", (pid, payload.name, payload.description))
    return ProjectRead(**dict(fetch_or_404(conn, "projects", pid, "Project")))


@router.post("/import-storyboard", response_model=StoryboardImportResponse, status_code=status.HTTP_201_CREATED)
def import_storyboard(payload: StoryboardImportRequest, request: Request, conn: sqlite3.Connection = Depends(get_db)) -> StoryboardImportResponse:
    for shot in payload.shots:
        if shot.character_id is not None: ensure_exists(conn, "characters", shot.character_id, "Character")
        if shot.location_id is not None: ensure_exists(conn, "locations", shot.location_id, "Location")

    prep_chars = [(str(uuid.uuid4()), c, [read_validated_local_image(p) for p in c.reference_paths]) for c in payload.characters]
    prep_locs = [(str(uuid.uuid4()), loc, read_validated_local_image(loc.anchor_image_path)) for loc in payload.locations]

    settings, project_id = request.app.state.settings, str(uuid.uuid4())
    created_dirs: list[Path] = []
    char_by_key, loc_by_key, char_rows_in, loc_rows_in = {}, {}, [], []

    try:
        for cid, char, images in prep_chars:
            cdir = settings.characters_dir / cid; created_dirs.append(cdir); cdir.mkdir(parents=True, exist_ok=True)
            rels = [((cdir / f"ref_{i}{ext}").write_bytes(data), f"characters/{cid}/ref_{i}{ext}")[1] for i, (ext, data) in enumerate(images)]
            char_by_key[char.lookup_key] = cid
            char_rows_in.append((cid, char.name, char.prompt_tokens, char.face_weight, json.dumps(rels)))

        for lid, loc, (ext, data) in prep_locs:
            ldir = settings.locations_dir / lid; created_dirs.append(ldir); ldir.mkdir(parents=True, exist_ok=True)
            (ldir / f"anchor{ext}").write_bytes(data)
            loc_by_key[loc.lookup_key] = lid
            loc_rows_in.append((lid, loc.name, loc.prompt_tokens, loc.scene_weight, f"locations/{lid}/anchor{ext}"))

        shot_rows_in = [(
            str(uuid.uuid4()), project_id, idx if s.order_index is None else s.order_index, s.prompt, s.negative_prompt,
            char_by_key[s.character_key] if s.character_key is not None else s.character_id,
            loc_by_key[s.location_key] if s.location_key is not None else s.location_id,
            s.camera_preset, s.duration_sec, s.seed,
        ) for idx, s in enumerate(payload.shots)]

        with conn:
            conn.execute("INSERT INTO projects (id, name, description) VALUES (?, ?, ?)", (project_id, payload.name, payload.description))
            conn.executemany("INSERT INTO characters (id, name, prompt_tokens, face_weight, reference_paths_json) VALUES (?, ?, ?, ?, ?)", char_rows_in)
            conn.executemany("INSERT INTO locations (id, name, prompt_tokens, scene_weight, anchor_image_path) VALUES (?, ?, ?, ?, ?)", loc_rows_in)
            conn.executemany("INSERT INTO shots (id, project_id, order_index, prompt, negative_prompt, character_id, location_id, camera_preset, duration_sec, seed, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'draft')", shot_rows_in)
    except Exception:
        for d in created_dirs: shutil.rmtree(d, ignore_errors=True)
        raise

    return StoryboardImportResponse(
        project=ProjectRead(**dict(fetch_or_404(conn, "projects", project_id, "Project"))),
        characters=[row_to_character(fetch_or_404(conn, "characters", r[0], "Character")) for r in char_rows_in],
        locations=[LocationRead(**dict(fetch_or_404(conn, "locations", r[0], "Location"))) for r in loc_rows_in],
        shots=_fetch_project_shots(conn, project_id),
    )


@router.get("/{project_id}", response_model=ProjectDetailRead)
def get_project(project_id: str, conn: sqlite3.Connection = Depends(get_db)) -> ProjectDetailRead:
    return ProjectDetailRead(**dict(fetch_or_404(conn, "projects", project_id, "Project")), shots=_fetch_project_shots(conn, project_id))


@router.patch("/{project_id}", response_model=ProjectRead)
def update_project(project_id: str, payload: ProjectUpdate, conn: sqlite3.Connection = Depends(get_db)) -> ProjectRead:
    fetch_or_404(conn, "projects", project_id, "Project")
    apply_patch_updates(conn, "projects", project_id, payload.model_dump(exclude_unset=True), required_fields=("name", "description"))
    return ProjectRead(**dict(fetch_or_404(conn, "projects", project_id, "Project")))


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(project_id: str, conn: sqlite3.Connection = Depends(get_db)) -> Response:
    return delete_by_id(conn, "projects", project_id, "Project")
