/* eslint-disable @next/next/no-img-element */
"use client";

import React from "react";
import Link from "next/link";
import {
  AlertCircle,
  Camera,
  CheckSquare,
  Clock,
  Film,
  Square,
} from "lucide-react";
import { mediaUrl } from "@/lib/api";
import { CAMERA_PRESETS, type CameraPreset, type ShotRead, type ShotStatus } from "@/lib/types";

export function isShotSelectable(shot: ShotRead): boolean {
  return shot.status === "animated" && Boolean(shot.base_clip_path);
}

function getCameraPresetLabel(preset: CameraPreset): string {
  const match = CAMERA_PRESETS.find((item) => item.id === preset);
  return match ? match.label : preset;
}

const STATUS_BADGE: Record<ShotStatus, { label: string; className: string }> = {
  draft: {
    label: "Draft",
    className: "border-slate-700 bg-slate-800/80 text-slate-300",
  },
  keyframe_pending: {
    label: "Keyframe Pending",
    className: "border-amber-500/40 bg-amber-500/15 text-amber-300",
  },
  keyframe_ready: {
    label: "Keyframe Ready",
    className: "border-sky-500/40 bg-sky-500/15 text-sky-300",
  },
  keyframe_approved: {
    label: "Keyframe Approved",
    className: "border-indigo-500/40 bg-indigo-500/15 text-indigo-300",
  },
  animating: {
    label: "Animating",
    className: "border-amber-500/40 bg-amber-500/15 text-amber-300",
  },
  animated: {
    label: "Animated",
    className: "border-emerald-500/40 bg-emerald-500/15 text-emerald-300",
  },
  failed: {
    label: "Failed",
    className: "border-rose-500/40 bg-rose-500/15 text-rose-300",
  },
};

export interface TimelineShotStripProps {
  projectId: string;
  shots: ShotRead[];
  selectedShotIds: string[];
  onToggleShot: (shotId: string) => void;
  onSelectAllAnimated: () => void;
  onClearSelection: () => void;
}

