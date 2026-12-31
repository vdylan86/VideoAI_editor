import type { ExportCompleteEvent, JobRead, ShotUpdateEvent, SseConnectionStatus } from "@/lib/types";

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
      return { ...state, connectionStatus: action.status };
    case "HYDRATE_JOBS": {
      const jobsById = { ...state.jobsById };
      for (const job of action.jobs) jobsById[job.id] = job;
      return { ...state, jobsById };
    }
    case "JOB_UPDATE":
      return { ...state, jobsById: { ...state.jobsById, [action.job.id]: action.job }, lastEventAt: Date.now() };
    case "SHOT_UPDATE":
      return {
        ...state,
        shotOverridesById: {
          ...state.shotOverridesById,
          [action.shot.shot_id]: { ...state.shotOverridesById[action.shot.shot_id], ...action.shot },
        },
        lastEventAt: Date.now(),
      };
    case "EXPORT_COMPLETE": {
      const pid = action.exportEvent.project_id;
      const existing = state.exportsByProject[pid] ?? [];
      return {
        ...state,
        exportsByProject: {
          ...state.exportsByProject,
          [pid]: [action.exportEvent, ...existing.filter((item) => item.id !== action.exportEvent.id)],
        },
        lastEventAt: Date.now(),
      };
    }
    case "CLEAR_SHOT_OVERRIDE": {
      const shotOverridesById = { ...state.shotOverridesById };
      delete shotOverridesById[action.shotId];
      return { ...state, shotOverridesById };
    }
    default:
      return state;
  }
}

const compareJobsNewestFirst = (a: JobRead, b: JobRead) =>
  a.status === "running" && b.status !== "running" ? -1
    : b.status === "running" && a.status !== "running" ? 1
      : b.created_at.localeCompare(a.created_at);

export const selectActiveJobs = (state: SseState) =>
  Object.values(state.jobsById).filter((j) => j.status === "queued" || j.status === "running").sort(compareJobsNewestFirst);

export const selectRecentJobs = (state: SseState, limit = 20) =>
  Object.values(state.jobsById).sort((a, b) => b.created_at.localeCompare(a.created_at)).slice(0, limit);

export const selectJobsForProject = (state: SseState, projectId: string) =>
  Object.values(state.jobsById).filter((j) => j.project_id === projectId).sort(compareJobsNewestFirst);

export const selectJobForShot = (state: SseState, shotId: string) =>
  Object.values(state.jobsById).filter((j) => j.shot_id === shotId).sort((a, b) => b.created_at.localeCompare(a.created_at))[0];

export const selectShotOverride = (state: SseState, shotId: string) => state.shotOverridesById[shotId];
export const selectExportsForProject = (state: SseState, projectId: string) => state.exportsByProject[projectId] ?? [];
export const selectLatestExportForProject = (state: SseState, projectId: string) => state.exportsByProject[projectId]?.[0];
