from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Annotated, Any, Literal

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import AfterValidator, BaseModel, Field, ValidationError, model_validator

CameraPreset = Literal["static", "pan_left", "pan_right", "tilt_up", "tilt_down", "dolly_in", "dolly_out", "orbit_subtle"]
JobStatus = Literal["queued", "running", "completed", "failed", "cancelled"]
ALLOWED_IMAGE_EXTENSIONS: dict[str, str] = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
_CAMERA_PRESETS = {"static", "pan_left", "pan_right", "tilt_up", "tilt_down", "dolly_in", "dolly_out", "orbit_subtle"}
_JOB_STATUSES = {"queued", "running", "completed", "failed", "cancelled"}
_RESOLUTION_RE = re.compile(r"^(\d+)x(\d+)$")

mcp = MCPServer(
    "higgs_clone",
    version="0.1.0",
    instructions=(
        "Local Higgs_clone AI video studio orchestrator. Use these tools to create projects, "
        "characters, locations, storyboards, generate and approve Stage 1 keyframes, "
        "animate Stage 2 shots, poll GPU jobs, and export final 1080p Stage 3 films."
    ),
)

def get_api_base_url() -> str:
    """Return configured FastAPI base URL from HIGGS_API_URL (default http://127.0.0.1:8000)."""
    return (os.environ.get("HIGGS_API_URL") or "http://127.0.0.1:8000").strip().rstrip("/")

def create_http_client() -> httpx.AsyncClient:
    """Create an AsyncClient targeting the local Higgs_clone FastAPI server."""
    return httpx.AsyncClient(base_url=get_api_base_url(), timeout=120.0)

def _non_blank(value: str | None) -> str | None:
    if value is not None and not value.strip():
        raise ValueError("value must not be blank")
    return value

NonBlankStr = Annotated[str, Field(min_length=1), AfterValidator(_non_blank)]
ShortStr = Annotated[str, Field(min_length=1, max_length=200), AfterValidator(_non_blank)]
OptShortStr = Annotated[str | None, Field(default=None, min_length=1, max_length=200), AfterValidator(_non_blank)]

def _require_non_blank(value: str, field_name: str, *, max_len: int | None = None) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ToolError(f"'{field_name}' must be a non-empty string.")
    if max_len is not None and len(value) > max_len:
        raise ToolError(f"'{field_name}' must be at most {max_len} characters.")
    return value
def _validate_model(model_cls: type[BaseModel], **kwargs: Any) -> BaseModel:
    try:
        return model_cls(**kwargs)
    except ValidationError as exc:
        raise ToolError(f"Invalid arguments for {model_cls.__name__}: {exc}") from exc

def _load_image_upload(path_str: str) -> tuple[str, bytes, str]:
    """Validate and read a local image file for multipart upload."""
    _require_non_blank(path_str, "image_path")
    path = Path(path_str)
    if not path.is_file():
        raise ToolError(f"Image file not found: '{path_str}'.")
    mime_type = ALLOWED_IMAGE_EXTENSIONS.get(path.suffix.lower())
    if mime_type is None:
        raise ToolError(f"Unsupported image extension '{path.suffix.lower() or 'none'}' for '{path_str}'. Allowed: {', '.join(sorted(ALLOWED_IMAGE_EXTENSIONS))}.")
    data = path.read_bytes()
    if not data:
        raise ToolError(f"Image file is empty: '{path_str}'.")
    return path.name, data, mime_type

async def _request_json(method: str, path: str, **kwargs: Any) -> Any:
    """Execute an HTTP request against FastAPI and propagate errors as ToolError."""
    base_url = get_api_base_url()
    try:
        async with create_http_client() as client:
            response = await client.request(method, path, **kwargs)
    except httpx.RequestError as exc:
        raise ToolError(f"Failed to reach Higgs_clone API at {base_url} ({method} {path}): {exc}") from exc
    if response.is_error:
        detail = ""
        try:
            detail = str((response.json() or {}).get("detail", ""))
        except Exception:
            pass
        raise ToolError(f"FastAPI error {response.status_code} on {method} {path}: {detail or response.text.strip() or response.reason_phrase or 'HTTP error'}")
    return {} if response.status_code == 204 or not response.content else response.json()

