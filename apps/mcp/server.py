from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Literal

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

CameraPreset = Literal[
    "static",
    "pan_left",
    "pan_right",
    "tilt_up",
    "tilt_down",
    "dolly_in",
    "dolly_out",
    "orbit_subtle",
]

JobStatus = Literal["queued", "running", "completed", "failed", "cancelled"]

ALLOWED_IMAGE_EXTENSIONS: dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}

_RESOLUTION_RE = re.compile(r"^(\d+)x(\d+)$")

mcp = MCPServer(
    "higgs_clone",
    version="0.1.0",
    instructions=(
        "Local Higgs_clone AI video studio orchestrator. "
        "Use these tools to create projects, characters, locations, storyboards, "
        "generate and approve Stage 1 keyframes, animate Stage 2 shots, poll GPU jobs, "
        "and export final 1080p Stage 3 films."
    ),
)


def get_api_base_url() -> str:
    """Return configured FastAPI base URL from HIGGS_API_URL (default http://127.0.0.1:8000)."""
    raw = os.environ.get("HIGGS_API_URL") or "http://127.0.0.1:8000"
    return raw.strip().rstrip("/")


def create_http_client() -> httpx.AsyncClient:
    """Create an AsyncClient targeting the local Higgs_clone FastAPI server."""
    return httpx.AsyncClient(base_url=get_api_base_url(), timeout=120.0)


def _require_non_blank(value: str, field_name: str, *, max_length: int | None = None) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ToolError(f"'{field_name}' must be a non-empty string.")
    if max_length is not None and len(value) > max_length:
        raise ToolError(f"'{field_name}' must be at most {max_length} characters.")
    return value


def _validate_model(model_cls: type[BaseModel], **kwargs: Any) -> BaseModel:
    try:
        return model_cls(**kwargs)
    except ValidationError as exc:
        raise ToolError(f"Invalid arguments for {model_cls.__name__}: {exc}") from exc


def _load_image_upload(path_str: str) -> tuple[str, bytes, str]:
    """Validate and read a local image file for multipart upload."""
    if not isinstance(path_str, str) or not path_str.strip():
        raise ToolError("Image path must be a non-empty string.")
    path = Path(path_str)
    if not path.is_file():
        raise ToolError(f"Image file not found: '{path_str}'.")
    ext = path.suffix.lower()
    mime_type = ALLOWED_IMAGE_EXTENSIONS.get(ext)
    if mime_type is None:
        allowed = ", ".join(sorted(ALLOWED_IMAGE_EXTENSIONS))
        raise ToolError(f"Unsupported image extension '{ext or 'none'}' for '{path_str}'. Allowed: {allowed}.")
    data = path.read_bytes()
    if not data:
        raise ToolError(f"Image file is empty: '{path_str}'.")
    return path.name, data, mime_type


def _extract_error_detail(response: httpx.Response) -> str:
    try:
        payload = response.json()
        if isinstance(payload, dict) and "detail" in payload:
            return str(payload["detail"])
    except Exception:
        pass
    text = response.text.strip()
    return text or response.reason_phrase or "HTTP error"


async def _request_json(method: str, path: str, **kwargs: Any) -> Any:
    """Execute an HTTP request against FastAPI and propagate errors as ToolError."""
    base_url = get_api_base_url()
    try:
        async with create_http_client() as client:
            response = await client.request(method, path, **kwargs)
    except httpx.RequestError as exc:
        raise ToolError(
            f"Failed to reach Higgs_clone API at {base_url} ({method} {path}): {exc}"
        ) from exc

    if response.is_error:
        detail = _extract_error_detail(response)
        raise ToolError(f"FastAPI error {response.status_code} on {method} {path}: {detail}")

    if response.status_code == 204 or not response.content:
        return {}
    return response.json()


