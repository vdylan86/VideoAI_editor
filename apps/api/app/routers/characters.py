from __future__ import annotations

import json
import shutil
import sqlite3
import uuid

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Request,
    Response,
    UploadFile,
    status,
)

from app.db import get_db
from app.models import CharacterRead
from app.routers._uploads import cleanup_entity_media, read_validated_image

router = APIRouter(prefix="/api/characters", tags=["characters"])


def _row_to_character(row: sqlite3.Row) -> CharacterRead:
    data = dict(row)
    reference_paths = json.loads(data.pop("reference_paths_json"))
    return CharacterRead(**data, reference_paths=reference_paths)


@router.get("", response_model=list[CharacterRead])
def list_characters(conn: sqlite3.Connection = Depends(get_db)) -> list[CharacterRead]:
    rows = conn.execute(
        "SELECT * FROM characters ORDER BY created_at DESC, rowid DESC"
    ).fetchall()
    return [_row_to_character(row) for row in rows]


@router.post("", response_model=CharacterRead, status_code=status.HTTP_201_CREATED)
async def create_character(
    request: Request,
    name: str = Form(..., min_length=1, max_length=200),
    prompt_tokens: str = Form(..., min_length=1),
    face_weight: float = Form(0.85, ge=0.0, le=2.0),
    files: list[UploadFile] = File(...),
    conn: sqlite3.Connection = Depends(get_db),
) -> CharacterRead:
    if not (1 <= len(files) <= 5):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Characters require between 1 and 5 reference images.",
        )

    validated_images = [await read_validated_image(upload) for upload in files]

    settings = request.app.state.settings
    char_id = str(uuid.uuid4())
    char_dir = settings.characters_dir / char_id
    rel_paths: list[str] = []

    try:
        char_dir.mkdir(parents=True, exist_ok=True)
        for idx, (ext, data) in enumerate(validated_images):
            filename = f"ref_{idx}{ext}"
            (char_dir / filename).write_bytes(data)
            rel_paths.append(f"characters/{char_id}/{filename}")

        with conn:
            conn.execute(
                """
                INSERT INTO characters (id, name, prompt_tokens, face_weight, reference_paths_json)
                VALUES (?, ?, ?, ?, ?)
                """,
                (char_id, name, prompt_tokens, face_weight, json.dumps(rel_paths)),
            )
    except Exception:
        shutil.rmtree(char_dir, ignore_errors=True)
        raise

    row = conn.execute(
        "SELECT * FROM characters WHERE id = ?", (char_id,)
    ).fetchone()
    assert row is not None
    return _row_to_character(row)


@router.delete("/{character_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_character(
    character_id: str,
    request: Request,
    conn: sqlite3.Connection = Depends(get_db),
) -> Response:
    row = conn.execute(
        "SELECT reference_paths_json FROM characters WHERE id = ?",
        (character_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Character '{character_id}' not found.",
        )

    rel_paths = json.loads(row["reference_paths_json"])
    with conn:
        conn.execute("DELETE FROM characters WHERE id = ?", (character_id,))

    settings = request.app.state.settings
    cleanup_entity_media(
        settings.characters_dir / character_id, settings.media_dir, rel_paths
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
