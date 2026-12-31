from __future__ import annotations

import json
import shutil
import sqlite3
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from app.db import get_db
from app.models import (
    CharacterRead,
    LocationRead,
    ProjectCreate,
    ProjectRead,
    ProjectUpdate,
    ShotRead,
    StoryboardCharacterImport,
    StoryboardImportRequest,
    StoryboardImportResponse,
    StoryboardLocationImport,
)
from app.routers._uploads import ALLOWED_IMAGE_EXTENSIONS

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


def _read_validated_local_image(raw_path: str) -> tuple[str, bytes]:
    """Validate a local image file path and return its lowercase extension and bytes."""
    source = Path(raw_path)
    if not source.is_file():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Image file not found: '{raw_path}'.",
        )

    ext = source.suffix.lower()
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Unsupported image file extension '{ext or 'none'}' for '{raw_path}'. "
                f"Allowed: {', '.join(sorted(ALLOWED_IMAGE_EXTENSIONS))}."
            ),
        )

    try:
        data = source.read_bytes()
    except OSError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Failed to read image file '{raw_path}': {exc}",
        ) from exc

    if not data:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Image file '{raw_path}' is empty.",
        )

    return ext, data


def _ensure_existing_refs(
    conn: sqlite3.Connection, payload: StoryboardImportRequest
) -> None:
    """Verify all existing character_id and location_id references exist in SQLite."""
    for shot in payload.shots:
        if shot.character_id is not None:
            row = conn.execute(
                "SELECT 1 FROM characters WHERE id = ?", (shot.character_id,)
            ).fetchone()
            if row is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Character '{shot.character_id}' not found.",
                )
        if shot.location_id is not None:
            row = conn.execute(
                "SELECT 1 FROM locations WHERE id = ?", (shot.location_id,)
            ).fetchone()
            if row is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Location '{shot.location_id}' not found.",
                )


def _prepare_inline_characters(
    characters: list[StoryboardCharacterImport],
) -> list[tuple[str, StoryboardCharacterImport, list[tuple[str, bytes]]]]:
    """Validate and read all local reference images for inline characters."""
    prepared: list[tuple[str, StoryboardCharacterImport, list[tuple[str, bytes]]]] = []
    for char in characters:
        images = [_read_validated_local_image(path) for path in char.reference_paths]
        prepared.append((str(uuid.uuid4()), char, images))
    return prepared


def _prepare_inline_locations(
    locations: list[StoryboardLocationImport],
) -> list[tuple[str, StoryboardLocationImport, tuple[str, bytes]]]:
    """Validate and read all local anchor images for inline locations."""
    prepared: list[tuple[str, StoryboardLocationImport, tuple[str, bytes]]] = []
    for loc in locations:
        image = _read_validated_local_image(loc.anchor_image_path)
        prepared.append((str(uuid.uuid4()), loc, image))
    return prepared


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


def _build_import_response(
    conn: sqlite3.Connection,
    project_id: str,
    char_ids: list[str],
    loc_ids: list[str],
) -> StoryboardImportResponse:
    """Fetch newly imported project, inline assets, and ordered shots from SQLite."""
    proj_row = _fetch_project_or_404(conn, project_id)

    created_chars: list[CharacterRead] = []
    for char_id in char_ids:
        row = conn.execute(
            "SELECT * FROM characters WHERE id = ?", (char_id,)
        ).fetchone()
        assert row is not None
        row_data = dict(row)
        ref_paths = json.loads(row_data.pop("reference_paths_json"))
        created_chars.append(CharacterRead(**row_data, reference_paths=ref_paths))

    created_locs: list[LocationRead] = []
    for loc_id in loc_ids:
        row = conn.execute(
            "SELECT * FROM locations WHERE id = ?", (loc_id,)
        ).fetchone()
        assert row is not None
        created_locs.append(LocationRead(**dict(row)))

    shot_rows = conn.execute(
        """
        SELECT * FROM shots
        WHERE project_id = ?
        ORDER BY order_index ASC, created_at ASC, rowid ASC
        """,
        (project_id,),
    ).fetchall()

    return StoryboardImportResponse(
        project=ProjectRead(**dict(proj_row)),
        characters=created_chars,
        locations=created_locs,
        shots=[ShotRead(**dict(s)) for s in shot_rows],
    )


