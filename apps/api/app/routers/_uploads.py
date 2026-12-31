from __future__ import annotations

import shutil
from pathlib import Path

from fastapi import HTTPException, UploadFile, status

ALLOWED_IMAGE_EXTENSIONS: frozenset[str] = frozenset(
    {".png", ".jpg", ".jpeg", ".webp"}
)


async def read_validated_image(upload: UploadFile) -> tuple[str, bytes]:
    """Validate an uploaded image file and return its lowercase extension and bytes."""
    ext = Path(upload.filename or "").suffix.lower()
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Unsupported image file extension '{ext or 'none'}'. "
                f"Allowed: {', '.join(sorted(ALLOWED_IMAGE_EXTENSIONS))}."
            ),
        )

    content_type = (upload.content_type or "").lower()
    if content_type and not (
        content_type.startswith("image/")
        or content_type == "application/octet-stream"
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported content type '{upload.content_type}' for image upload.",
        )

    data = await upload.read()
    if not data:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Uploaded image '{upload.filename or 'file'}' is empty.",
        )

    return ext, data


def cleanup_entity_media(
    entity_dir: Path, media_root: Path, rel_paths: list[str]
) -> None:
    """Remove an entity's media subdirectory and any referenced files inside media_root."""
    shutil.rmtree(entity_dir, ignore_errors=True)
    resolved_root = media_root.resolve()
    for rel_path in rel_paths:
        candidate = (resolved_root / rel_path).resolve()
        if candidate.is_relative_to(resolved_root) and candidate.is_file():
            candidate.unlink(missing_ok=True)
