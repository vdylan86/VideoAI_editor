from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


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

ShotStatus = Literal[
    "draft",
    "keyframe_pending",
    "keyframe_ready",
    "keyframe_approved",
    "animating",
    "animated",
    "failed",
]

JobStage = Literal["stage1_keyframe", "stage2_animate", "stage3_export"]
JobStatus = Literal["queued", "running", "completed", "failed", "cancelled"]


class HealthResponse(BaseModel):
    """Health check response summarizing local dependencies."""

    status: Literal["ok", "degraded"]
    sqlite: bool
    comfyui: bool
    ffmpeg: bool


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = ""


class ProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None


class ProjectRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    description: str
    created_at: str
    updated_at: str


class CharacterCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    prompt_tokens: str = Field(min_length=1)
    face_weight: float = Field(default=0.85, ge=0.0, le=2.0)


class CharacterRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    prompt_tokens: str
    face_weight: float
    reference_paths: list[str]
    created_at: str


class LocationCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    prompt_tokens: str = Field(min_length=1)
    scene_weight: float = Field(default=0.65, ge=0.0, le=2.0)


class LocationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    prompt_tokens: str
    scene_weight: float
    anchor_image_path: str
    created_at: str


class ShotCreate(BaseModel):
    order_index: int = Field(ge=0)
    prompt: str = Field(min_length=1)
    negative_prompt: str = ""
    character_id: str | None = None
    location_id: str | None = None
    camera_preset: CameraPreset = "static"
    duration_sec: Literal[3, 5] = 3
    seed: int | None = None


class ShotUpdate(BaseModel):
    order_index: int | None = Field(default=None, ge=0)
    prompt: str | None = Field(default=None, min_length=1)
    negative_prompt: str | None = None
    character_id: str | None = None
    location_id: str | None = None
    camera_preset: CameraPreset | None = None
    duration_sec: Literal[3, 5] | None = None
    seed: int | None = None


class GenerateKeyframeRequest(BaseModel):
    """Optional parameters for Stage 1 keyframe generation."""

    include_end_frame: bool = False
    end_frame_prompt: str | None = None
    end_frame_seed: int | None = None


class AnimateShotRequest(BaseModel):
    """Optional parameters for Stage 2 Wan 2.2 video animation."""

    width: int = Field(default=640, ge=64, le=1920)
    height: int = Field(default=360, ge=64, le=1080)
    steps: int = Field(default=4, ge=2, le=50)
    cfg: float = Field(default=1.0, gt=0.0, le=20.0)
    shift: float = Field(default=5.0, gt=0.0, le=20.0)
    seed: int | None = None
    camera_preset: CameraPreset | None = None
    duration_sec: Literal[3, 5] | None = None


class ShotRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str
    order_index: int
    prompt: str
    negative_prompt: str
    character_id: str | None = None
    location_id: str | None = None
    camera_preset: CameraPreset
    duration_sec: int
    seed: int | None = None
    status: ShotStatus
    start_frame_path: str | None = None
    end_frame_path: str | None = None
    base_clip_path: str | None = None
    created_at: str
    updated_at: str


class JobRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    shot_id: str | None = None
    project_id: str | None = None
    stage: JobStage
    status: JobStatus
    progress: float = 0.0
    comfy_prompt_id: str | None = None
    error_message: str | None = None
    started_at: str | None = None
    completed_at: str | None = None
    created_at: str


class ExportCreate(BaseModel):
    shot_ids: list[str] | None = None
    resolution: str = "1920x1080"
    fps: Literal[24, 30] = 24


class ExportRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str
    output_path: str
    shot_ids: list[str]
    resolution: str
    fps: int
    created_at: str
