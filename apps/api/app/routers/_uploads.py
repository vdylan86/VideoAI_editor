from __future__ import annotations

import json
import shutil
import sqlite3
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from fastapi import HTTPException, Request, Response, UploadFile, status

from app.models import CharacterRead
from app.queue import GpuJobQueue

ALLOWED_IMAGE_EXTENSIONS: frozenset[str] = frozenset({".png", ".jpg", ".jpeg", ".webp"})


def _validate_ext(ext: str, context: str = "") -> None:
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        suffix = f" for '{context}'" if context else ""
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Unsupported image file extension '{ext or 'none'}'{suffix}. Allowed: {', '.join(sorted(ALLOWED_IMAGE_EXTENSIONS))}.")


async def read_validated_image(upload: UploadFile) -> tuple[str, bytes]:
    _validate_ext(ext := Path(upload.filename or "").suffix.lower())
    ctype = (upload.content_type or "").lower()
    if ctype and not (ctype.startswith("image/") or ctype == "application/octet-stream"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Unsupported content type '{upload.content_type}' for image upload.")
    if not (data := await upload.read()):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Uploaded image '{upload.filename or 'file'}' is empty.")
    return ext, data


def read_validated_local_image(raw_path: str) -> tuple[str, bytes]:
    if not (source := Path(raw_path)).is_file():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Image file not found: '{raw_path}'.")
    _validate_ext(ext := source.suffix.lower(), raw_path)
    try:
        data = source.read_bytes()
    except OSError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Failed to read image file '{raw_path}': {exc}") from exc
    if not data:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Image file '{raw_path}' is empty.")
    return ext, data


def cleanup_entity_media(entity_dir: Path, media_root: Path, rel_paths: list[str]) -> None:
    shutil.rmtree(entity_dir, ignore_errors=True)
    root = media_root.resolve()
    for rel in rel_paths:
        if (cand := (root / rel).resolve()).is_relative_to(root) and cand.is_file():
            cand.unlink(missing_ok=True)


def fetch_or_404(conn: sqlite3.Connection, table: str, record_id: str, label: str) -> sqlite3.Row:
    if (row := conn.execute(f"SELECT * FROM {table} WHERE id = ?", (record_id,)).fetchone()) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"{label} '{record_id}' not found.")
    return row


def ensure_exists(conn: sqlite3.Connection, table: str, record_id: str, label: str) -> None:
    if conn.execute(f"SELECT 1 FROM {table} WHERE id = ?", (record_id,)).fetchone() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"{label} '{record_id}' not found.")


def get_job_queue(request: Request) -> GpuJobQueue:
    if (queue := getattr(request.app.state, "job_queue", None)) is None:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="GPU job queue is not initialized.")
    return queue


def apply_patch_updates(
    conn: sqlite3.Connection, table: str, record_id: str, updates: Mapping[str, Any],
    *, required_fields: Iterable[str] = (), optional_fields: Iterable[str] = (),
) -> None:
    req, opt, sets, params = set(required_fields), set(optional_fields), [], []
    for field, value in updates.items():
        if field in req:
            if value is None:
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=f"Field '{field}' cannot be null.")
            sets.append(f"{field} = ?"); params.append(value)
        elif field in opt:
            sets.append(f"{field} = ?"); params.append(value)
    if sets:
        sets.append("updated_at = CURRENT_TIMESTAMP"); params.append(record_id)
        with conn:
            conn.execute(f"UPDATE {table} SET {', '.join(sets)} WHERE id = ?", params)


def row_to_character(row: sqlite3.Row) -> CharacterRead:
    data = dict(row)
    return CharacterRead(**data, reference_paths=json.loads(data.pop("reference_paths_json")))


def delete_by_id(conn: sqlite3.Connection, table: str, record_id: str, label: str) -> Response:
    with conn:
        cursor = conn.execute(f"DELETE FROM {table} WHERE id = ?", (record_id,))
    if cursor.rowcount == 0:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"{label} '{record_id}' not found.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def delete_asset_record(
    conn: sqlite3.Connection, table: str, record_id: str, label: str, col: str,
    entity_dir: Path, media_dir: Path, *, is_json_list: bool = False,
) -> Response:
    if (row := conn.execute(f"SELECT {col} FROM {table} WHERE id = ?", (record_id,)).fetchone()) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"{label} '{record_id}' not found.")
    rel_paths = json.loads(row[col]) if is_json_list else ([row[col]] if row[col] else [])
    with conn:
        conn.execute(f"DELETE FROM {table} WHERE id = ?", (record_id,))
    cleanup_entity_media(entity_dir, media_dir, rel_paths)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
