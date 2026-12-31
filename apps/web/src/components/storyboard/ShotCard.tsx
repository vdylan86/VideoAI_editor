"use client";

import React, { useEffect, useState } from "react";
import {
  ArrowDown,
  ArrowUp,
  CheckCircle2,
  Copy,
  Film,
  Image as ImageIcon,
  Loader2,
  Save,
  Sparkles,
  Square,
  Trash2,
} from "lucide-react";
import { mediaUrl } from "@/lib/api";
import {
  CAMERA_PRESETS,
  type AnimateShotRequest,
  type CameraPreset,
  type CharacterRead,
  type GenerateKeyframeRequest,
  type JobRead,
  type LocationRead,
  type ShotRead,
  type ShotUpdate,
} from "@/lib/types";
import {
  ANIMATE_RESOLUTIONS,
  SHOT_STATUS_META,
  canAnimateShot,
  canGenerateKeyframe,
  isShotProcessing,
} from "./shotHelpers";

interface ShotCardProps {
  shot: ShotRead;
  index: number;
  totalShots: number;
  characters: CharacterRead[];
  locations: LocationRead[];
  latestJob?: JobRead;
  reordering: boolean;
  onSave: (shotId: string, payload: ShotUpdate) => Promise<void>;
  onDelete: (shotId: string) => Promise<void>;
  onDuplicate: (shot: ShotRead) => Promise<void>;
  onMove: (index: number, direction: -1 | 1) => Promise<void>;
  onGenerateKeyframe: (
    shotId: string,
    payload: GenerateKeyframeRequest
  ) => Promise<void>;
  onApproveKeyframe: (shotId: string) => Promise<void>;
  onAnimate: (shotId: string, payload: AnimateShotRequest) => Promise<void>;
  onCancelJob: (jobId: string) => Promise<void>;
}