class _ProjectCreateInput(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = ""

    @field_validator("name")
    @classmethod
    def _name_non_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("name must not be blank")
        return value


class _CharacterCreateInput(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    prompt_tokens: str = Field(min_length=1)
    face_weight: float = Field(default=0.85, ge=0.0, le=2.0)

    @field_validator("name", "prompt_tokens")
    @classmethod
    def _non_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("value must not be blank")
        return value


class _LocationCreateInput(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    prompt_tokens: str = Field(min_length=1)
    scene_weight: float = Field(default=0.65, ge=0.0, le=2.0)

    @field_validator("name", "prompt_tokens")
    @classmethod
    def _non_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("value must not be blank")
        return value


class _ShotCreateInput(BaseModel):
    order_index: int = Field(ge=0)
    prompt: str = Field(min_length=1)
    negative_prompt: str = ""
    character_id: str | None = None
    location_id: str | None = None
    camera_preset: CameraPreset = "static"
    duration_sec: Literal[3, 5] = 3
    seed: int | None = None

    @field_validator("prompt")
    @classmethod
    def _prompt_non_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("prompt must not be blank")
        return value


class StoryboardCharacterInput(BaseModel):
    """Inline character definition for import_storyboard."""

    key: str | None = Field(default=None, min_length=1, max_length=200)
    name: str = Field(min_length=1, max_length=200)
    prompt_tokens: str = Field(min_length=1)
    face_weight: float = Field(default=0.85, ge=0.0, le=2.0)
    reference_paths: list[str] = Field(min_length=1, max_length=5)

    @field_validator("name", "prompt_tokens")
    @classmethod
    def _non_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("value must not be blank")
        return value

    @field_validator("key")
    @classmethod
    def _key_non_blank(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("key must not be blank")
        return value

    @field_validator("reference_paths")
    @classmethod
    def _paths_non_blank(cls, paths: list[str]) -> list[str]:
        for path in paths:
            if not path.strip():
                raise ValueError("reference_paths entries must not be blank")
        return paths


class StoryboardLocationInput(BaseModel):
    """Inline location definition for import_storyboard."""

    key: str | None = Field(default=None, min_length=1, max_length=200)
    name: str = Field(min_length=1, max_length=200)
    prompt_tokens: str = Field(min_length=1)
    scene_weight: float = Field(default=0.65, ge=0.0, le=2.0)
    anchor_image_path: str = Field(min_length=1)

    @field_validator("name", "prompt_tokens", "anchor_image_path")
    @classmethod
    def _non_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("value must not be blank")
        return value

    @field_validator("key")
    @classmethod
    def _key_non_blank(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("key must not be blank")
        return value


class StoryboardShotInput(BaseModel):
    """Shot definition for import_storyboard."""

    order_index: int | None = Field(default=None, ge=0)
    prompt: str = Field(min_length=1)
    negative_prompt: str = ""
    character_id: str | None = None
    character_key: str | None = None
    location_id: str | None = None
    location_key: str | None = None
    camera_preset: CameraPreset = "static"
    duration_sec: Literal[3, 5] = 3
    seed: int | None = None

    @field_validator("prompt")
    @classmethod
    def _prompt_non_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("prompt must not be blank")
        return value

    @model_validator(mode="after")
    def _check_exclusive_refs(self) -> StoryboardShotInput:
        if self.character_id is not None and self.character_key is not None:
            raise ValueError("character_id and character_key are mutually exclusive")
        if self.location_id is not None and self.location_key is not None:
            raise ValueError("location_id and location_key are mutually exclusive")
        return self


class _StoryboardImportInput(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = ""
    characters: list[StoryboardCharacterInput] = Field(default_factory=list)
    locations: list[StoryboardLocationInput] = Field(default_factory=list)
    shots: list[StoryboardShotInput] = Field(min_length=1)

    @field_validator("name")
    @classmethod
    def _name_non_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("name must not be blank")
        return value

    @model_validator(mode="after")
    def _validate_inline_keys(self) -> _StoryboardImportInput:
        char_keys: set[str] = set()
        for char in self.characters:
            resolved_key = char.key if char.key is not None else char.name
            if resolved_key in char_keys:
                raise ValueError(f"Duplicate inline character key '{resolved_key}'")
            char_keys.add(resolved_key)

        loc_keys: set[str] = set()
        for loc in self.locations:
            resolved_key = loc.key if loc.key is not None else loc.name
            if resolved_key in loc_keys:
                raise ValueError(f"Duplicate inline location key '{resolved_key}'")
            loc_keys.add(resolved_key)

        for idx, shot in enumerate(self.shots):
            if shot.character_key is not None and shot.character_key not in char_keys:
                raise ValueError(
                    f"Shot[{idx}] references unknown character_key '{shot.character_key}'"
                )
            if shot.location_key is not None and shot.location_key not in loc_keys:
                raise ValueError(
                    f"Shot[{idx}] references unknown location_key '{shot.location_key}'"
                )
        return self


class _GenerateKeyframeInput(BaseModel):
    include_end_frame: bool = False
    end_frame_prompt: str | None = None
    end_frame_seed: int | None = None


class _AnimateShotInput(BaseModel):
    width: int = Field(default=640, ge=64, le=1920)
    height: int = Field(default=360, ge=64, le=1080)
    steps: int = Field(default=4, ge=2, le=50)
    cfg: float = Field(default=1.0, gt=0.0, le=20.0)
    shift: float = Field(default=5.0, gt=0.0, le=20.0)
    seed: int | None = None
    camera_preset: CameraPreset | None = None
    duration_sec: Literal[3, 5] | None = None


class _ExportFilmInput(BaseModel):
    shot_ids: list[str] | None = None
    resolution: str = "1920x1080"
    fps: Literal[24, 30] = 24

    @field_validator("shot_ids")
    @classmethod
    def _shot_ids_non_empty(cls, value: list[str] | None) -> list[str] | None:
        if value is not None and len(value) == 0:
            raise ValueError("shot_ids cannot be empty when provided")
        return value

    @field_validator("resolution")
    @classmethod
    def _valid_resolution(cls, value: str) -> str:
        match = _RESOLUTION_RE.match(value.strip())
        if not match:
            raise ValueError("resolution must match '<width>x<height>' (e.g. '1920x1080')")
        w, h = int(match.group(1)), int(match.group(2))
        if w < 64 or h < 64:
            raise ValueError("resolution dimensions must be >= 64")
        return f"{w}x{h}"


class _JobQueryInput(BaseModel):
    job_id: str | None = None
    project_id: str | None = None
    status: JobStatus | None = None
    limit: int = Field(default=50, ge=1, le=200)


@mcp.tool()
async def get_health() -> dict[str, Any]:
    """Check FastAPI, SQLite, ComfyUI, and FFmpeg health status."""
    return await _request_json("GET", "/health")


@mcp.tool()
async def list_projects() -> dict[str, Any]:
    """List all Higgs_clone projects ordered newest first."""
    projects = await _request_json("GET", "/api/projects")
    return {"projects": projects, "count": len(projects)}


@mcp.tool()
async def get_project(project_id: str) -> dict[str, Any]:
    """Fetch a project and its ordered shots (including statuses and media paths)."""
    pid = _require_non_blank(project_id, "project_id")
    return await _request_json("GET", f"/api/projects/{pid}")


@mcp.tool()
async def create_project(name: str, description: str = "") -> dict[str, Any]:
    """Create a new Higgs_clone project."""
    validated = _validate_model(_ProjectCreateInput, name=name, description=description)
    return await _request_json("POST", "/api/projects", json=validated.model_dump())


@mcp.tool()
async def list_characters() -> dict[str, Any]:
    """List all reusable characters in the Character Bank."""
    characters = await _request_json("GET", "/api/characters")
    return {"characters": characters, "count": len(characters)}


@mcp.tool()
async def create_character(
    name: str,
    prompt_tokens: str,
    image_paths: list[str],
    face_weight: float = 0.85,
) -> dict[str, Any]:
    """Create a character by uploading 1 to 5 local reference images (.png/.jpg/.jpeg/.webp)."""
    validated = _validate_model(
        _CharacterCreateInput,
        name=name,
        prompt_tokens=prompt_tokens,
        face_weight=face_weight,
    )
    if not (1 <= len(image_paths) <= 5):
        raise ToolError("'image_paths' must contain between 1 and 5 local image paths.")

    multipart_files: list[tuple[str, tuple[str, bytes, str]]] = []
    for path_str in image_paths:
        filename, data, mime_type = _load_image_upload(path_str)
        multipart_files.append(("files", (filename, data, mime_type)))

    form_data = {
        "name": validated.name,
        "prompt_tokens": validated.prompt_tokens,
        "face_weight": str(validated.face_weight),
    }
    return await _request_json("POST", "/api/characters", data=form_data, files=multipart_files)


@mcp.tool()
async def list_locations() -> dict[str, Any]:
    """List all reusable locations in the Scene Anchor Bank."""
    locations = await _request_json("GET", "/api/locations")
    return {"locations": locations, "count": len(locations)}


@mcp.tool()
async def create_location(
    name: str,
    prompt_tokens: str,
    anchor_image_path: str,
    scene_weight: float = 0.65,
) -> dict[str, Any]:
    """Create a location by uploading a local scene anchor image (.png/.jpg/.jpeg/.webp)."""
    validated = _validate_model(
        _LocationCreateInput,
        name=name,
        prompt_tokens=prompt_tokens,
        scene_weight=scene_weight,
    )
    filename, data, mime_type = _load_image_upload(anchor_image_path)
    form_data = {
        "name": validated.name,
        "prompt_tokens": validated.prompt_tokens,
        "scene_weight": str(validated.scene_weight),
    }
    return await _request_json(
        "POST",
        "/api/locations",
        data=form_data,
        files={"file": (filename, data, mime_type)},
    )


@mcp.tool()
async def add_shot(
    project_id: str,
    order_index: int,
    prompt: str,
    negative_prompt: str = "",
    character_id: str | None = None,
    location_id: str | None = None,
    camera_preset: CameraPreset = "static",
    duration_sec: Literal[3, 5] = 3,
    seed: int | None = None,
) -> dict[str, Any]:
    """Add a shot to an existing project storyboard."""
    pid = _require_non_blank(project_id, "project_id")
    validated = _validate_model(
        _ShotCreateInput,
        order_index=order_index,
        prompt=prompt,
        negative_prompt=negative_prompt,
        character_id=character_id,
        location_id=location_id,
        camera_preset=camera_preset,
        duration_sec=duration_sec,
        seed=seed,
    )
    return await _request_json(
        "POST",
        f"/api/projects/{pid}/shots",
        json=validated.model_dump(),
    )


@mcp.tool()
async def import_storyboard(
    name: str,
    shots: list[StoryboardShotInput],
    description: str = "",
    characters: list[StoryboardCharacterInput] | None = None,
    locations: list[StoryboardLocationInput] | None = None,
) -> dict[str, Any]:
    """Atomically import a full storyboard (project, optional inline characters/locations, and ordered shots)."""
    validated = _validate_model(
        _StoryboardImportInput,
        name=name,
        description=description,
        characters=characters or [],
        locations=locations or [],
        shots=shots,
    )
    return await _request_json(
        "POST",
        "/api/projects/import-storyboard",
        json=validated.model_dump(exclude_none=True),
    )


@mcp.tool()
async def generate_keyframe(
    shot_id: str,
    include_end_frame: bool = False,
    end_frame_prompt: str | None = None,
    end_frame_seed: int | None = None,
) -> dict[str, Any]:
    """Enqueue a Stage 1 SDXL + IP-Adapter keyframe generation job for a shot."""
    sid = _require_non_blank(shot_id, "shot_id")
    validated = _validate_model(
        _GenerateKeyframeInput,
        include_end_frame=include_end_frame,
        end_frame_prompt=end_frame_prompt,
        end_frame_seed=end_frame_seed,
    )
    return await _request_json(
        "POST",
        f"/api/shots/{sid}/generate-keyframe",
        json=validated.model_dump(),
    )


@mcp.tool()
async def approve_keyframe(shot_id: str) -> dict[str, Any]:
    """Approve a shot's generated Stage 1 keyframe, unlocking Stage 2 animation."""
    sid = _require_non_blank(shot_id, "shot_id")
    return await _request_json("POST", f"/api/shots/{sid}/approve-keyframe")


@mcp.tool()
async def animate_shot(
    shot_id: str,
    width: int = 640,
    height: int = 360,
    steps: int = 4,
    cfg: float = 1.0,
    shift: float = 5.0,
    seed: int | None = None,
    camera_preset: CameraPreset | None = None,
    duration_sec: Literal[3, 5] | None = None,
) -> dict[str, Any]:
    """Enqueue a Stage 2 Wan 2.2 I2V animation job for an approved shot."""
    sid = _require_non_blank(shot_id, "shot_id")
    validated = _validate_model(
        _AnimateShotInput,
        width=width,
        height=height,
        steps=steps,
        cfg=cfg,
        shift=shift,
        seed=seed,
        camera_preset=camera_preset,
        duration_sec=duration_sec,
    )
    return await _request_json(
        "POST",
        f"/api/shots/{sid}/animate",
        json=validated.model_dump(),
    )


@mcp.tool()
async def get_job_status(
    job_id: str | None = None,
    project_id: str | None = None,
    status: JobStatus | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    """Query /api/jobs to inspect a specific job by job_id or list recent jobs with status/progress/errors."""
    validated = _validate_model(
        _JobQueryInput,
        job_id=job_id,
        project_id=project_id,
        status=status,
        limit=limit,
    )
    params: dict[str, Any] = {
        "limit": 200 if validated.job_id is not None else validated.limit,
    }
    if validated.project_id is not None:
        params["project_id"] = validated.project_id
    if validated.status is not None:
        params["status"] = validated.status

    jobs = await _request_json("GET", "/api/jobs", params=params)
    if validated.job_id is not None:
        for job in jobs:
            if job.get("id") == validated.job_id:
                return job
        raise ToolError(f"Job '{validated.job_id}' not found.")
    return {"jobs": jobs, "count": len(jobs)}


@mcp.tool()
async def export_film(
    project_id: str,
    shot_ids: list[str] | None = None,
    resolution: str = "1920x1080",
    fps: Literal[24, 30] = 24,
) -> dict[str, Any]:
    """Enqueue a Stage 3 RIFE + Real-ESRGAN + FFmpeg 1080p film export job for a project."""
    pid = _require_non_blank(project_id, "project_id")
    validated = _validate_model(
        _ExportFilmInput,
        shot_ids=shot_ids,
        resolution=resolution,
        fps=fps,
    )
    return await _request_json(
        "POST",
        f"/api/projects/{pid}/export",
        json=validated.model_dump(),
    )


@mcp.tool()
async def list_exports(project_id: str) -> dict[str, Any]:
    """List completed Stage 3 film exports for a project ordered newest first."""
    pid = _require_non_blank(project_id, "project_id")
    exports = await _request_json("GET", f"/api/projects/{pid}/exports")
    return {"exports": exports, "count": len(exports)}


if __name__ == "__main__":
    mcp.run(transport="stdio")
