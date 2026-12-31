"use client";

import React, { useEffect, useState } from "react";
import { ArrowDown, ArrowUp, CheckCircle2, Copy, Film, Image as ImageIcon, Loader2, Save, Sparkles, Square, Trash2 } from "lucide-react";
import { mediaUrl } from "@/lib/api";
import type { AnimateShotRequest, CharacterRead, GenerateKeyframeRequest, JobRead, LocationRead, ShotRead, ShotUpdate } from "@/lib/types";
import { ErrorAlert, errMsg, ProgressBar, UI } from "@/components/ui";
import { ShotFields } from "./AddShotForm";
import { ANIMATE_RESOLUTIONS, SHOT_STATUS_META, canAnimateShot, canGenerateKeyframe, isShotProcessing, parseSeedInput, type ShotFormValues } from "./shotHelpers";

type BusyAction = null | "save" | "delete" | "duplicate" | "keyframe" | "approve" | "animate" | "cancel";

interface ShotCardProps {
  shot: ShotRead; index: number; totalShots: number; characters: CharacterRead[]; locations: LocationRead[];
  latestJob?: JobRead; reordering: boolean;
  onSave: (shotId: string, payload: ShotUpdate) => Promise<void>;
  onDelete: (shotId: string) => Promise<void>;
  onDuplicate: (shot: ShotRead) => Promise<void>;
  onMove: (index: number, direction: -1 | 1) => Promise<void>;
  onGenerateKeyframe: (shotId: string, payload: GenerateKeyframeRequest) => Promise<void>;
  onApproveKeyframe: (shotId: string) => Promise<void>;
  onAnimate: (shotId: string, payload: AnimateShotRequest) => Promise<void>;
  onCancelJob: (jobId: string) => Promise<void>;
}

const toFormValues = (shot: ShotRead): ShotFormValues => ({
  prompt: shot.prompt, negativePrompt: shot.negative_prompt, characterId: shot.character_id ?? "",
  locationId: shot.location_id ?? "", cameraPreset: shot.camera_preset,
  durationSec: shot.duration_sec === 5 ? 5 : 3,
  seedInput: shot.seed !== null && shot.seed !== undefined ? String(shot.seed) : "",
});

