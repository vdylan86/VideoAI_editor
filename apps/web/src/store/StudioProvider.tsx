"use client";

import React, { createContext, useCallback, useContext, useEffect, useMemo, useReducer } from "react";
import { API_BASE_URL, cancelJob as apiCancelJob, listJobs } from "@/lib/api";
import type { ExportCompleteEvent, JobRead, ShotUpdateEvent, SseConnectionStatus } from "@/lib/types";
import { initialSseState, selectActiveJobs, selectRecentJobs, sseReducer, type SseState } from "./sse";

export interface StudioContextValue {
  state: SseState;
  connectionStatus: SseConnectionStatus;
  activeJobs: JobRead[];
  recentJobs: JobRead[];
  cancelJob: (jobId: string) => Promise<JobRead>;
  refreshJobs: () => Promise<void>;
  clearShotOverride: (shotId: string) => void;
}

const StudioContext = createContext<StudioContextValue | null>(null);

function parseEventData<T>(event: Event): T | null {
  const raw = "data" in event ? (event as MessageEvent<string>).data : "";
  if (!raw) return null;
  try { return JSON.parse(raw) as T; } catch { return null; }
}

export function StudioProvider({ children }: { children: React.ReactNode }) {
  const [state, dispatch] = useReducer(sseReducer, initialSseState);

  const refreshJobs = useCallback(async () => {
    try { dispatch({ type: "HYDRATE_JOBS", jobs: await listJobs({ limit: 50 }) }); } catch { /* surfaced via HealthStatusBanner */ }
  }, []);

  useEffect(() => { void refreshJobs(); }, [refreshJobs]);

  useEffect(() => {
    if (typeof EventSource === "undefined") {
      dispatch({ type: "SET_CONNECTION", status: "closed" });
      return;
    }
    dispatch({ type: "SET_CONNECTION", status: "connecting" });
    const source = new EventSource(`${API_BASE_URL}/api/jobs/stream`);
    source.onopen = () => dispatch({ type: "SET_CONNECTION", status: "open" });
    source.onerror = () => dispatch({ type: "SET_CONNECTION", status: "error" });

    const handlers: Array<[string, (ev: Event) => void]> = [
      ["job_update", (ev) => { const d = parseEventData<JobRead>(ev); if (d) dispatch({ type: "JOB_UPDATE", job: d }); }],
      ["shot_update", (ev) => { const d = parseEventData<ShotUpdateEvent>(ev); if (d) dispatch({ type: "SHOT_UPDATE", shot: d }); }],
      ["export_complete", (ev) => { const d = parseEventData<ExportCompleteEvent>(ev); if (d) dispatch({ type: "EXPORT_COMPLETE", exportEvent: d }); }],
    ];
    handlers.forEach(([type, fn]) => source.addEventListener(type, fn));
    return () => {
      handlers.forEach(([type, fn]) => source.removeEventListener(type, fn));
      source.close();
      dispatch({ type: "SET_CONNECTION", status: "closed" });
    };
  }, []);

  const cancelJob = useCallback(async (jobId: string) => {
    const updated = await apiCancelJob(jobId);
    dispatch({ type: "JOB_UPDATE", job: updated });
    return updated;
  }, []);

  const clearShotOverride = useCallback((shotId: string) => dispatch({ type: "CLEAR_SHOT_OVERRIDE", shotId }), []);
  const activeJobs = useMemo(() => selectActiveJobs(state), [state]);
  const recentJobs = useMemo(() => selectRecentJobs(state, 20), [state]);
  const value = useMemo<StudioContextValue>(
    () => ({ state, connectionStatus: state.connectionStatus, activeJobs, recentJobs, cancelJob, refreshJobs, clearShotOverride }),
    [state, activeJobs, recentJobs, cancelJob, refreshJobs, clearShotOverride]
  );

  return <StudioContext.Provider value={value}>{children}</StudioContext.Provider>;
}

export function useStudio(): StudioContextValue {
  const ctx = useContext(StudioContext);
  if (!ctx) throw new Error("useStudio must be used inside a StudioProvider");
  return ctx;
}