async def _list_items(path: str, key: str) -> dict[str, Any]:
    items = await _request_json("GET", path)
    return {key: items, "count": len(items)}

def _validate_asset(name: str, prompt_tokens: str, weight: float, weight_name: str) -> tuple[str, str, str]:
    _require_non_blank(name, "name", max_len=200)
    _require_non_blank(prompt_tokens, "prompt_tokens")
    if not (0.0 <= weight <= 2.0):
        raise ToolError(f"'{weight_name}' must be between 0.0 and 2.0.")
    return name, prompt_tokens, str(weight)

class _StoryboardEntity(BaseModel):
    key: OptShortStr = None
    name: ShortStr
    prompt_tokens: NonBlankStr

class StoryboardCharacterInput(_StoryboardEntity):
    """Inline character definition for import_storyboard."""
    face_weight: float = Field(default=0.85, ge=0.0, le=2.0)
    reference_paths: list[NonBlankStr] = Field(min_length=1, max_length=5)

class StoryboardLocationInput(_StoryboardEntity):
    """Inline location definition for import_storyboard."""
    scene_weight: float = Field(default=0.65, ge=0.0, le=2.0)
    anchor_image_path: NonBlankStr

class StoryboardShotInput(BaseModel):
    """Shot definition for import_storyboard."""
    order_index: int | None = Field(default=None, ge=0)
    prompt: NonBlankStr
    negative_prompt: str = ""
    character_id: str | None = None
    character_key: str | None = None
    location_id: str | None = None
    location_key: str | None = None
    camera_preset: CameraPreset = "static"
    duration_sec: Literal[3, 5] = 3
    seed: int | None = None

    @model_validator(mode="after")
    def _check_exclusive_refs(self) -> StoryboardShotInput:
        if self.character_id is not None and self.character_key is not None:
            raise ValueError("character_id and character_key are mutually exclusive")
        if self.location_id is not None and self.location_key is not None:
            raise ValueError("location_id and location_key are mutually exclusive")
        return self

class _StoryboardImportInput(BaseModel):
    name: ShortStr
    description: str = ""
    characters: list[StoryboardCharacterInput] = Field(default_factory=list)
    locations: list[StoryboardLocationInput] = Field(default_factory=list)
    shots: list[StoryboardShotInput] = Field(min_length=1)

    @model_validator(mode="after")
    def _validate_inline_keys(self) -> _StoryboardImportInput:
        key_sets: dict[str, set[str]] = {}
        for kind, items in (("character", self.characters), ("location", self.locations)):
            seen: set[str] = set()
            for item in items:
                resolved = item.key if item.key is not None else item.name
                if resolved in seen:
                    raise ValueError(f"Duplicate inline {kind} key '{resolved}'")
                seen.add(resolved)
            key_sets[kind] = seen
        for idx, shot in enumerate(self.shots):
            if shot.character_key is not None and shot.character_key not in key_sets["character"]:
                raise ValueError(f"Shot[{idx}] references unknown character_key '{shot.character_key}'")
            if shot.location_key is not None and shot.location_key not in key_sets["location"]:
                raise ValueError(f"Shot[{idx}] references unknown location_key '{shot.location_key}'")
        return self

@mcp.tool()
async def get_health() -> dict[str, Any]:
    """Check FastAPI, SQLite, ComfyUI, and FFmpeg health status."""
    return await _request_json("GET", "/health")

@mcp.tool()
async def list_projects() -> dict[str, Any]:
    """List all Higgs_clone projects ordered newest first."""
    return await _list_items("/api/projects", "projects")

