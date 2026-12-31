"use client";

import React from "react";
import { Clapperboard, Loader2, Square, AlertTriangle } from "lucide-react";
import type { JobRead } from "@/lib/types";

export interface ExportControlsPanelProps {
  selectedCount: number;
  totalDurationSec: number;
  resolution: string;
  onResolutionChange: (resolution: string) => void;
  fps: 24 | 30;
  onFpsChange: (fps: 24 | 30) => void;
  isSubmitting: boolean;
  activeExportJob: JobRead | undefined;
  latestFailedJob: JobRead | undefined;
  exportError: string | null;
  cancellingJobId: string | null;
  onTriggerExport: () => void;
  onCancelJob: (jobId: string) => void;
}

export function ExportControlsPanel({
  selectedCount,
  totalDurationSec,
  resolution,
  onResolutionChange,
  fps,
  onFpsChange,
  isSubmitting,
  activeExportJob,
  latestFailedJob,
  exportError,
  cancellingJobId,
  onTriggerExport,
  onCancelJob,
}: ExportControlsPanelProps) {
  const hasActiveJob = Boolean(activeExportJob);
  const progressPct = activeExportJob
    ? Math.max(0, Math.min(100, Math.round(activeExportJob.progress * 100)))
    : 0;

  return (
    <section
      aria-label="Export Controls"
      className="rounded-2xl border border-slate-800 bg-obsidian-900 p-5 space-y-4"
    >
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-base font-semibold text-white">
            Export Controls
          </h2>
          <p className="mt-1 text-xs text-slate-400">
            Normalize and stitch selected animated clips via FFmpeg into a
            master 1080p MP4 film.
          </p>
        </div>

        <div className="flex flex-wrap items-end gap-3">
          <div>
            <label
              htmlFor="export-resolution"
              className="block text-[11px] font-medium uppercase tracking-wider text-slate-400"
            >
              Resolution
            </label>
            <select
              id="export-resolution"
              value={resolution}
              onChange={(e) => onResolutionChange(e.target.value)}
              disabled={hasActiveJob || isSubmitting}
              className="mt-1 rounded-lg border border-slate-700 bg-obsidian-950 px-3 py-2 text-xs font-medium text-slate-100 focus:border-amber-400 focus:outline-none disabled:opacity-50"
            >
              <option value="1920x1080">1920x1080</option>
            </select>
          </div>

          <div>
            <label
              htmlFor="export-fps"
              className="block text-[11px] font-medium uppercase tracking-wider text-slate-400"
            >
              FPS
            </label>
            <select
              id="export-fps"
              value={String(fps)}
              onChange={(e) =>
                onFpsChange(Number(e.target.value) === 30 ? 30 : 24)
              }
              disabled={hasActiveJob || isSubmitting}
              className="mt-1 rounded-lg border border-slate-700 bg-obsidian-950 px-3 py-2 text-xs font-medium text-slate-100 focus:border-amber-400 focus:outline-none disabled:opacity-50"
            >
              <option value="24">24 fps</option>
              <option value="30">30 fps</option>
            </select>
          </div>

          <button
            type="button"
            onClick={onTriggerExport}
            disabled={selectedCount === 0 || isSubmitting || hasActiveJob}
            className="inline-flex items-center gap-2 rounded-lg bg-amber-500 px-4 py-2 text-sm font-semibold text-obsidian-950 shadow-sm transition hover:bg-amber-400 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {isSubmitting || hasActiveJob ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <Clapperboard className="h-4 w-4" />
            )}
            <span>Export 1080p Film</span>
          </button>
        </div>
      </div>

      {selectedCount === 0 && !hasActiveJob && (
        <p className="text-xs text-slate-400">
          Select at least one animated shot above ({totalDurationSec}s selected)
          to enable export.
        </p>
      )}

      {activeExportJob && (
        <div className="rounded-xl border border-amber-500/30 bg-obsidian-950 p-4 space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-xs font-medium text-amber-200">
              <Loader2 className="h-3.5 w-3.5 animate-spin text-amber-400" />
              <span>
                {activeExportJob.status === "running"
                  ? "Assembling 1080p film..."
                  : "Export job queued..."}
              </span>
              <span className="font-mono text-amber-300">{progressPct}%</span>
            </div>

            <button
              type="button"
              onClick={() => onCancelJob(activeExportJob.id)}
              disabled={cancellingJobId === activeExportJob.id}
              className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-1 text-xs font-medium text-rose-200 transition hover:bg-rose-500/20 disabled:opacity-50"
            >
              <Square className="h-3 w-3 fill-current" />
              <span>
                {cancellingJobId === activeExportJob.id
                  ? "Cancelling..."
                  : "Cancel Job"}
              </span>
            </button>
          </div>

          <div
            role="progressbar"
            aria-label="Export progress"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={progressPct}
            className="h-2 w-full overflow-hidden rounded-full bg-obsidian-800"
          >
            <div
              className={`h-full transition-all duration-300 ${
                activeExportJob.status === "running"
                  ? "bg-amber-400"
                  : "bg-slate-600"
              }`}
              style={{ width: `${Math.max(4, progressPct)}%` }}
            />
          </div>
        </div>
      )}

      {(exportError || (!hasActiveJob && latestFailedJob?.error_message)) && (
        <div
          role="alert"
          className="flex items-start gap-2 rounded-xl border border-rose-500/30 bg-rose-500/10 px-3.5 py-2.5 text-xs text-rose-200"
        >
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
          <span>
            {exportError ||
              latestFailedJob?.error_message ||
              "Export job failed."}
          </span>
        </div>
      )}
    </section>
  );
}
