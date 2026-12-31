from __future__ import annotations

import mimetypes
import re
from collections.abc import Iterator
from pathlib import Path

from fastapi import APIRouter, Header, HTTPException, Request, Response, status
from fastapi.responses import StreamingResponse

router = APIRouter(tags=["media"])
_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$", re.IGNORECASE)
_MIME_OVERRIDES = {".mp4": "video/mp4", ".webm": "video/webm", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}


def _resolve_safe_media_path(media_dir: Path, rel_path: str) -> Path:
    if not rel_path or "\x00" in rel_path or rel_path.startswith(("/", "\\")) or ":" in rel_path:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid media path.")
    parts = [p for p in re.split(r"[/\\]+", rel_path) if p]
    if not parts or any(p in (".", "..") for p in parts):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Path traversal rejected.")
    root = media_dir.resolve()
    target = (root / Path(*parts)).resolve()
    if not target.is_relative_to(root) or target == root:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Path traversal rejected.")
    if not target.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Media file not found.")
    return target


def _parse_byte_range(range_header: str, file_size: int) -> tuple[int, int] | None:
    if not (m := _RANGE_RE.match(range_header.strip())) or file_size <= 0:
        return None
    s_str, e_str = m.groups()
    if not s_str and not e_str: return None
    if not s_str:
        return (max(0, file_size - int(e_str)), file_size - 1) if int(e_str) > 0 else None
    if (start := int(s_str)) >= file_size: return None
    return (start, file_size - 1) if not e_str else ((start, min(int(e_str), file_size - 1)) if int(e_str) >= start else None)


def _iter_file_range(path: Path, start: int, end: int) -> Iterator[bytes]:
    rem = end - start + 1
    with path.open("rb") as fh:
        fh.seek(start)
        while rem > 0 and (chunk := fh.read(min(64 * 1024, rem))):
            rem -= len(chunk)
            yield chunk


@router.get("/media/{rel_path:path}")
def serve_media(rel_path: str, request: Request, range_header: str | None = Header(default=None, alias="Range")) -> Response:
    target = _resolve_safe_media_path(request.app.state.settings.media_dir, rel_path)
    file_size = target.stat().st_size
    media_type = _MIME_OVERRIDES.get(target.suffix.lower()) or mimetypes.guess_type(target.name)[0] or "application/octet-stream"
    if range_header is None:
        return StreamingResponse(_iter_file_range(target, 0, file_size - 1) if file_size > 0 else iter([b""]), status_code=status.HTTP_200_OK, media_type=media_type, headers={"Accept-Ranges": "bytes", "Content-Length": str(file_size)})
    if (br := _parse_byte_range(range_header, file_size)) is None:
        return Response(status_code=status.HTTP_416_RANGE_NOT_SATISFIABLE, headers={"Content-Range": f"bytes */{file_size}", "Accept-Ranges": "bytes"})
    start, end = br
    return StreamingResponse(_iter_file_range(target, start, end), status_code=status.HTTP_206_PARTIAL_CONTENT, media_type=media_type, headers={"Content-Range": f"bytes {start}-{end}/{file_size}", "Accept-Ranges": "bytes", "Content-Length": str(end - start + 1)})
