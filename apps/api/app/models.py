from __future__ import annotations

from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

CameraPreset = Literal["static", "pan_left", "pan_right", "tilt_up", "tilt_down", "dolly_in", "dolly_out", "orbit_subtle"]
ShotStatus = Literal["draft", "keyframe_pending", "keyframe_ready", "keyframe_approved", "animating", "animated", "failed"]
JobStage = Literal["stage1_keyframe", "stage2_animate", "stage3_export"]
JobStatus = Literal["queued", "running", "completed", "failed", "cancelled"]


def _reject_blank(value: str) -> str:
    if not value.strip():
        raise ValueError("Value must not be blank.")
    return value


NonBlankStr = Annotated[str, Field(min_length=1), AfterValidator(_reject_blank)]


class _ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class HealthResponse(BaseModel):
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


class ProjectRead(ProjectCreate, _ORMModel):
    id: str
    created_at: str
    updated_at: str


class _AssetCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    prompt_tokens: str = Field(min_length=1)


class CharacterCreate(_AssetCreate):
    face_weight: float = Field(default=0.85, ge=0.0, le=2.0)


class CharacterRead(CharacterCreate, _ORMModel):
    id: str
    reference_paths: list[str]
    created_at: str


class LocationCreate(_AssetCreate):
    scene_weight: float = Field(default=0.65, ge=0.0, le=2.0)


class LocationRead(LocationCreate, _ORMModel):
    id: str
    anchor_image_path: str
    created_at: str


class _ShotFields(BaseModel):
    prompt: str = Field(min_length=1)
    negative_prompt: str = ""
    character_id: str | None = None
    location_id: str | None = None
    camera_preset: CameraPreset = "static"
    duration_sec: Literal[3, 5] = 3
    seed: int | None = None


class ShotCreate(_ShotFields):
    order_index: int = Field(ge=0)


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
    include_end_frame: bool = False
    end_frame_prompt: str | None = None
    end_frame_seed: int | None = None


class AnimateShotRequest(BaseModel):
    width: int = Field(default=640, ge=64, le=1920)
    height: int = Field(default=360, ge=64, le=1080)
    steps: int = Field(default=4, ge=2, le=50)
    cfg: float = Field(default=1.0, gt=0.0, le=20.0)
    shift: float = Field(default=5.0, gt=0.0, le=20.0)
    seed: int | None = None
    camera_preset: CameraPreset | None = None
    duration_sec: Literal[3, 5] | None = None


class ShotRead(_ShotFields, _ORMModel):
    id: str
    project_id: str
    order_index: int
    duration_sec: int
    status: ShotStatus
    start_frame_path: str | None = None
    end_frame_path: str | None = None
    base_clip_path: str | None = None
    created_at: str
    updated_at: str


class JobRead(_ORMModel):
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


class ExportRead(ExportCreate, _ORMModel):
    id: str
    project_id: str
    output_path: str
    shot_ids: list[str]
    fps: int
    created_at: str


class _InlineAssetImport(BaseModel):
    key: NonBlankStr | None = Field(default=None, max_length=200)
    name: NonBlankStr = Field(max_length=200)
    prompt_tokens: NonBlankStr

    @property
    def lookup_key(self) -> str:
        return self.key if self.key is not None else self.name


class StoryboardCharacterImport(_InlineAssetImport):
    face_weight: float = Field(default=0.85, ge=0.0, le=2.0)
    reference_paths: list[NonBlankStr] = Field(min_length=1, max_length=5)


class StoryboardLocationImport(_InlineAssetImport):
    scene_weight: float = Field(default=0.65, ge=0.0, le=2.0)
    anchor_image_path: NonBlankStr


class StoryboardShotImport(_ShotFields):
    order_index: int | None = Field(default=None, ge=0)
    prompt: NonBlankStr
    character_id: NonBlankStr | None = None
    character_key: NonBlankStr | None = None
    location_id: NonBlankStr | None = None
    location_key: NonBlankStr | None = None

    @model_validator(mode="after")
    def _validate_mutually_exclusive_refs(self) -> StoryboardShotImport:
        if self.character_id is not None and self.character_key is not None:
            raise ValueError("Shot cannot specify both 'character_id' and 'character_key'.")
        if self.location_id is not None and self.location_key is not None:
            raise ValueError("Shot cannot specify both 'location_id' and 'location_key'.")
        return self


class StoryboardImportRequest(BaseModel):
    name: NonBlankStr = Field(max_length=200)
    description: str = ""
    characters: list[StoryboardCharacterImport] = Field(default_factory=list)
    locations: list[StoryboardLocationImport] = Field(default_factory=list)
    shots: list[StoryboardShotImport] = Field(min_length=1)

    @model_validator(mode="after")
    def _validate_inline_references(self) -> StoryboardImportRequest:
        char_keys, loc_keys = set(), set()
        for c in self.characters:
            if c.lookup_key in char_keys:
                raise ValueError(f"Duplicate inline character key/name '{c.lookup_key}'.")
            char_keys.add(c.lookup_key)
        for loc in self.locations:
            if loc.lookup_key in loc_keys:
                raise ValueError(f"Duplicate inline location key/name '{loc.lookup_key}'.")
            loc_keys.add(loc.lookup_key)
        for idx, shot in enumerate(self.shots):
            if shot.character_key is not None and shot.character_key not in char_keys:
                raise ValueError(f"Shot {idx} references unknown character_key '{shot.character_key}'.")
            if shot.location_key is not None and shot.location_key not in loc_keys:
                raise ValueError(f"Shot {idx} references unknown location_key '{shot.location_key}'.")
        return self


class StoryboardImportResponse(BaseModel):
    project: ProjectRead
    characters: list[CharacterRead]
    locations: list[LocationRead]
    shots: list[ShotRead]