export function ShotCard({
  shot, index, totalShots, characters, locations, latestJob, reordering,
  onSave, onDelete, onDuplicate, onMove, onGenerateKeyframe, onApproveKeyframe, onAnimate, onCancelJob,
}: ShotCardProps) {
  const [form, setForm] = useState<ShotFormValues>(() => toFormValues(shot));
  const [includeEndFrame, setIncludeEndFrame] = useState(false);
  const [endFramePrompt, setEndFramePrompt] = useState("");
  const [endFrameSeedInput, setEndFrameSeedInput] = useState("");
  const [resolutionId, setResolutionId] = useState<"640x360" | "832x480">("640x360");
  const [busy, setBusy] = useState<BusyAction>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  useEffect(() => { setForm(toFormValues(shot)); }, [shot]);

  const saved = toFormValues(shot);
  const isDirty = (["prompt", "negativePrompt", "characterId", "locationId", "cameraPreset", "durationSec"] as const).some((k) => form[k] !== saved[k]) || form.seedInput.trim() !== saved.seedInput;
  const statusMeta = SHOT_STATUS_META[shot.status];
  const isApproved = shot.status === "keyframe_approved" || shot.status === "animated";
  const activeJob = latestJob && (latestJob.status === "queued" || latestJob.status === "running") ? latestJob : undefined;
  const showProgress = Boolean(activeJob) || isShotProcessing(shot.status);
  const progressPct = activeJob ? Math.max(0, Math.min(100, Math.round(activeJob.progress * 100))) : 0;
  const selectedRes = ANIMATE_RESOLUTIONS.find((r) => r.id === resolutionId) ?? ANIMATE_RESOLUTIONS[0];

  const runAction = async (kind: Exclude<BusyAction, null>, fn: () => Promise<void>, fallback: string) => {
    setBusy(kind); setActionError(null);
    try { await fn(); } catch (err) { setActionError(errMsg(err, fallback)); } finally { setBusy(null); }
  };

  const handleSave = () => {
    const trimmedPrompt = form.prompt.trim();
    if (!trimmedPrompt) return setActionError("Prompt cannot be empty.");
    const seed = parseSeedInput(form.seedInput);
    if (seed.error) return setActionError(seed.error);
    void runAction("save", () => onSave(shot.id, {
      prompt: trimmedPrompt, negative_prompt: form.negativePrompt.trim(),
      character_id: form.characterId || null, location_id: form.locationId || null,
      camera_preset: form.cameraPreset, duration_sec: form.durationSec, seed: seed.value,
    }), "Failed to save shot");
  };

  const handleGenerateKeyframe = () => {
    const endSeed = includeEndFrame ? parseSeedInput(endFrameSeedInput, "End frame seed") : { value: null };
    if (endSeed.error) return setActionError(endSeed.error);
    void runAction("keyframe", () => onGenerateKeyframe(
      shot.id,
      includeEndFrame ? { include_end_frame: true, end_frame_prompt: endFramePrompt.trim() || null, end_frame_seed: endSeed.value } : { include_end_frame: false }
    ), "Failed to generate keyframe");
  };

  const [startFrameUrl, endFrameUrl, baseClipUrl] = [mediaUrl(shot.start_frame_path), mediaUrl(shot.end_frame_path), mediaUrl(shot.base_clip_path)];
  const deleting = busy === "delete";
  const frameSlots = [
    { key: "start", title: "Start Frame", url: startFrameUrl, alt: `Shot ${index + 1} start frame` },
    ...(endFrameUrl ? [{ key: "end", title: "End Frame", url: endFrameUrl, alt: `Shot ${index + 1} end frame` }] : []),
  ];

  return (
    <article aria-label={`Shot ${index + 1}`} className={`${UI.card} space-y-5 shadow-lg`}>
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800/80 pb-4">
        <div className="flex flex-wrap items-center gap-2.5">
          <span className="inline-flex h-7 items-center rounded-lg bg-obsidian-800 px-2.5 text-xs font-semibold text-white">Shot {index + 1}</span>
          <span className="font-mono text-[11px] text-slate-500">#{shot.order_index} · {shot.id.slice(0, 8)}</span>
          <span className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium ${statusMeta.tone}`}>{statusMeta.label}</span>
          {isApproved && shot.status !== "keyframe_approved" && (
            <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-0.5 text-xs font-medium text-emerald-300">
              <CheckCircle2 className="h-3.5 w-3.5" /><span>Keyframe Approved</span>
            </span>
          )}
          {isDirty && <span className="rounded-full border border-amber-500/30 bg-amber-500/10 px-2 py-0.5 text-[11px] text-amber-300">Unsaved changes</span>}
        </div>

        <div className="flex items-center gap-1.5">
          {([
            [-1, "Move shot up", ArrowUp, index === 0],
            [1, "Move shot down", ArrowDown, index === totalShots - 1],
          ] as const).map(([dir, label, Icon, disabled]) => (
            <button key={label} type="button" disabled={disabled || reordering || deleting} onClick={() => void onMove(index, dir)} aria-label={label} title={label} className="rounded-lg border border-slate-700 bg-obsidian-850 p-1.5 text-slate-300 transition hover:border-slate-600 hover:text-white disabled:cursor-not-allowed disabled:opacity-40">
              <Icon className="h-4 w-4" />
            </button>
          ))}
          <button type="button" disabled={busy === "duplicate" || deleting} onClick={() => void runAction("duplicate", () => onDuplicate(shot), "Failed to duplicate shot")} aria-label="Duplicate shot" title="Duplicate shot" className={UI.btnSecondary}>
            <Copy className="h-3.5 w-3.5" /><span>Duplicate</span>
          </button>
          <button type="button" disabled={deleting} onClick={() => void runAction("delete", () => onDelete(shot.id), "Failed to delete shot")} aria-label="Delete shot" title="Delete shot" className={UI.btnDanger}>
            {deleting ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Trash2 className="h-3.5 w-3.5" />}<span>Delete</span>
          </button>
        </div>
      </div>

      {actionError && <ErrorAlert message={actionError} className="rounded-xl px-3.5 py-2 text-xs" />}

      <div className="space-y-3">
        <ShotFields idPrefix={`shot-${shot.id}`} characters={characters} locations={locations} values={form} onChange={(patch) => setForm((prev) => ({ ...prev, ...patch }))} />
        <div className="flex justify-end">
          <button type="button" disabled={!isDirty || busy === "save"} onClick={handleSave} className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-obsidian-800 px-3 py-1.5 text-xs font-medium text-slate-100 transition hover:border-amber-400/50 hover:text-amber-300 disabled:cursor-not-allowed disabled:opacity-45">
            {busy === "save" ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Save className="h-3.5 w-3.5" />}
            <span>Save Changes</span>
          </button>
        </div>
      </div>

      {showProgress && (
        <div className="space-y-2 rounded-xl border border-amber-500/30 bg-obsidian-950 p-3.5">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-xs font-medium text-amber-300">
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
              <span>{shot.status === "animating" || activeJob?.stage === "stage2_animate" ? "Stage 2 · Animating with Wan 2.2" : "Stage 1 · Generating Keyframe"}</span>
              {activeJob && <span className="rounded bg-obsidian-800 px-1.5 py-0.5 text-[11px] capitalize text-slate-300">{activeJob.status}</span>}
            </div>
            <div className="flex items-center gap-2">
              <span className="font-mono text-xs text-slate-300">{progressPct}%</span>
              {activeJob && (
                <button type="button" disabled={busy === "cancel"} onClick={() => void runAction("cancel", () => onCancelJob(activeJob.id), "Failed to cancel job")} className="inline-flex items-center gap-1 rounded-md border border-rose-500/40 bg-rose-500/10 px-2.5 py-1 text-xs font-medium text-rose-200 transition hover:bg-rose-500/20 disabled:opacity-50">
                  <Square className="h-2.5 w-2.5 fill-current" /><span>{busy === "cancel" ? "Cancelling..." : "Cancel Job"}</span>
                </button>
              )}
            </div>
          </div>
          <ProgressBar label={`Shot ${index + 1} job progress`} progress={activeJob?.progress ?? 0} />
        </div>
      )}

      {(shot.status === "failed" || latestJob?.status === "failed") && latestJob?.error_message && (
        <ErrorAlert message={`Job failed: ${latestJob.error_message}`} className="rounded-xl px-3.5 py-2.5 text-xs" />
      )}

      <div className="grid gap-4 lg:grid-cols-2">
        <div className="space-y-3 rounded-xl border border-slate-800 bg-obsidian-950/70 p-4">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2"><ImageIcon className="h-4 w-4 text-sky-400" /><h3 className="text-sm font-semibold text-white">Stage 1 · Keyframe</h3></div>
            {isApproved && (
              <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/40 bg-emerald-500/15 px-2.5 py-0.5 text-xs font-medium text-emerald-300">
                <CheckCircle2 className="h-3.5 w-3.5" /><span>Approved</span>
              </span>
            )}
          </div>

          <div className={`grid gap-3 ${endFrameUrl ? "sm:grid-cols-2" : "grid-cols-1"}`}>
            {frameSlots.map((slot) => (
              <div key={slot.key} className="overflow-hidden rounded-lg border border-slate-800 bg-obsidian-900">
                <div className="border-b border-slate-800 px-2.5 py-1 text-[11px] font-medium text-slate-400">{slot.title}</div>
                {slot.url ? (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img src={slot.url} alt={slot.alt} className="aspect-video w-full object-cover" />
                ) : (
                  <div className="flex aspect-video items-center justify-center text-xs text-slate-500">No start frame generated yet</div>
                )}
              </div>
            ))}
          </div>

          <div className="space-y-2.5 border-t border-slate-800/80 pt-3">
            <label className="inline-flex cursor-pointer items-center gap-2 text-xs text-slate-300">
              <input type="checkbox" checked={includeEndFrame} onChange={(e) => setIncludeEndFrame(e.target.checked)} className="h-4 w-4 rounded border-slate-600 bg-obsidian-900 text-amber-500 focus:ring-amber-400" />
              <span>Include End Frame</span>
            </label>

            {includeEndFrame && (
              <div className="grid gap-2 sm:grid-cols-3">
                <div className="sm:col-span-2">
                  <label htmlFor={`shot-${shot.id}-end-prompt`} className="block text-[11px] font-medium uppercase tracking-wider text-slate-400">End Frame Prompt</label>
                  <input id={`shot-${shot.id}-end-prompt`} type="text" value={endFramePrompt} onChange={(e) => setEndFramePrompt(e.target.value)} placeholder="Optional closing pose/framing..." className="mt-1 w-full rounded-lg border border-slate-700 bg-obsidian-900 px-2.5 py-1.5 text-xs text-white placeholder-slate-500 focus:border-amber-400 focus:outline-none" />
                </div>
                <div>
                  <label htmlFor={`shot-${shot.id}-end-seed`} className="block text-[11px] font-medium uppercase tracking-wider text-slate-400">End Frame Seed</label>
                  <input id={`shot-${shot.id}-end-seed`} type="number" value={endFrameSeedInput} onChange={(e) => setEndFrameSeedInput(e.target.value)} placeholder="Random" className="mt-1 w-full rounded-lg border border-slate-700 bg-obsidian-900 px-2.5 py-1.5 text-xs text-white placeholder-slate-500 focus:border-amber-400 focus:outline-none" />
                </div>
              </div>
            )}

            <div className="flex flex-wrap items-center gap-2 pt-1">
              <button type="button" disabled={!canGenerateKeyframe(shot.status) || busy === "keyframe"} onClick={handleGenerateKeyframe} className="inline-flex items-center gap-1.5 rounded-lg border border-sky-500/40 bg-sky-500/15 px-3 py-1.5 text-xs font-semibold text-sky-200 transition hover:bg-sky-500/25 disabled:cursor-not-allowed disabled:opacity-45">
                {busy === "keyframe" ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}<span>Generate Keyframe</span>
              </button>
              {shot.status === "keyframe_ready" && (
                <button type="button" disabled={busy === "approve"} onClick={() => void runAction("approve", () => onApproveKeyframe(shot.id), "Failed to approve keyframe")} className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-500 px-3 py-1.5 text-xs font-semibold text-obsidian-950 transition hover:bg-emerald-400 disabled:opacity-60">
                  {busy === "approve" ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <CheckCircle2 className="h-3.5 w-3.5" />}<span>Approve Keyframe</span>
                </button>
              )}
            </div>
          </div>
        </div>

        <div className="space-y-3 rounded-xl border border-slate-800 bg-obsidian-950/70 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2"><Film className="h-4 w-4 text-amber-400" /><h3 className="text-sm font-semibold text-white">Stage 2 · Wan 2.2 Video</h3></div>
            <div role="group" aria-label="Animation Resolution" className="inline-flex rounded-lg border border-slate-700 bg-obsidian-900 p-0.5">
              {ANIMATE_RESOLUTIONS.map((opt) => (
                <button key={opt.id} type="button" aria-pressed={resolutionId === opt.id} onClick={() => setResolutionId(opt.id)} title={opt.description} className={`rounded-md px-2.5 py-1 text-[11px] font-medium transition ${resolutionId === opt.id ? "bg-amber-500 font-semibold text-obsidian-950" : "text-slate-300 hover:text-white"}`}>
                  {opt.label}
                </button>
              ))}
            </div>
          </div>

          <div className="overflow-hidden rounded-lg border border-slate-800 bg-obsidian-900">
            <div className="border-b border-slate-800 px-2.5 py-1 text-[11px] font-medium text-slate-400">Animated Clip Preview</div>
            {baseClipUrl ? (
              <video controls preload="metadata" src={baseClipUrl} data-testid={`shot-video-${shot.id}`} aria-label={`Shot ${index + 1} video preview`} className="aspect-video w-full bg-black object-cover" />
            ) : (
              <div className="flex aspect-video items-center justify-center px-4 text-center text-xs text-slate-500">
                {canAnimateShot(shot.status) ? "Keyframe approved — ready to animate." : "Generate and approve a keyframe to unlock Wan 2.2 animation."}
              </div>
            )}
          </div>

          <div className="flex items-center justify-between gap-2 pt-1">
            <span className="text-[11px] text-slate-400">{selectedRes.label} · {selectedRes.description}</span>
            <button type="button" disabled={!canAnimateShot(shot.status) || busy === "animate"} onClick={() => void runAction("animate", () => onAnimate(shot.id, { width: selectedRes.width, height: selectedRes.height }), "Failed to animate shot")} className="inline-flex items-center gap-1.5 rounded-lg bg-amber-500 px-3.5 py-1.5 text-xs font-semibold text-obsidian-950 transition hover:bg-amber-400 disabled:cursor-not-allowed disabled:bg-slate-800 disabled:text-slate-500">
              {busy === "animate" ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Film className="h-3.5 w-3.5" />}<span>Animate</span>
            </button>
          </div>
        </div>
      </div>
    </article>
  );
}
