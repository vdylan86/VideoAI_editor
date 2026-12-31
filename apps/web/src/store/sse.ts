import type {
  ExportCompleteEvent,
  JobRead,
  ShotUpdateEvent,
  SseConnectionStatus,
} from "@/lib/types";

export interface SseState {
  connectionStatus: SseConnectionStatus;
  jobsById: Record<string, JobRead>;
  shotOverridesById: Record<string, ShotUpdateEvent>;
  exportsByProject: Record<string, ExportCompleteEvent[]>;
  lastEventAt: number | null;
}

export const initialSseState: SseState = {
  connectionStatus: "connecting",
  jobsById: {},
  shotOverridesById: {},
  exportsByProject: {},
  lastEventAt: null,
};

export type SseAction =
  | { type: "SET_CONNECTION"; status: SseConnectionStatus }
  | { type: "HYDRATE_JOBS"; jobs: JobRead[] }
  | { type: "JOB_UPDATE"; job: JobRead }
  | { type: "SHOT_UPDATE"; shot: ShotUpdateEvent }
  | { type: "EXPORT_COMPLETE"; exportEvent: ExportCompleteEvent }
  | { type: "CLEAR_SHOT_OVERRIDE"; shotId: string };

export function sseReducer(state: SseState, action: SseAction): SseState {
  switch (action.type) {
    case "SET_CONNECTION":
      return {
        ...state,
        connectionStatus: action.status,
      };

    case "HYDRATE_JOBS": {
      const nextJobs: Record<string, JobRead> = { ...state.jobsById };
      for (const job of action.jobs) {
        nextJobs[job.id] = job;
      }
      return {
        ...state,
        jobsById: nextJobs,
      };
    }

    case "JOB_UPDATE":
      return {
        ...state,
        jobsById: {
          ...state.jobsById,
          [action.job.id]: action.job,
        },
        lastEventAt: Date.now(),
      };

    case "SHOT_UPDATE": {
      const prev = state.shotOverridesById[action.shot.shot_id];
      const merged: ShotUpdateEvent = {
        ...prev,
        ...action.shot,
      };
      return {
        ...state,
        shotOverridesById: {
          ...state.shotOverridesById,
          [action.shot.shot_id]: merged,
        },
        lastEventAt: Date.now(),
      };
    }

    case "EXPORT_COMPLETE": {
      const projectId = action.exportEvent.project_id;
      const existing = state.exportsByProject[projectId] ?? [];
      const deduped = existing.filter(
        (item) => item.id !== action.exportEvent.id
      );
      return {
        ...state,
        exportsByProject: {
          ...state.exportsByProject,
          [projectId]: [action.exportEvent, ...deduped],
        },
        lastEventAt: Date.now(),
      };
    }

    case "CLEAR_SHOT_OVERRIDE": {
      const next = { ...state.shotOverridesById };
      delete next[action.shotId];
      return {
        ...state,
        shotOverridesById: next,
      };
    }

    default:
      return state;
  }
}

function compareJobsNewestFirst(a: JobRead, b: JobRead): number {
  if (a.status === "running" && b.status !== "running") return -1;
  if (b.status === "running" && a.status !== "running") return 1;
  return b.created_at.localeCompare(a.created_at);
}

export function selectActiveJobs(state: SseState): JobRead[] {
  return Object.values(state.jobsById)
    .filter((job) => job.status === "queued" || job.status === "running")
    .sort(compareJobsNewestFirst);
}

export function selectRecentJobs(state: SseState, limit = 20): JobRead[] {
  return Object.values(state.jobsById)
    .sort((a, b) => b.created_at.localeCompare(a.created_at))
    .slice(0, limit);
}

export function selectJobsForProject(
  state: SseState,
  projectId: string
): JobRead[] {
  return Object.values(state.jobsById)
    .filter((job) => job.project_id === projectId)
    .sort(compareJobsNewestFirst);
}

export function selectJobForShot(
  state: SseState,
  shotId: string
): JobRead | undefined {
  const matches = Object.values(state.jobsById)
    .filter((job) => job.shot_id === shotId)
    .sort((a, b) => b.created_at.localeCompare(a.created_at));
  return matches[0];
}

export function selectShotOverride(
  state: SseState,
  shotId: string
): ShotUpdateEvent | undefined {
  return state.shotOverridesById[shotId];
}

export function selectExportsForProject(
  state: SseState,
  projectId: string
): ExportCompleteEvent[] {
  return state.exportsByProject[projectId] ?? [];
}

export function selectLatestExportForProject(
  state: SseState,
  projectId: string
): ExportCompleteEvent | undefined {
  return state.exportsByProject[projectId]?.[0];
}
