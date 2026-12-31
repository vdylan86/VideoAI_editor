from __future__ import annotations

import mimetypes
import re
from collections.abc import Iterator
from pathlib import Path

from fastapi import APIRouter, Header, HTTPException, Request, Response, status
from fastapi.responses import StreamingResponse

router = APIRouter(tags=["media"])

_CHUNK_SIZE = 64 * 1024
_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$", re.IGNORECASE)
_MIME_OVERRIDES: dict[str, str] = {
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}


def _resolve_safe_media_path(media_dir: Path, rel_path: str) -> Path:
    """Resolve rel_path strictly within media_dir, rejecting any traversal attempt."""
    if not rel_path or "\x00" in rel_path:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Invalid media path."
        )
    if rel_path.startswith(("/", "\\")) or ":" in rel_path:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Invalid media path."
        )

    parts = [part for part in re.split(r"[/\\]+", rel_path) if part]
    if not parts or any(part in (".", "..") for part in parts):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Path traversal rejected."
        )

    media_root = media_dir.resolve()
    target = (media_root / Path(*parts)).resolve()
    if not target.is_relative_to(media_root) or target == media_root:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Path traversal rejected."
        )
    if not target.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Media file not found."
        )
    return target


def _guess_media_type(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in _MIME_OVERRIDES:
        return _MIME_OVERRIDES[ext]
    guessed, _ = mimetypes.guess_type(path.name)
    return guessed or "application/octet-stream"


def _parse_byte_range(range_header: str, file_size: int) -> tuple[int, int] | None:
    """Parse an HTTP Range header into an inclusive (start, end) pair, or None if invalid."""
    match = _RANGE_RE.match(range_header.strip())
    if not match or file_size <= 0:
        return None

    start_str, end_str = match.groups()
    if not start_str and not end_str:
        return None

    if not start_str:
        suffix_len = int(end_str)
        if suffix_len <= 0:
            return None
        start = max(0, file_size - suffix_len)
        end = file_size - 1
        return start, end

    start = int(start_str)
    if start >= file_size:
        return None

    if not end_str:
        return start, file_size - 1

    raw_end = int(end_str)
    if raw_end < start:
        return None
    return start, min(raw_end, file_size - 1)


def _iter_file_range(path: Path, start: int, end: int) -> Iterator[bytes]:
    """Yield chunks from path covering inclusive byte range [start, end]."""
    remaining = end - start + 1
    with path.open("rb") as fh:
        fh.seek(start)
        while remaining > 0:
            chunk = fh.read(min(_CHUNK_SIZE, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk


@router.get("/media/{rel_path:path}")
def serve_media(
    rel_path: str,
    request: Request,
    range_header: str | None = Header(default=None, alias="Range"),
) -> Response:
    settings = request.app.state.settings
    target = _resolve_safe_media_path(settings.media_dir, rel_path)
    file_size = target.stat().st_size
    media_type = _guess_media_type(target)

    if range_header is None:
        headers = {
            "Accept-Ranges": "bytes",
            "Content-Length": str(file_size),
        }
        body = (
            _iter_file_range(target, 0, file_size - 1)
            if file_size > 0
            else iter([b""])
        )
        return StreamingResponse(
            body,
            status_code=status.HTTP_200_OK,
            media_type=media_type,
            headers=headers,
        )

    byte_range = _parse_byte_range(range_header, file_size)
    if byte_range is None:
        return Response(
            status_code=status.HTTP_416_RANGE_NOT_SATISFIABLE,
            headers={
                "Content-Range": f"bytes */{file_size}",
                "Accept-Ranges": "bytes",
            },
        )

    start, end = byte_range
    content_length = end - start + 1
    headers = {
        "Content-Range": f"bytes {start}-{end}/{file_size}",
        "Accept-Ranges": "bytes",
        "Content-Length": str(content_length),
    }
    return StreamingResponse(
        _iter_file_range(target, start, end),
        status_code=status.HTTP_206_PARTIAL_CONTENT,
        media_type=media_type,
        headers=headers,
    )