export function TimelineShotStrip({
  projectId,
  shots,
  selectedShotIds,
  onToggleShot,
  onSelectAllAnimated,
  onClearSelection,
}: TimelineShotStripProps) {
  const selectedSet = new Set(selectedShotIds);
  const animatedShots = shots.filter(isShotSelectable);
  const selectedShots = shots.filter(
    (shot) => isShotSelectable(shot) && selectedSet.has(shot.id)
  );
  const totalSelectedDuration = selectedShots.reduce(
    (sum, shot) => sum + shot.duration_sec,
    0
  );

  return (
    <section
      aria-label="Sequence Timeline"
      className="rounded-2xl border border-slate-800 bg-obsidian-900 p-5"
    >
      <div className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-800 pb-4">
        <div>
          <h2 className="text-base font-semibold text-white">
            Sequence Timeline
          </h2>
          <p className="mt-1 text-xs text-slate-400">
            Select animated shots in sequence order to assemble into the final
            export.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-3 rounded-lg border border-slate-800 bg-obsidian-950 px-3 py-1.5 text-xs">
            <span className="font-medium text-slate-200">
              {selectedShots.length}{" "}
              {selectedShots.length === 1 ? "shot" : "shots"} selected
            </span>
            <span className="text-slate-600">·</span>
            <span className="inline-flex items-center gap-1 font-medium text-amber-300">
              <Clock className="h-3.5 w-3.5" />
              <span>{totalSelectedDuration}s total runtime</span>
            </span>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={onSelectAllAnimated}
              disabled={animatedShots.length === 0}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-obsidian-850 px-3 py-1.5 text-xs font-medium text-slate-200 transition hover:border-slate-600 hover:bg-obsidian-800 disabled:cursor-not-allowed disabled:opacity-40"
            >
              <CheckSquare className="h-3.5 w-3.5 text-amber-400" />
              <span>Select All Animated</span>
            </button>

            <button
              type="button"
              onClick={onClearSelection}
              disabled={selectedShots.length === 0}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-obsidian-850 px-3 py-1.5 text-xs font-medium text-slate-300 transition hover:border-slate-600 hover:bg-obsidian-800 disabled:cursor-not-allowed disabled:opacity-40"
            >
              <Square className="h-3.5 w-3.5 text-slate-400" />
              <span>Clear</span>
            </button>
          </div>
        </div>
      </div>

      {shots.length === 0 ? (
        <div className="mt-5 rounded-xl border border-dashed border-slate-800 bg-obsidian-950/60 px-6 py-12 text-center">
          <Film className="mx-auto h-8 w-8 text-slate-600" />
          <p className="mt-3 text-sm font-medium text-slate-200">
            No shots in this project yet
          </p>
          <p className="mt-1 text-xs text-slate-400">
            Create and animate shots in the Storyboard before assembling a
            timeline export.
          </p>
          <Link
            href={`/projects/${projectId}`}
            className="mt-4 inline-flex items-center rounded-lg bg-amber-500 px-3.5 py-1.5 text-xs font-semibold text-obsidian-950 hover:bg-amber-400"
          >
            Go to Storyboard
          </Link>
        </div>
      ) : (
        <div className="mt-5 grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
          {shots.map((shot, idx) => {
            const selectable = isShotSelectable(shot);
            const checked = selectable && selectedSet.has(shot.id);
            const badge = STATUS_BADGE[shot.status];
            const thumbUrl = mediaUrl(shot.start_frame_path);

            return (
              <div
                key={shot.id}
                data-testid="timeline-shot-card"
                className={`flex flex-col overflow-hidden rounded-xl border transition ${
                  !selectable
                    ? "border-slate-800/80 bg-obsidian-950/60 opacity-65"
                    : checked
                      ? "border-amber-500/60 bg-obsidian-850 shadow-sm"
                      : "border-slate-800 bg-obsidian-950 hover:border-slate-700"
                }`}
              >
                <div className="flex items-center justify-between gap-2 border-b border-slate-800/80 px-3 py-2">
                  <div className="flex items-center gap-2">
                    <span className="rounded bg-obsidian-800 px-1.5 py-0.5 text-[11px] font-semibold text-slate-200">
                      #{idx + 1}
                    </span>
                    <span
                      className={`rounded-full border px-2 py-0.5 text-[10px] font-medium ${badge.className}`}
                    >
                      {badge.label}
                    </span>
                  </div>

                  <label className="inline-flex cursor-pointer items-center gap-1.5 text-xs text-slate-300">
                    <input
                      type="checkbox"
                      checked={checked}
                      disabled={!selectable}
                      onChange={() => onToggleShot(shot.id)}
                      aria-label={`Include shot ${idx + 1}`}
                      className="h-4 w-4 rounded border-slate-600 bg-obsidian-950 text-amber-500 focus:ring-amber-400 disabled:cursor-not-allowed disabled:opacity-50"
                    />
                  </label>
                </div>

                <div className="relative aspect-video w-full bg-obsidian-950">
                  {thumbUrl ? (
                    <img
                      src={thumbUrl}
                      alt={`Shot ${idx + 1} start keyframe`}
                      className="h-full w-full object-cover"
                    />
                  ) : (
                    <div className="flex h-full w-full flex-col items-center justify-center gap-1 text-slate-600">
                      <Film className="h-6 w-6" />
                      <span className="text-[11px]">No keyframe</span>
                    </div>
                  )}

                  {!selectable && (
                    <div className="absolute inset-x-2 bottom-2 inline-flex items-center gap-1 rounded-md border border-slate-700/80 bg-obsidian-950/90 px-2 py-1 text-[11px] text-slate-300">
                      <AlertCircle className="h-3 w-3 text-slate-400" />
                      <span>Unavailable (not animated)</span>
                    </div>
                  )}
                </div>

                <div className="flex flex-1 flex-col justify-between gap-2 p-3">
                  <p className="line-clamp-2 text-xs text-slate-200">
                    {shot.prompt}
                  </p>

                  <div className="flex items-center justify-between border-t border-slate-800/70 pt-2 text-[11px] text-slate-400">
                    <span className="inline-flex items-center gap-1">
                      <Camera className="h-3 w-3 text-slate-500" />
                      <span>{getCameraPresetLabel(shot.camera_preset)}</span>
                    </span>
                    <span className="font-mono text-slate-300">
                      {shot.duration_sec}s
                    </span>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}