@mcp.tool()
async def get_project(project_id: str) -> dict[str, Any]:
    """Fetch a project and its ordered shots (including statuses and media paths)."""
    return await _request_json("GET", f"/api/projects/{_require_non_blank(project_id, 'project_id')}")

@mcp.tool()
async def create_project(name: str, description: str = "") -> dict[str, Any]:
    """Create a new Higgs_clone project."""
    return await _request_json("POST", "/api/projects", json={"name": _require_non_blank(name, "name", max_len=200), "description": description})

@mcp.tool()
async def list_characters() -> dict[str, Any]:
    """List all reusable characters in the Character Bank."""
    return await _list_items("/api/characters", "characters")

@mcp.tool()
async def create_character(name: str, prompt_tokens: str, image_paths: list[str], face_weight: float = 0.85) -> dict[str, Any]:
    """Create a character by uploading 1 to 5 local reference images (.png/.jpg/.jpeg/.webp)."""
    n, tokens, w = _validate_asset(name, prompt_tokens, face_weight, "face_weight")
    if not (1 <= len(image_paths) <= 5):
        raise ToolError("'image_paths' must contain between 1 and 5 local image paths.")
    return await _request_json("POST", "/api/characters", data={"name": n, "prompt_tokens": tokens, "face_weight": w}, files=[("files", _load_image_upload(p)) for p in image_paths])

@mcp.tool()
async def list_locations() -> dict[str, Any]:
    """List all reusable locations in the Scene Anchor Bank."""
    return await _list_items("/api/locations", "locations")

@mcp.tool()
async def create_location(name: str, prompt_tokens: str, anchor_image_path: str, scene_weight: float = 0.65) -> dict[str, Any]:
    """Create a location by uploading a local scene anchor image (.png/.jpg/.jpeg/.webp)."""
    n, tokens, w = _validate_asset(name, prompt_tokens, scene_weight, "scene_weight")
    return await _request_json("POST", "/api/locations", data={"name": n, "prompt_tokens": tokens, "scene_weight": w}, files={"file": _load_image_upload(anchor_image_path)})

@mcp.tool()
async def add_shot(
    project_id: str, order_index: int, prompt: str, negative_prompt: str = "",
    character_id: str | None = None, location_id: str | None = None,
    camera_preset: CameraPreset = "static", duration_sec: Literal[3, 5] = 3, seed: int | None = None,
) -> dict[str, Any]:
    """Add a shot to an existing project storyboard."""
    pid = _require_non_blank(project_id, "project_id")
    if order_index < 0:
        raise ToolError("'order_index' must be >= 0.")
    v = _validate_model(
        StoryboardShotInput, order_index=order_index, prompt=prompt, negative_prompt=negative_prompt,
        character_id=character_id, location_id=location_id, camera_preset=camera_preset, duration_sec=duration_sec, seed=seed,
    )
    return await _request_json("POST", f"/api/projects/{pid}/shots", json=v.model_dump(exclude={"character_key", "location_key"}))

@mcp.tool()
async def import_storyboard(
    name: str, shots: list[StoryboardShotInput], description: str = "",
    characters: list[StoryboardCharacterInput] | None = None, locations: list[StoryboardLocationInput] | None = None,
) -> dict[str, Any]:
    """Atomically import a full storyboard (project, optional inline characters/locations, and ordered shots)."""
    v = _validate_model(_StoryboardImportInput, name=name, description=description, characters=characters or [], locations=locations or [], shots=shots)
    return await _request_json("POST", "/api/projects/import-storyboard", json=v.model_dump(exclude_none=True))

@mcp.tool()
async def generate_keyframe(
    shot_id: str, include_end_frame: bool = False, end_frame_prompt: str | None = None, end_frame_seed: int | None = None,
) -> dict[str, Any]:
    """Enqueue a Stage 1 SDXL + IP-Adapter keyframe generation job for a shot."""
    sid = _require_non_blank(shot_id, "shot_id")
    return await _request_json("POST", f"/api/shots/{sid}/generate-keyframe", json={"include_end_frame": bool(include_end_frame), "end_frame_prompt": end_frame_prompt, "end_frame_seed": end_frame_seed})

