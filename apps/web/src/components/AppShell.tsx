"use client";

import React, { useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Activity,
  Clapperboard,
  Film,
  FolderKanban,
  Loader2,
  MapPin,
  Square,
  Users,
  X,
} from "lucide-react";
import { useStudio } from "@/store/StudioProvider";
import type { JobStage, JobStatus } from "@/lib/types";
import { HealthStatusBanner } from "./HealthStatusBanner";

const NAV_ITEMS = [
  { href: "/", label: "Projects", icon: FolderKanban },
  { href: "/characters", label: "Characters", icon: Users },
  { href: "/locations", label: "Locations", icon: MapPin },
] as const;

const STAGE_LABELS: Record<JobStage, string> = {
  stage1_keyframe: "Stage 1 · Keyframe",
  stage2_animate: "Stage 2 · Animate",
  stage3_export: "Stage 3 · Export",
};

const STATUS_TONE: Record<JobStatus, string> = {
  queued: "bg-slate-700/70 text-slate-200 border-slate-600",
  running: "bg-amber-500/20 text-amber-300 border-amber-500/40",
  completed: "bg-emerald-500/15 text-emerald-300 border-emerald-500/30",
  failed: "bg-rose-500/15 text-rose-300 border-rose-500/30",
  cancelled: "bg-slate-800 text-slate-400 border-slate-700",
};

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const { activeJobs, recentJobs, connectionStatus, cancelJob } = useStudio();
  const [queueOpen, setQueueOpen] = useState(false);
  const [cancellingId, setCancellingId] = useState<string | null>(null);
  const [cancelError, setCancelError] = useState<string | null>(null);

  const handleCancel = async (jobId: string) => {
    setCancelError(null);
    setCancellingId(jobId);
    try {
      await cancelJob(jobId);
    } catch (err) {
      setCancelError(
        err instanceof Error ? err.message : "Failed to cancel job"
      );
    } finally {
      setCancellingId(null);
    }
  };

  const sseDotColor =
    connectionStatus === "open"
      ? "bg-emerald-400"
      : connectionStatus === "connecting"
        ? "bg-amber-400 animate-pulse"
        : "bg-rose-400";

  return (
    <div className="min-h-screen bg-obsidian-950 text-slate-100 flex flex-col">
      <header className="sticky top-0 z-30 border-b border-slate-800 bg-obsidian-900/95 backdrop-blur">
        <div className="mx-auto flex h-14 max-w-7xl items-center justify-between gap-4 px-4 sm:px-6">
          <div className="flex items-center gap-6">
            <Link
              href="/"
              className="flex items-center gap-2.5 text-sm font-semibold tracking-tight text-white"
            >
              <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-gradient-to-br from-amber-400 to-orange-600 text-obsidian-950 shadow-sm">
                <Clapperboard className="h-4 w-4" />
              </span>
              <span className="hidden sm:inline">Higgs Studio</span>
            </Link>

            <nav aria-label="Primary" className="flex items-center gap-1">
              {NAV_ITEMS.map((item) => {
                const Icon = item.icon;
                const active =
                  item.href === "/"
                    ? pathname === "/" || pathname.startsWith("/projects")
                    : pathname.startsWith(item.href);

                return (
                  <Link
                    key={item.href}
                    href={item.href}
                    className={`inline-flex items-center gap-2 rounded-lg px-3 py-1.5 text-sm font-medium transition ${
                      active
                        ? "bg-obsidian-800 text-white border border-slate-700"
                        : "text-slate-400 hover:bg-obsidian-850 hover:text-slate-200 border border-transparent"
                    }`}
                  >
                    <Icon className="h-4 w-4" />
                    <span>{item.label}</span>
                  </Link>
                );
              })}
            </nav>
          </div>

          <div className="flex items-center gap-3">
            <div
              className="hidden md:inline-flex items-center gap-1.5 rounded-full border border-slate-800 bg-obsidian-850 px-2.5 py-1 text-xs text-slate-300"
              title={`SSE stream status: ${connectionStatus}`}
            >
              <span className={`h-2 w-2 rounded-full ${sseDotColor}`} />
              <span>Live</span>
            </div>

            <button
              type="button"
              onClick={() => setQueueOpen((prev) => !prev)}
              className={`inline-flex items-center gap-2 rounded-lg border px-3 py-1.5 text-xs font-medium transition ${
                activeJobs.length > 0
                  ? "border-amber-500/40 bg-amber-500/15 text-amber-200 hover:bg-amber-500/25"
                  : "border-slate-700 bg-obsidian-850 text-slate-300 hover:border-slate-600 hover:text-white"
              }`}
            >
              {activeJobs.length > 0 ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin text-amber-400" />
              ) : (
                <Activity className="h-3.5 w-3.5 text-slate-400" />
              )}
              <span>GPU Queue</span>
              <span className="rounded-full bg-obsidian-950/80 px-1.5 py-0.5 text-[11px] font-semibold">
                {activeJobs.length}
              </span>
            </button>
          </div>
        </div>
      </header>

      <HealthStatusBanner />

      <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 sm:px-6">
        {children}
      </main>

      {queueOpen && (
        <div
          className="fixed inset-0 z-40 flex justify-end bg-black/60 backdrop-blur-xs"
          onClick={() => setQueueOpen(false)}
        >
          <aside
            aria-label="GPU Job Queue"
            className="flex h-full w-full max-w-md flex-col border-l border-slate-800 bg-obsidian-900 shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between border-b border-slate-800 px-4 py-3">
              <div className="flex items-center gap-2">
                <Film className="h-4 w-4 text-amber-400" />
                <h2 className="text-sm font-semibold text-white">
                  GPU Job Queue
                </h2>
                <span className="rounded-full bg-obsidian-800 px-2 py-0.5 text-xs text-slate-300">
                  {activeJobs.length} active
                </span>
              </div>
              <button
                type="button"
                onClick={() => setQueueOpen(false)}
                className="rounded-md p-1 text-slate-400 hover:bg-obsidian-800 hover:text-white"
                aria-label="Close GPU queue"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {cancelError && (
              <div className="border-b border-rose-500/30 bg-rose-500/10 px-4 py-2 text-xs text-rose-300">
                {cancelError}
              </div>
            )}

            <div className="flex-1 overflow-y-auto p-4 space-y-3">
              {recentJobs.length === 0 ? (
                <div className="rounded-xl border border-dashed border-slate-800 bg-obsidian-950/60 p-8 text-center">
                  <Activity className="mx-auto h-6 w-6 text-slate-600" />
                  <p className="mt-2 text-sm font-medium text-slate-300">
                    No GPU jobs recorded yet
                  </p>
                  <p className="mt-1 text-xs text-slate-500">
                    Keyframe renders, Wan 2.2 animations, and FFmpeg exports
                    will stream here in real time.
                  </p>
                </div>
              ) : (
                recentJobs.map((job) => {
                  const pct = Math.max(
                    0,
                    Math.min(100, Math.round(job.progress * 100))
                  );
                  const canCancel =
                    job.status === "queued" || job.status === "running";

                  return (
                    <div
                      key={job.id}
                      className="rounded-xl border border-slate-800 bg-obsidian-850 p-3 space-y-2"
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div>
                          <div className="text-xs font-semibold text-slate-200">
                            {STAGE_LABELS[job.stage]}
                          </div>
                          <div className="mt-0.5 text-[11px] font-mono text-slate-500">
                            job:{job.id.slice(0, 8)}
                            {job.shot_id ? ` · shot:${job.shot_id.slice(0, 8)}` : ""}
                          </div>
                        </div>

                        <div className="flex items-center gap-2">
                          <span
                            className={`rounded-full border px-2 py-0.5 text-[11px] font-medium capitalize ${STATUS_TONE[job.status]}`}
                          >
                            {job.status}
                          </span>
                          {canCancel && (
                            <button
                              type="button"
                              disabled={cancellingId === job.id}
                              onClick={() => void handleCancel(job.id)}
                              className="inline-flex items-center gap-1 rounded-md border border-rose-500/40 bg-rose-500/10 px-2 py-0.5 text-[11px] font-medium text-rose-200 transition hover:bg-rose-500/20 disabled:opacity-50"
                            >
                              <Square className="h-2.5 w-2.5 fill-current" />
                              <span>
                                {cancellingId === job.id ? "..." : "Cancel"}
                              </span>
                            </button>
                          )}
                        </div>
                      </div>

                      {(job.status === "running" || job.status === "queued") && (
                        <div className="space-y-1">
                          <div className="h-1.5 w-full overflow-hidden rounded-full bg-obsidian-950">
                            <div
                              className={`h-full transition-all duration-300 ${
                                job.status === "running"
                                  ? "bg-amber-400"
                                  : "bg-slate-600"
                              }`}
                              style={{ width: `${Math.max(4, pct)}%` }}
                            />
                          </div>
                          <div className="flex justify-between text-[11px] text-slate-400">
                            <span>
                              {job.status === "running" ? "Processing" : "Queued"}
                            </span>
                            <span>{pct}%</span>
                          </div>
                        </div>
                      )}

                      {job.error_message && (
                        <p className="rounded-md border border-rose-500/30 bg-rose-500/10 px-2.5 py-1.5 text-[11px] text-rose-200">
                          {job.error_message}
                        </p>
                      )}
                    </div>
                  );
                })
              )}
            </div>
          </aside>
        </div>
      )}
    </div>
  );
}
