from __future__ import annotations

import shutil
import sqlite3
import uuid

from fastapi import APIRouter, Depends, File, Form, Request, Response, UploadFile, status

from app.db import get_db
from app.models import LocationRead
from app.routers._uploads import delete_asset_record, fetch_or_404, read_validated_image

router = APIRouter(prefix="/api/locations", tags=["locations"])


@router.get("", response_model=list[LocationRead])
def list_locations(conn: sqlite3.Connection = Depends(get_db)) -> list[LocationRead]:
    return [LocationRead(**dict(r)) for r in conn.execute("SELECT * FROM locations ORDER BY created_at DESC, rowid DESC").fetchall()]


@router.post("", response_model=LocationRead, status_code=status.HTTP_201_CREATED)
async def create_location(
    request: Request, name: str = Form(..., min_length=1, max_length=200),
    prompt_tokens: str = Form(..., min_length=1), scene_weight: float = Form(0.65, ge=0.0, le=2.0),
    file: UploadFile = File(...), conn: sqlite3.Connection = Depends(get_db),
) -> LocationRead:
    ext, data = await read_validated_image(file)
    lid = str(uuid.uuid4())
    ldir = request.app.state.settings.locations_dir / lid
    rel = f"locations/{lid}/anchor{ext}"
    try:
        ldir.mkdir(parents=True, exist_ok=True)
        (ldir / f"anchor{ext}").write_bytes(data)
        with conn:
            conn.execute("INSERT INTO locations (id, name, prompt_tokens, scene_weight, anchor_image_path) VALUES (?, ?, ?, ?, ?)", (lid, name, prompt_tokens, scene_weight, rel))
    except Exception:
        shutil.rmtree(ldir, ignore_errors=True)
        raise
    return LocationRead(**dict(fetch_or_404(conn, "locations", lid, "Location")))


@router.delete("/{location_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_location(location_id: str, request: Request, conn: sqlite3.Connection = Depends(get_db)) -> Response:
    s = request.app.state.settings
    return delete_asset_record(conn, "locations", location_id, "Location", "anchor_image_path", s.locations_dir / location_id, s.media_dir, is_json_list=False)
