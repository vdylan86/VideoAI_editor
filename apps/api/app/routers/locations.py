from __future__ import annotations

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
from app.models import LocationRead
from app.routers._uploads import cleanup_entity_media, read_validated_image

router = APIRouter(prefix="/api/locations", tags=["locations"])


@router.get("", response_model=list[LocationRead])
def list_locations(conn: sqlite3.Connection = Depends(get_db)) -> list[LocationRead]:
    rows = conn.execute(
        "SELECT * FROM locations ORDER BY created_at DESC, rowid DESC"
    ).fetchall()
    return [LocationRead(**dict(row)) for row in rows]


@router.post("", response_model=LocationRead, status_code=status.HTTP_201_CREATED)
async def create_location(
    request: Request,
    name: str = Form(..., min_length=1, max_length=200),
    prompt_tokens: str = Form(..., min_length=1),
    scene_weight: float = Form(0.65, ge=0.0, le=2.0),
    file: UploadFile = File(...),
    conn: sqlite3.Connection = Depends(get_db),
) -> LocationRead:
    ext, data = await read_validated_image(file)

    settings = request.app.state.settings
    loc_id = str(uuid.uuid4())
    loc_dir = settings.locations_dir / loc_id
    filename = f"anchor{ext}"
    rel_path = f"locations/{loc_id}/{filename}"

    try:
        loc_dir.mkdir(parents=True, exist_ok=True)
        (loc_dir / filename).write_bytes(data)

        with conn:
            conn.execute(
                """
                INSERT INTO locations (id, name, prompt_tokens, scene_weight, anchor_image_path)
                VALUES (?, ?, ?, ?, ?)
                """,
                (loc_id, name, prompt_tokens, scene_weight, rel_path),
            )
    except Exception:
        shutil.rmtree(loc_dir, ignore_errors=True)
        raise

    row = conn.execute("SELECT * FROM locations WHERE id = ?", (loc_id,)).fetchone()
    assert row is not None
    return LocationRead(**dict(row))


@router.delete("/{location_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_location(
    location_id: str,
    request: Request,
    conn: sqlite3.Connection = Depends(get_db),
) -> Response:
    row = conn.execute(
        "SELECT anchor_image_path FROM locations WHERE id = ?",
        (location_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Location '{location_id}' not found.",
        )

    anchor_path = row["anchor_image_path"]
    with conn:
        conn.execute("DELETE FROM locations WHERE id = ?", (location_id,))

    settings = request.app.state.settings
    cleanup_entity_media(
        settings.locations_dir / location_id,
        settings.media_dir,
        [anchor_path] if anchor_path else [],
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