@router.post(
    "/import-storyboard",
    response_model=StoryboardImportResponse,
    status_code=status.HTTP_201_CREATED,
)
def import_storyboard(
    payload: StoryboardImportRequest,
    request: Request,
    conn: sqlite3.Connection = Depends(get_db),
) -> StoryboardImportResponse:
    """Atomically import a project, inline characters/locations, and ordered shots."""
    _ensure_existing_refs(conn, payload)
    prepared_chars = _prepare_inline_characters(payload.characters)
    prepared_locs = _prepare_inline_locations(payload.locations)

    settings = request.app.state.settings
    project_id = str(uuid.uuid4())
    created_dirs: list[Path] = []
    char_id_by_key: dict[str, str] = {}
    loc_id_by_key: dict[str, str] = {}
    char_records: list[tuple[str, str, str, float, list[str]]] = []
    loc_records: list[tuple[str, str, str, float, str]] = []

    try:
        for char_id, char, images in prepared_chars:
            char_dir = settings.characters_dir / char_id
            created_dirs.append(char_dir)
            char_dir.mkdir(parents=True, exist_ok=True)
            rel_paths: list[str] = []
            for idx, (ext, data) in enumerate(images):
                filename = f"ref_{idx}{ext}"
                (char_dir / filename).write_bytes(data)
                rel_paths.append(f"characters/{char_id}/{filename}")
            char_id_by_key[char.lookup_key] = char_id
            char_records.append(
                (char_id, char.name, char.prompt_tokens, char.face_weight, rel_paths)
            )

        for loc_id, loc, (ext, data) in prepared_locs:
            loc_dir = settings.locations_dir / loc_id
            created_dirs.append(loc_dir)
            loc_dir.mkdir(parents=True, exist_ok=True)
            filename = f"anchor{ext}"
            (loc_dir / filename).write_bytes(data)
            rel_path = f"locations/{loc_id}/{filename}"
            loc_id_by_key[loc.lookup_key] = loc_id
            loc_records.append(
                (loc_id, loc.name, loc.prompt_tokens, loc.scene_weight, rel_path)
            )

        with conn:
            conn.execute(
                "INSERT INTO projects (id, name, description) VALUES (?, ?, ?)",
                (project_id, payload.name, payload.description),
            )
            for char_id, name, prompt_tokens, face_weight, rel_paths in char_records:
                conn.execute(
                    """
                    INSERT INTO characters (id, name, prompt_tokens, face_weight, reference_paths_json)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (char_id, name, prompt_tokens, face_weight, json.dumps(rel_paths)),
                )
            for loc_id, name, prompt_tokens, scene_weight, rel_path in loc_records:
                conn.execute(
                    """
                    INSERT INTO locations (id, name, prompt_tokens, scene_weight, anchor_image_path)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (loc_id, name, prompt_tokens, scene_weight, rel_path),
                )
            for idx, shot in enumerate(payload.shots):
                shot_id = str(uuid.uuid4())
                order_index = idx if shot.order_index is None else shot.order_index
                resolved_char_id = (
                    char_id_by_key[shot.character_key]
                    if shot.character_key is not None
                    else shot.character_id
                )
                resolved_loc_id = (
                    loc_id_by_key[shot.location_key]
                    if shot.location_key is not None
                    else shot.location_id
                )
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
                        order_index,
                        shot.prompt,
                        shot.negative_prompt,
                        resolved_char_id,
                        resolved_loc_id,
                        shot.camera_preset,
                        shot.duration_sec,
                        shot.seed,
                    ),
                )
    except Exception:
        for directory in created_dirs:
            shutil.rmtree(directory, ignore_errors=True)
        raise

    return _build_import_response(
        conn,
        project_id,
        [record[0] for record in char_records],
        [record[0] for record in loc_records],
    )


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
