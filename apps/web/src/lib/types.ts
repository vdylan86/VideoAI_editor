export type CameraPreset =
  | "static"
  | "pan_left"
  | "pan_right"
  | "tilt_up"
  | "tilt_down"
  | "dolly_in"
  | "dolly_out"
  | "orbit_subtle";

export interface CameraPresetMeta {
  id: CameraPreset;
  label: string;
  description: string;
}

export const CAMERA_PRESETS: readonly CameraPresetMeta[] = [
  { id: "static", label: "Static", description: "Locked-off tripod camera" },
  { id: "pan_left", label: "Pan Left", description: "Smooth horizontal pan left" },
  { id: "pan_right", label: "Pan Right", description: "Smooth horizontal pan right" },
  { id: "tilt_up", label: "Tilt Up", description: "Vertical tilt upward" },
  { id: "tilt_down", label: "Tilt Down", description: "Vertical tilt downward" },
  { id: "dolly_in", label: "Dolly In", description: "Forward push-in toward subject" },
  { id: "dolly_out", label: "Dolly Out", description: "Backward pull-out reveal" },
  { id: "orbit_subtle", label: "Orbit Subtle", description: "Gentle arc around subject" },
] as const;

export type ShotStatus =
  | "draft"
  | "keyframe_pending"
  | "keyframe_ready"
  | "keyframe_approved"
  | "animating"
  | "animated"
  | "failed";

export type JobStage = "stage1_keyframe" | "stage2_animate" | "stage3_export";

export type JobStatus =
  | "queued"
  | "running"
  | "completed"
  | "failed"
  | "cancelled";

export interface HealthResponse {
  status: "ok" | "degraded";
  sqlite: boolean;
  comfyui: boolean;
  ffmpeg: boolean;
}

export interface ProjectRead {
  id: string;
  name: string;
  description: string;
  created_at: string;
  updated_at: string;
}

export interface ProjectCreate {
  name: string;
  description?: string;
}

export interface ProjectUpdate {
  name?: string;
  description?: string;
}

export interface ShotRead {
  id: string;
  project_id: string;
  order_index: number;
  prompt: string;
  negative_prompt: string;
  character_id: string | null;
  location_id: string | null;
  camera_preset: CameraPreset;
  duration_sec: number;
  seed: number | null;
  status: ShotStatus;
  start_frame_path: string | null;
  end_frame_path: string | null;
  base_clip_path: string | null;
  created_at: string;
  updated_at: string;
}

export interface ProjectDetailRead extends ProjectRead {
  shots: ShotRead[];
}

export interface CharacterRead {
  id: string;
  name: string;
  prompt_tokens: string;
  face_weight: number;
  reference_paths: string[];
  created_at: string;
}

export interface CharacterCreateInput {
  name: string;
  prompt_tokens: string;
  face_weight?: number;
  files: File[];
}

export interface LocationRead {
  id: string;
  name: string;
  prompt_tokens: string;
  scene_weight: number;
  anchor_image_path: string;
  created_at: string;
}

export interface LocationCreateInput {
  name: string;
  prompt_tokens: string;
  scene_weight?: number;
  file: File;
}

export interface ShotCreate {
  order_index: number;
  prompt: string;
  negative_prompt?: string;
  character_id?: string | null;
  location_id?: string | null;
  camera_preset?: CameraPreset;
  duration_sec?: 3 | 5;
  seed?: number | null;
}

export interface ShotUpdate {
  order_index?: number;
  prompt?: string;
  negative_prompt?: string;
  character_id?: string | null;
  location_id?: string | null;
  camera_preset?: CameraPreset;
  duration_sec?: 3 | 5;
  seed?: number | null;
}

export interface GenerateKeyframeRequest {
  include_end_frame?: boolean;
  end_frame_prompt?: string | null;
  end_frame_seed?: number | null;
}

export interface AnimateShotRequest {
  width?: number;
  height?: number;
  steps?: number;
  cfg?: number;
  shift?: number;
  seed?: number | null;
  camera_preset?: CameraPreset | null;
  duration_sec?: 3 | 5 | null;
}

export interface JobRead {
  id: string;
  shot_id: string | null;
  project_id: string | null;
  stage: JobStage;
  status: JobStatus;
  progress: number;
  comfy_prompt_id: string | null;
  error_message: string | null;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
}

export interface ListJobsParams {
  project_id?: string;
  status?: JobStatus;
  limit?: number;
}

export interface ExportCreate {
  shot_ids?: string[] | null;
  resolution?: string;
  fps?: 24 | 30;
}

export interface ExportRead {
  id: string;
  project_id: string;
  output_path: string;
  shot_ids: string[];
  resolution: string;
  fps: number;
  created_at: string;
}

export interface ShotUpdateEvent {
  shot_id: string;
  project_id: string;
  status: ShotStatus;
  start_frame_path?: string | null;
  end_frame_path?: string | null;
  base_clip_path?: string | null;
}

export interface ExportCompleteEvent {
  export_id: string;
  id: string;
  project_id: string;
  job_id: string;
  output_path: string;
  shot_ids: string[];
  resolution: string;
  fps: number;
  created_at: string;
}

export type SseConnectionStatus = "connecting" | "open" | "error" | "closed";