@mcp.tool()
async def approve_keyframe(shot_id: str) -> dict[str, Any]:
    """Approve a shot's generated Stage 1 keyframe, unlocking Stage 2 animation."""
    return await _request_json("POST", f"/api/shots/{_require_non_blank(shot_id, 'shot_id')}/approve-keyframe")

@mcp.tool()
async def animate_shot(
    shot_id: str, width: int = 640, height: int = 360, steps: int = 4, cfg: float = 1.0,
    shift: float = 5.0, seed: int | None = None, camera_preset: CameraPreset | None = None,
    duration_sec: Literal[3, 5] | None = None,
) -> dict[str, Any]:
    """Enqueue a Stage 2 Wan 2.2 I2V animation job for an approved shot."""
    sid = _require_non_blank(shot_id, "shot_id")
    if not (64 <= width <= 1920 and 64 <= height <= 1080 and 2 <= steps <= 50 and 0.0 < cfg <= 20.0 and 0.0 < shift <= 20.0):
        raise ToolError("Invalid animate_shot dimensions or sampler parameters.")
    if camera_preset is not None and camera_preset not in _CAMERA_PRESETS:
        raise ToolError(f"Invalid camera_preset: {camera_preset}")
    if duration_sec is not None and duration_sec not in (3, 5):
        raise ToolError(f"Invalid duration_sec: {duration_sec}")
    return await _request_json("POST", f"/api/shots/{sid}/animate", json={"width": width, "height": height, "steps": steps, "cfg": cfg, "shift": shift, "seed": seed, "camera_preset": camera_preset, "duration_sec": duration_sec})

@mcp.tool()
async def get_job_status(
    job_id: str | None = None, project_id: str | None = None, status: JobStatus | None = None, limit: int = 50,
) -> dict[str, Any]:
    """Query /api/jobs to inspect a specific job by job_id or list recent jobs with status/progress/errors."""
    if not (1 <= limit <= 200) or (status is not None and status not in _JOB_STATUSES):
        raise ToolError("Invalid arguments for get_job_status: check limit (1-200) and status.")
    params = {k: val for k, val in (("limit", 200 if job_id else limit), ("project_id", project_id), ("status", status)) if val is not None}
    jobs = await _request_json("GET", "/api/jobs", params=params)
    if job_id is not None:
        for job in jobs:
            if job.get("id") == job_id:
                return job
        raise ToolError(f"Job '{job_id}' not found.")
    return {"jobs": jobs, "count": len(jobs)}

@mcp.tool()
async def export_film(
    project_id: str, shot_ids: list[str] | None = None, resolution: str = "1920x1080", fps: Literal[24, 30] = 24,
) -> dict[str, Any]:
    """Enqueue a Stage 3 RIFE + Real-ESRGAN + FFmpeg 1080p film export job for a project."""
    pid = _require_non_blank(project_id, "project_id")
    if (shot_ids is not None and not shot_ids) or fps not in (24, 30):
        raise ToolError("Invalid shot_ids or fps (must be 24 or 30).")
    match = _RESOLUTION_RE.match(resolution.strip())
    if not match or int(match.group(1)) < 64 or int(match.group(2)) < 64:
        raise ToolError("'resolution' must match '<width>x<height>' with dimensions >= 64.")
    return await _request_json("POST", f"/api/projects/{pid}/export", json={"shot_ids": shot_ids, "resolution": f"{int(match.group(1))}x{int(match.group(2))}", "fps": fps})

@mcp.tool()
async def list_exports(project_id: str) -> dict[str, Any]:
    """List completed Stage 3 film exports for a project ordered newest first."""
    return await _list_items(f"/api/projects/{_require_non_blank(project_id, 'project_id')}/exports", "exports")

if __name__ == "__main__":
    mcp.run(transport="stdio")
