from __future__ import annotations

from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator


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


def _reject_blank(value: str) -> str:
    if not value.strip():
        raise ValueError("Value must not be blank.")
    return value


NonBlankStr = Annotated[str, Field(min_length=1), AfterValidator(_reject_blank)]


class StoryboardCharacterImport(BaseModel):
    """Inline character definition for storyboard import."""

    key: NonBlankStr | None = Field(default=None, max_length=200)
    name: NonBlankStr = Field(max_length=200)
    prompt_tokens: NonBlankStr
    face_weight: float = Field(default=0.85, ge=0.0, le=2.0)
    reference_paths: list[NonBlankStr] = Field(min_length=1, max_length=5)

    @property
    def lookup_key(self) -> str:
        """Return the key used by shots to reference this inline character."""
        return self.key if self.key is not None else self.name


class StoryboardLocationImport(BaseModel):
    """Inline location definition for storyboard import."""

    key: NonBlankStr | None = Field(default=None, max_length=200)
    name: NonBlankStr = Field(max_length=200)
    prompt_tokens: NonBlankStr
    scene_weight: float = Field(default=0.65, ge=0.0, le=2.0)
    anchor_image_path: NonBlankStr

    @property
    def lookup_key(self) -> str:
        """Return the key used by shots to reference this inline location."""
        return self.key if self.key is not None else self.name


class StoryboardShotImport(BaseModel):
    """Shot definition inside a storyboard import payload."""

    order_index: int | None = Field(default=None, ge=0)
    prompt: NonBlankStr
    negative_prompt: str = ""
    character_id: NonBlankStr | None = None
    character_key: NonBlankStr | None = None
    location_id: NonBlankStr | None = None
    location_key: NonBlankStr | None = None
    camera_preset: CameraPreset = "static"
    duration_sec: Literal[3, 5] = 3
    seed: int | None = None

    @model_validator(mode="after")
    def _validate_mutually_exclusive_refs(self) -> StoryboardShotImport:
        if self.character_id is not None and self.character_key is not None:
            raise ValueError(
                "Shot cannot specify both 'character_id' and 'character_key'."
            )
        if self.location_id is not None and self.location_key is not None:
            raise ValueError(
                "Shot cannot specify both 'location_id' and 'location_key'."
            )
        return self


class StoryboardImportRequest(BaseModel):
    """Validated JSON storyboard payload for one-shot project creation."""

    name: NonBlankStr = Field(max_length=200)
    description: str = ""
    characters: list[StoryboardCharacterImport] = Field(default_factory=list)
    locations: list[StoryboardLocationImport] = Field(default_factory=list)
    shots: list[StoryboardShotImport] = Field(min_length=1)

    @model_validator(mode="after")
    def _validate_inline_references(self) -> StoryboardImportRequest:
        char_keys: set[str] = set()
        for char in self.characters:
            if char.lookup_key in char_keys:
                raise ValueError(
                    f"Duplicate inline character key/name '{char.lookup_key}'."
                )
            char_keys.add(char.lookup_key)

        loc_keys: set[str] = set()
        for loc in self.locations:
            if loc.lookup_key in loc_keys:
                raise ValueError(
                    f"Duplicate inline location key/name '{loc.lookup_key}'."
                )
            loc_keys.add(loc.lookup_key)

        for idx, shot in enumerate(self.shots):
            if shot.character_key is not None and shot.character_key not in char_keys:
                raise ValueError(
                    f"Shot {idx} references unknown character_key '{shot.character_key}'."
                )
            if shot.location_key is not None and shot.location_key not in loc_keys:
                raise ValueError(
                    f"Shot {idx} references unknown location_key '{shot.location_key}'."
                )

        return self


class StoryboardImportResponse(BaseModel):
    """Response payload for POST /api/projects/import-storyboard."""

    project: ProjectRead
    characters: list[CharacterRead]
    locations: list[LocationRead]
    shots: list[ShotRead]