export function ShotCard({
  shot,
  index,
  totalShots,
  characters,
  locations,
  latestJob,
  reordering,
  onSave,
  onDelete,
  onDuplicate,
  onMove,
  onGenerateKeyframe,
  onApproveKeyframe,
  onAnimate,
  onCancelJob,
}: ShotCardProps) {
  const [prompt, setPrompt] = useState(shot.prompt);
  const [negativePrompt, setNegativePrompt] = useState(shot.negative_prompt);
  const [characterId, setCharacterId] = useState(shot.character_id ?? "");
  const [locationId, setLocationId] = useState(shot.location_id ?? "");
  const [cameraPreset, setCameraPreset] = useState<CameraPreset>(
    shot.camera_preset
  );
  const [durationSec, setDurationSec] = useState<3 | 5>(
    shot.duration_sec === 5 ? 5 : 3
  );
  const [seedInput, setSeedInput] = useState(
    shot.seed !== null && shot.seed !== undefined ? String(shot.seed) : ""
  );

  const [includeEndFrame, setIncludeEndFrame] = useState(false);
  const [endFramePrompt, setEndFramePrompt] = useState("");
  const [endFrameSeedInput, setEndFrameSeedInput] = useState("");

  const [resolutionId, setResolutionId] = useState<"640x360" | "832x480">(
    "640x360"
  );

  const [saving, setSaving] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [duplicating, setDuplicating] = useState(false);
  const [generatingKeyframe, setGeneratingKeyframe] = useState(false);
  const [approving, setApproving] = useState(false);
  const [animating, setAnimating] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  useEffect(() => {
    setPrompt(shot.prompt);
    setNegativePrompt(shot.negative_prompt);
    setCharacterId(shot.character_id ?? "");
    setLocationId(shot.location_id ?? "");
    setCameraPreset(shot.camera_preset);
    setDurationSec(shot.duration_sec === 5 ? 5 : 3);
    setSeedInput(
      shot.seed !== null && shot.seed !== undefined ? String(shot.seed) : ""
    );
  }, [
    shot.id,
    shot.prompt,
    shot.negative_prompt,
    shot.character_id,
    shot.location_id,
    shot.camera_preset,
    shot.duration_sec,
    shot.seed,
  ]);

  const normalizedSeedInput = seedInput.trim();
  const currentSeedString =
    shot.seed !== null && shot.seed !== undefined ? String(shot.seed) : "";

  const isDirty =
    prompt !== shot.prompt ||
    negativePrompt !== shot.negative_prompt ||
    characterId !== (shot.character_id ?? "") ||
    locationId !== (shot.location_id ?? "") ||
    cameraPreset !== shot.camera_preset ||
    durationSec !== (shot.duration_sec === 5 ? 5 : 3) ||
    normalizedSeedInput !== currentSeedString;

  const statusMeta = SHOT_STATUS_META[shot.status];
  const isApproved =
    shot.status === "keyframe_approved" || shot.status === "animated";
  const activeJob =
    latestJob && (latestJob.status === "queued" || latestJob.status === "running")
      ? latestJob
      : undefined;
  const showProgress = Boolean(activeJob) || isShotProcessing(shot.status);
  const progressPct = activeJob
    ? Math.max(0, Math.min(100, Math.round(activeJob.progress * 100)))
    : 0;

  const selectedResolution =
    ANIMATE_RESOLUTIONS.find((res) => res.id === resolutionId) ??
    ANIMATE_RESOLUTIONS[0];

  const handleSave = async () => {
    const trimmedPrompt = prompt.trim();
    if (!trimmedPrompt) {
      setActionError("Prompt cannot be empty.");
      return;
    }

    let parsedSeed: number | null = null;
    if (normalizedSeedInput !== "") {
      const n = Number(normalizedSeedInput);
      if (!Number.isInteger(n)) {
        setActionError("Seed must be an integer.");
        return;
      }
      parsedSeed = n;
    }

    setSaving(true);
    setActionError(null);
    try {
      await onSave(shot.id, {
        prompt: trimmedPrompt,
        negative_prompt: negativePrompt.trim(),
        character_id: characterId || null,
        location_id: locationId || null,
        camera_preset: cameraPreset,
        duration_sec: durationSec,
        seed: parsedSeed,
      });
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : "Failed to save shot"
      );
    } finally {
      setSaving(false);
    }
  };

  const handleGenerateKeyframeClick = async () => {
    let parsedEndSeed: number | null = null;
    if (includeEndFrame && endFrameSeedInput.trim() !== "") {
      const n = Number(endFrameSeedInput.trim());
      if (!Number.isInteger(n)) {
        setActionError("End frame seed must be an integer.");
        return;
      }
      parsedEndSeed = n;
    }

    setGeneratingKeyframe(true);
    setActionError(null);
    try {
      await onGenerateKeyframe(
        shot.id,
        includeEndFrame
          ? {
              include_end_frame: true,
              end_frame_prompt: endFramePrompt.trim() || null,
              end_frame_seed: parsedEndSeed,
            }
          : { include_end_frame: false }
      );
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : "Failed to generate keyframe"
      );
    } finally {
      setGeneratingKeyframe(false);
    }
  };

  const handleApproveClick = async () => {
    setApproving(true);
    setActionError(null);
    try {
      await onApproveKeyframe(shot.id);
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : "Failed to approve keyframe"
      );
    } finally {
      setApproving(false);
    }
  };

  const handleAnimateClick = async () => {
    setAnimating(true);
    setActionError(null);
    try {
      await onAnimate(shot.id, {
        width: selectedResolution.width,
        height: selectedResolution.height,
      });
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : "Failed to animate shot"
      );
    } finally {
      setAnimating(false);
    }
  };

  const handleCancelClick = async () => {
    if (!activeJob) return;
    setCancelling(true);
    setActionError(null);
    try {
      await onCancelJob(activeJob.id);
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : "Failed to cancel job"
      );
    } finally {
      setCancelling(false);
    }
  };

  const handleDeleteClick = async () => {
    setDeleting(true);
    setActionError(null);
    try {
      await onDelete(shot.id);
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : "Failed to delete shot"
      );
      setDeleting(false);
    }
  };

  const handleDuplicateClick = async () => {
    setDuplicating(true);
    setActionError(null);
    try {
      await onDuplicate(shot);
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : "Failed to duplicate shot"
      );
    } finally {
      setDuplicating(false);
    }
  };

  const startFrameUrl = mediaUrl(shot.start_frame_path);
  const endFrameUrl = mediaUrl(shot.end_frame_path);
  const baseClipUrl = mediaUrl(shot.base_clip_path);

  return (
    <article
      aria-label={`Shot ${index + 1}`}
      className="rounded-2xl border border-slate-800 bg-obsidian-900 p-5 shadow-lg space-y-5"
    >
      {/* Card Header */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800/80 pb-4">
        <div className="flex flex-wrap items-center gap-2.5">
          <span className="inline-flex h-7 items-center rounded-lg bg-obsidian-800 px-2.5 text-xs font-semibold text-white">
            Shot {index + 1}
          </span>
          <span className="font-mono text-[11px] text-slate-500">
            #{shot.order_index} · {shot.id.slice(0, 8)}
          </span>
          <span
            className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium ${statusMeta.tone}`}
          >
            {statusMeta.label}
          </span>
          {isApproved && shot.status !== "keyframe_approved" && (
            <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-0.5 text-xs font-medium text-emerald-300">
              <CheckCircle2 className="h-3.5 w-3.5" />
              <span>Keyframe Approved</span>
            </span>
          )}
          {isDirty && (
            <span className="rounded-full border border-amber-500/30 bg-amber-500/10 px-2 py-0.5 text-[11px] text-amber-300">
              Unsaved changes
            </span>
          )}
        </div>

        <div className="flex items-center gap-1.5">
          <button
            type="button"
            disabled={index === 0 || reordering || deleting}
            onClick={() => void onMove(index, -1)}
            aria-label="Move shot up"
            title="Move shot up"
            className="rounded-lg border border-slate-700 bg-obsidian-850 p-1.5 text-slate-300 transition hover:border-slate-600 hover:text-white disabled:cursor-not-allowed disabled:opacity-40"
          >
            <ArrowUp className="h-4 w-4" />
          </button>
          <button
            type="button"
            disabled={index === totalShots - 1 || reordering || deleting}
            onClick={() => void onMove(index, 1)}
            aria-label="Move shot down"
            title="Move shot down"
            className="rounded-lg border border-slate-700 bg-obsidian-850 p-1.5 text-slate-300 transition hover:border-slate-600 hover:text-white disabled:cursor-not-allowed disabled:opacity-40"
          >
            <ArrowDown className="h-4 w-4" />
          </button>
          <button
            type="button"
            disabled={duplicating || deleting}
            onClick={() => void handleDuplicateClick()}
            aria-label="Duplicate shot"
            title="Duplicate shot"
            className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-obsidian-850 px-2.5 py-1.5 text-xs font-medium text-slate-300 transition hover:border-slate-600 hover:text-white disabled:opacity-40"
          >
            <Copy className="h-3.5 w-3.5" />
            <span>Duplicate</span>
          </button>
          <button
            type="button"
            disabled={deleting}
            onClick={() => void handleDeleteClick()}
            aria-label="Delete shot"
            title="Delete shot"
            className="inline-flex items-center gap-1 rounded-lg border border-rose-500/30 bg-rose-500/10 px-2.5 py-1.5 text-xs font-medium text-rose-300 transition hover:bg-rose-500/20 disabled:opacity-40"
          >
            {deleting ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Trash2 className="h-3.5 w-3.5" />
            )}
            <span>Delete</span>
          </button>
        </div>
      </div>

      {actionError && (
        <div
          role="alert"
          className="rounded-xl border border-rose-500/30 bg-rose-500/10 px-3.5 py-2 text-xs text-rose-200"
        >
          {actionError}
        </div>
      )}

      {/* Shot Parameters */}
      <div className="space-y-3">
        <div className="grid gap-3 lg:grid-cols-2">
          <div>
            <label
              htmlFor={`shot-${shot.id}-prompt`}
              className="block text-xs font-medium uppercase tracking-wider text-slate-400"
            >
              Prompt
            </label>
            <textarea
              id={`shot-${shot.id}-prompt`}
              rows={2}
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-700 bg-obsidian-950 px-3 py-2 text-sm text-white placeholder-slate-500 focus:border-amber-400 focus:outline-none"
            />
          </div>

          <div>
            <label
              htmlFor={`shot-${shot.id}-negative-prompt`}
              className="block text-xs font-medium uppercase tracking-wider text-slate-400"
            >
              Negative Prompt
            </label>
            <textarea
              id={`shot-${shot.id}-negative-prompt`}
              rows={2}
              value={negativePrompt}
              onChange={(e) => setNegativePrompt(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-700 bg-obsidian-950 px-3 py-2 text-sm text-white placeholder-slate-500 focus:border-amber-400 focus:outline-none"
            />
          </div>
        </div>

        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <div>
            <label
              htmlFor={`shot-${shot.id}-character`}
              className="block text-xs font-medium uppercase tracking-wider text-slate-400"
            >
              Character
            </label>
            <select
              id={`shot-${shot.id}-character`}
              value={characterId}
              onChange={(e) => setCharacterId(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-700 bg-obsidian-950 px-3 py-2 text-sm text-white focus:border-amber-400 focus:outline-none"
            >
              <option value="">None</option>
              {characters.map((char) => (
                <option key={char.id} value={char.id}>
                  {char.name}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label
              htmlFor={`shot-${shot.id}-location`}
              className="block text-xs font-medium uppercase tracking-wider text-slate-400"
            >
              Location
            </label>
            <select
              id={`shot-${shot.id}-location`}
              value={locationId}
              onChange={(e) => setLocationId(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-700 bg-obsidian-950 px-3 py-2 text-sm text-white focus:border-amber-400 focus:outline-none"
            >
              <option value="">None</option>
              {locations.map((loc) => (
                <option key={loc.id} value={loc.id}>
                  {loc.name}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label
              htmlFor={`shot-${shot.id}-camera`}
              className="block text-xs font-medium uppercase tracking-wider text-slate-400"
            >
              Camera Preset
            </label>
            <select
              id={`shot-${shot.id}-camera`}
              value={cameraPreset}
              onChange={(e) => setCameraPreset(e.target.value as CameraPreset)}
              className="mt-1 w-full rounded-lg border border-slate-700 bg-obsidian-950 px-3 py-2 text-sm text-white focus:border-amber-400 focus:outline-none"
            >
              {CAMERA_PRESETS.map((preset) => (
                <option key={preset.id} value={preset.id}>
                  {preset.label}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label
              htmlFor={`shot-${shot.id}-duration`}
              className="block text-xs font-medium uppercase tracking-wider text-slate-400"
            >
              Duration
            </label>
            <select
              id={`shot-${shot.id}-duration`}
              value={String(durationSec)}
              onChange={(e) =>
                setDurationSec(Number(e.target.value) === 5 ? 5 : 3)
              }
              className="mt-1 w-full rounded-lg border border-slate-700 bg-obsidian-950 px-3 py-2 text-sm text-white focus:border-amber-400 focus:outline-none"
            >
              <option value="3">3s</option>
              <option value="5">5s</option>
            </select>
          </div>

          <div>
            <label
              htmlFor={`shot-${shot.id}-seed`}
              className="block text-xs font-medium uppercase tracking-wider text-slate-400"
            >
              Seed
            </label>
            <input
              id={`shot-${shot.id}-seed`}
              type="number"
              value={seedInput}
              onChange={(e) => setSeedInput(e.target.value)}
              placeholder="Random"
              className="mt-1 w-full rounded-lg border border-slate-700 bg-obsidian-950 px-3 py-2 text-sm text-white placeholder-slate-500 focus:border-amber-400 focus:outline-none"
            />
          </div>
        </div>

        <div className="flex justify-end">
          <button
            type="button"
            disabled={!isDirty || saving}
            onClick={() => void handleSave()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-obsidian-800 px-3 py-1.5 text-xs font-medium text-slate-100 transition hover:border-amber-400/50 hover:text-amber-300 disabled:cursor-not-allowed disabled:opacity-45"
          >
            {saving ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Save className="h-3.5 w-3.5" />
            )}
            <span>Save Changes</span>
          </button>
        </div>
      </div>

      {/* Live SSE Progress / Error Bar */}
      {showProgress && (
        <div className="rounded-xl border border-amber-500/30 bg-obsidian-950 p-3.5 space-y-2">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-xs font-medium text-amber-300">
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
              <span>
                {shot.status === "animating" ||
                activeJob?.stage === "stage2_animate"
                  ? "Stage 2 · Animating with Wan 2.2"
                  : "Stage 1 · Generating Keyframe"}
              </span>
              {activeJob && (
                <span className="rounded bg-obsidian-800 px-1.5 py-0.5 text-[11px] capitalize text-slate-300">
                  {activeJob.status}
                </span>
              )}
            </div>

            <div className="flex items-center gap-2">
              <span className="font-mono text-xs text-slate-300">
                {progressPct}%
              </span>
              {activeJob && (
                <button
                  type="button"
                  disabled={cancelling}
                  onClick={() => void handleCancelClick()}
                  className="inline-flex items-center gap-1 rounded-md border border-rose-500/40 bg-rose-500/10 px-2.5 py-1 text-xs font-medium text-rose-200 transition hover:bg-rose-500/20 disabled:opacity-50"
                >
                  <Square className="h-2.5 w-2.5 fill-current" />
                  <span>{cancelling ? "Cancelling..." : "Cancel Job"}</span>
                </button>
              )}
            </div>
          </div>

          <div
            role="progressbar"
            aria-label={`Shot ${index + 1} job progress`}
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={progressPct}
            className="h-2 w-full overflow-hidden rounded-full bg-obsidian-800"
          >
            <div
              className="h-full bg-amber-400 transition-all duration-300"
              style={{ width: `${Math.max(4, progressPct)}%` }}
            />
          </div>
        </div>
      )}

      {(shot.status === "failed" || latestJob?.status === "failed") &&
        latestJob?.error_message && (
          <div
            role="alert"
            className="rounded-xl border border-rose-500/30 bg-rose-500/10 px-3.5 py-2.5 text-xs text-rose-200"
          >
            Job failed: {latestJob.error_message}
          </div>
        )}

      {/* Stage 1 & Stage 2 Split Panels */}
      <div className="grid gap-4 lg:grid-cols-2">
        {/* Stage 1: Keyframe */}
        <div className="rounded-xl border border-slate-800 bg-obsidian-950/70 p-4 space-y-3">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <ImageIcon className="h-4 w-4 text-sky-400" />
              <h3 className="text-sm font-semibold text-white">
                Stage 1 · Keyframe
              </h3>
            </div>
            {isApproved && (
              <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/40 bg-emerald-500/15 px-2.5 py-0.5 text-xs font-medium text-emerald-300">
                <CheckCircle2 className="h-3.5 w-3.5" />
                <span>Approved</span>
              </span>
            )}
          </div>

          <div
            className={`grid gap-3 ${endFrameUrl ? "sm:grid-cols-2" : "grid-cols-1"}`}
          >
            <div className="overflow-hidden rounded-lg border border-slate-800 bg-obsidian-900">
              <div className="border-b border-slate-800 px-2.5 py-1 text-[11px] font-medium text-slate-400">
                Start Frame
              </div>
              {startFrameUrl ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img
                  src={startFrameUrl}
                  alt={`Shot ${index + 1} start frame`}
                  className="aspect-video w-full object-cover"
                />
              ) : (
                <div className="flex aspect-video items-center justify-center text-xs text-slate-500">
                  No start frame generated yet
                </div>
              )}
            </div>

            {endFrameUrl && (
              <div className="overflow-hidden rounded-lg border border-slate-800 bg-obsidian-900">
                <div className="border-b border-slate-800 px-2.5 py-1 text-[11px] font-medium text-slate-400">
                  End Frame
                </div>
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src={endFrameUrl}
                  alt={`Shot ${index + 1} end frame`}
                  className="aspect-video w-full object-cover"
                />
              </div>
            )}
          </div>

          <div className="space-y-2.5 border-t border-slate-800/80 pt-3">
            <label className="inline-flex items-center gap-2 text-xs text-slate-300 cursor-pointer">
              <input
                type="checkbox"
                checked={includeEndFrame}
                onChange={(e) => setIncludeEndFrame(e.target.checked)}
                className="h-4 w-4 rounded border-slate-600 bg-obsidian-900 text-amber-500 focus:ring-amber-400"
              />
              <span>Include End Frame</span>
            </label>

            {includeEndFrame && (
              <div className="grid gap-2 sm:grid-cols-3">
                <div className="sm:col-span-2">
                  <label
                    htmlFor={`shot-${shot.id}-end-prompt`}
                    className="block text-[11px] font-medium uppercase tracking-wider text-slate-400"
                  >
                    End Frame Prompt
                  </label>
                  <input
                    id={`shot-${shot.id}-end-prompt`}
                    type="text"
                    value={endFramePrompt}
                    onChange={(e) => setEndFramePrompt(e.target.value)}
                    placeholder="Optional closing pose/framing..."
                    className="mt-1 w-full rounded-lg border border-slate-700 bg-obsidian-900 px-2.5 py-1.5 text-xs text-white placeholder-slate-500 focus:border-amber-400 focus:outline-none"
                  />
                </div>
                <div>
                  <label
                    htmlFor={`shot-${shot.id}-end-seed`}
                    className="block text-[11px] font-medium uppercase tracking-wider text-slate-400"
                  >
                    End Frame Seed
                  </label>
                  <input
                    id={`shot-${shot.id}-end-seed`}
                    type="number"
                    value={endFrameSeedInput}
                    onChange={(e) => setEndFrameSeedInput(e.target.value)}
                    placeholder="Random"
                    className="mt-1 w-full rounded-lg border border-slate-700 bg-obsidian-900 px-2.5 py-1.5 text-xs text-white placeholder-slate-500 focus:border-amber-400 focus:outline-none"
                  />
                </div>
              </div>
            )}

            <div className="flex flex-wrap items-center gap-2 pt-1">
              <button
                type="button"
                disabled={!canGenerateKeyframe(shot.status) || generatingKeyframe}
                onClick={() => void handleGenerateKeyframeClick()}
                className="inline-flex items-center gap-1.5 rounded-lg border border-sky-500/40 bg-sky-500/15 px-3 py-1.5 text-xs font-semibold text-sky-200 transition hover:bg-sky-500/25 disabled:cursor-not-allowed disabled:opacity-45"
              >
                {generatingKeyframe ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Sparkles className="h-3.5 w-3.5" />
                )}
                <span>Generate Keyframe</span>
              </button>

              {shot.status === "keyframe_ready" && (
                <button
                  type="button"
                  disabled={approving}
                  onClick={() => void handleApproveClick()}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-500 px-3 py-1.5 text-xs font-semibold text-obsidian-950 transition hover:bg-emerald-400 disabled:opacity-60"
                >
                  {approving ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <CheckCircle2 className="h-3.5 w-3.5" />
                  )}
                  <span>Approve Keyframe</span>
                </button>
              )}
            </div>
          </div>
        </div>

        {/* Stage 2: Animate */}
        <div className="rounded-xl border border-slate-800 bg-obsidian-950/70 p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Film className="h-4 w-4 text-amber-400" />
              <h3 className="text-sm font-semibold text-white">
                Stage 2 · Wan 2.2 Video
              </h3>
            </div>

            <div
              role="group"
              aria-label="Animation Resolution"
              className="inline-flex rounded-lg border border-slate-700 bg-obsidian-900 p-0.5"
            >
              {ANIMATE_RESOLUTIONS.map((option) => {
                const active = resolutionId === option.id;
                return (
                  <button
                    key={option.id}
                    type="button"
                    aria-pressed={active}
                    onClick={() => setResolutionId(option.id)}
                    title={option.description}
                    className={`rounded-md px-2.5 py-1 text-[11px] font-medium transition ${
                      active
                        ? "bg-amber-500 text-obsidian-950 font-semibold"
                        : "text-slate-300 hover:text-white"
                    }`}
                  >
                    {option.label}
                  </button>
                );
              })}
            </div>
          </div>

          <div className="overflow-hidden rounded-lg border border-slate-800 bg-obsidian-900">
            <div className="border-b border-slate-800 px-2.5 py-1 text-[11px] font-medium text-slate-400">
              Animated Clip Preview
            </div>
            {baseClipUrl ? (
              <video
                controls
                preload="metadata"
                src={baseClipUrl}
                data-testid={`shot-video-${shot.id}`}
                aria-label={`Shot ${index + 1} video preview`}
                className="aspect-video w-full bg-black object-cover"
              />
            ) : (
              <div className="flex aspect-video items-center justify-center px-4 text-center text-xs text-slate-500">
                {canAnimateShot(shot.status)
                  ? "Keyframe approved — ready to animate."
                  : "Generate and approve a keyframe to unlock Wan 2.2 animation."}
              </div>
            )}
          </div>

          <div className="flex items-center justify-between gap-2 pt-1">
            <span className="text-[11px] text-slate-400">
              {selectedResolution.label} · {selectedResolution.description}
            </span>

            <button
              type="button"
              disabled={!canAnimateShot(shot.status) || animating}
              onClick={() => void handleAnimateClick()}
              className="inline-flex items-center gap-1.5 rounded-lg bg-amber-500 px-3.5 py-1.5 text-xs font-semibold text-obsidian-950 transition hover:bg-amber-400 disabled:cursor-not-allowed disabled:bg-slate-800 disabled:text-slate-500"
            >
              {animating ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Film className="h-3.5 w-3.5" />
              )}
              <span>Animate</span>
            </button>
          </div>
        </div>
      </div>
    </article>
  );
}
