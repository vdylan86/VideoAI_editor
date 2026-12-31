"use client";

import React, { useCallback, useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, RefreshCw, XCircle } from "lucide-react";
import { fetchHealth } from "@/lib/api";
import type { HealthResponse } from "@/lib/types";

interface HealthStatusBannerProps {
  pollIntervalMs?: number;
}

type HealthState =
  | { kind: "loading" }
  | { kind: "ready"; data: HealthResponse }
  | { kind: "offline"; error: string };

function DependencyBadge({
  label,
  ok,
  loading,
}: {
  label: string;
  ok: boolean;
  loading?: boolean;
}) {
  const tone = loading
    ? "border-slate-700/80 bg-slate-900/70 text-slate-400"
    : ok
      ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
      : "border-rose-500/40 bg-rose-500/10 text-rose-300";

  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium ${tone}`}
    >
      {loading ? (
        <span className="h-2 w-2 rounded-full bg-slate-500 animate-pulse" />
      ) : ok ? (
        <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />
      ) : (
        <XCircle className="h-3.5 w-3.5 text-rose-400" />
      )}
      <span>{label}</span>
    </span>
  );
}

export function HealthStatusBanner({
  pollIntervalMs = 15000,
}: HealthStatusBannerProps) {
  const [state, setState] = useState<HealthState>({ kind: "loading" });

  const loadHealth = useCallback(async (signal?: AbortSignal) => {
    try {
      const data = await fetchHealth(signal);
      if (!signal?.aborted) {
        setState({ kind: "ready", data });
      }
    } catch (err) {
      if (signal?.aborted) return;
      const message =
        err instanceof Error ? err.message : "Backend API unreachable";
      setState({ kind: "offline", error: message });
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void loadHealth(controller.signal);

    if (pollIntervalMs <= 0) {
      return () => controller.abort();
    }

    const timer = window.setInterval(() => {
      void loadHealth(controller.signal);
    }, pollIntervalMs);

    return () => {
      controller.abort();
      window.clearInterval(timer);
    };
  }, [loadHealth, pollIntervalMs]);

  const isLoading = state.kind === "loading";
  const isOffline = state.kind === "offline";
  const data = state.kind === "ready" ? state.data : null;

  const degradedDeps: string[] = [];
  if (data) {
    if (!data.sqlite) degradedDeps.push("SQLite");
    if (!data.comfyui) degradedDeps.push("ComfyUI");
    if (!data.ffmpeg) degradedDeps.push("FFmpeg");
  }

  const showWarning =
    isOffline || (data !== null && (data.status !== "ok" || degradedDeps.length > 0));

  return (
    <div className="border-b border-slate-800/80 bg-obsidian-900/80 backdrop-blur">
      <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-2 px-4 py-2 sm:px-6">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            System
          </span>
          <DependencyBadge label="API" ok={!isOffline && !isLoading} loading={isLoading} />
          <DependencyBadge
            label="SQLite"
            ok={Boolean(data?.sqlite)}
            loading={isLoading}
          />
          <DependencyBadge
            label="ComfyUI"
            ok={Boolean(data?.comfyui)}
            loading={isLoading}
          />
          <DependencyBadge
            label="FFmpeg"
            ok={Boolean(data?.ffmpeg)}
            loading={isLoading}
          />
        </div>

        <button
          type="button"
          onClick={() => void loadHealth()}
          className="inline-flex items-center gap-1.5 rounded-md border border-slate-700/80 bg-obsidian-850 px-2.5 py-1 text-xs text-slate-300 transition hover:border-slate-600 hover:text-white"
          title="Refresh backend health"
        >
          <RefreshCw className="h-3 w-3" />
          <span>Check</span>
        </button>
      </div>

      {showWarning && (
        <div
          role="alert"
          className="border-t border-amber-500/30 bg-amber-500/10 px-4 py-2 text-xs text-amber-200 sm:px-6"
        >
          <div className="mx-auto flex max-w-7xl items-center gap-2">
            <AlertTriangle className="h-4 w-4 shrink-0 text-amber-400" />
            {isOffline ? (
              <span>
                Backend API is offline or unreachable ({state.error}). Start the
                FastAPI server on port 8000 to generate shots and exports.
              </span>
            ) : (
              <span>
                Studio running in degraded mode:{" "}
                {degradedDeps.length > 0
                  ? `${degradedDeps.join(", ")} offline or unavailable.`
                  : "one or more local dependencies reported degraded status."}
              </span>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
