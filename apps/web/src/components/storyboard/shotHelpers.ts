import type { CameraPreset, JobRead, ShotRead, ShotStatus, ShotUpdateEvent } from "@/lib/types";

export const SHOT_STATUS_META: Record<ShotStatus, { label: string; tone: string }> = {
  draft: { label: "Draft", tone: "border-slate-700 bg-slate-800/80 text-slate-300" },
  keyframe_pending: { label: "Keyframe Pending", tone: "border-amber-500/40 bg-amber-500/15 text-amber-300" },
  keyframe_ready: { label: "Keyframe Ready", tone: "border-sky-500/40 bg-sky-500/15 text-sky-300" },
  keyframe_approved: { label: "Keyframe Approved", tone: "border-emerald-500/40 bg-emerald-500/15 text-emerald-300" },
  animating: { label: "Animating", tone: "border-amber-500/40 bg-amber-500/15 text-amber-300" },
  animated: { label: "Animated", tone: "border-emerald-500/40 bg-emerald-500/20 text-emerald-200" },
  failed: { label: "Failed", tone: "border-rose-500/40 bg-rose-500/15 text-rose-300" },
};

export interface AnimateResolutionOption { id: "640x360" | "832x480"; label: string; description: string; width: number; height: number }
export const ANIMATE_RESOLUTIONS: readonly AnimateResolutionOption[] = [
  { id: "640x360", label: "640x360", description: "Fast draft", width: 640, height: 360 },
  { id: "832x480", label: "832x480", description: "High detail", width: 832, height: 480 },
] as const;

export const canGenerateKeyframe = (s: ShotStatus) => s === "draft" || s === "keyframe_ready" || s === "keyframe_approved" || s === "failed";
export const canAnimateShot = (s: ShotStatus) => s === "keyframe_approved" || s === "animated";
export const isShotProcessing = (s: ShotStatus) => s === "keyframe_pending" || s === "animating";

export interface ShotFormValues {
  prompt: string;
  negativePrompt: string;
  characterId: string;
  locationId: string;
  cameraPreset: CameraPreset;
  durationSec: 3 | 5;
  seedInput: string;
}

export function parseSeedInput(raw: string, errorLabel = "Seed"): { value: number | null; error?: string } {
  const trimmed = raw.trim();
  if (!trimmed) return { value: null };
  const n = Number(trimmed);
  return Number.isInteger(n) ? { value: n } : { value: null, error: `${errorLabel} must be an integer.` };
}

export function mergeShotWithOverride(shot: ShotRead, override?: ShotUpdateEvent): ShotRead {
  if (!override) return shot;
  return {
    ...shot,
    status: override.status,
    start_frame_path: override.start_frame_path !== undefined ? override.start_frame_path : shot.start_frame_path,
    end_frame_path: override.end_frame_path !== undefined ? override.end_frame_path : shot.end_frame_path,
    base_clip_path: override.base_clip_path !== undefined ? override.base_clip_path : shot.base_clip_path,
  };
}

export function mergeProjectJobs(
  initialJobs: JobRead[],
  localJobsById: Record<string, JobRead>,
  sseJobsById: Record<string, JobRead>,
  projectId: string
): Record<string, JobRead> {
  const merged: Record<string, JobRead> = {};
  for (const job of [...initialJobs, ...Object.values(localJobsById)]) merged[job.id] = job;
  for (const job of Object.values(sseJobsById)) {
    if (job.project_id === projectId || job.id in merged) merged[job.id] = job;
  }
  return merged;
}

export function selectLatestJobForShotFromMap(jobsById: Record<string, JobRead>, shotId: string): JobRead | undefined {
  const matches = Object.values(jobsById).filter((j) => j.shot_id === shotId);
  if (matches.length === 0) return undefined;
  matches.sort((a, b) => {
    const aActive = a.status === "running" || a.status === "queued";
    const bActive = b.status === "running" || b.status === "queued";
    return aActive !== bActive ? (aActive ? -1 : 1) : b.created_at.localeCompare(a.created_at);
  });
  return matches[0];
}
