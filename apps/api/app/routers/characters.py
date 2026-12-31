from __future__ import annotations

import json
import shutil
import sqlite3
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile, status

from app.db import get_db
from app.models import CharacterRead
from app.routers._uploads import delete_asset_record, fetch_or_404, read_validated_image, row_to_character

router = APIRouter(prefix="/api/characters", tags=["characters"])


@router.get("", response_model=list[CharacterRead])
def list_characters(conn: sqlite3.Connection = Depends(get_db)) -> list[CharacterRead]:
    return [row_to_character(r) for r in conn.execute("SELECT * FROM characters ORDER BY created_at DESC, rowid DESC").fetchall()]


@router.post("", response_model=CharacterRead, status_code=status.HTTP_201_CREATED)
async def create_character(
    request: Request, name: str = Form(..., min_length=1, max_length=200),
    prompt_tokens: str = Form(..., min_length=1), face_weight: float = Form(0.85, ge=0.0, le=2.0),
    files: list[UploadFile] = File(...), conn: sqlite3.Connection = Depends(get_db),
) -> CharacterRead:
    if not (1 <= len(files) <= 5):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Characters require between 1 and 5 reference images.")
    images = [await read_validated_image(u) for u in files]
    cid = str(uuid.uuid4())
    cdir = request.app.state.settings.characters_dir / cid
    rels = []
    try:
        cdir.mkdir(parents=True, exist_ok=True)
        for idx, (ext, data) in enumerate(images):
            (cdir / f"ref_{idx}{ext}").write_bytes(data)
            rels.append(f"characters/{cid}/ref_{idx}{ext}")
        with conn:
            conn.execute("INSERT INTO characters (id, name, prompt_tokens, face_weight, reference_paths_json) VALUES (?, ?, ?, ?, ?)", (cid, name, prompt_tokens, face_weight, json.dumps(rels)))
    except Exception:
        shutil.rmtree(cdir, ignore_errors=True)
        raise
    return row_to_character(fetch_or_404(conn, "characters", cid, "Character"))


@router.delete("/{character_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_character(character_id: str, request: Request, conn: sqlite3.Connection = Depends(get_db)) -> Response:
    s = request.app.state.settings
    return delete_asset_record(conn, "characters", character_id, "Character", "reference_paths_json", s.characters_dir / character_id, s.media_dir, is_json_list=True)
