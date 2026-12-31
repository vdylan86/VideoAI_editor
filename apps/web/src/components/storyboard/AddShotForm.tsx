"use client";

import React, { useState } from "react";
import { Loader2, Plus } from "lucide-react";
import { CAMERA_PRESETS, type CameraPreset, type CharacterRead, type LocationRead, type ShotCreate } from "@/lib/types";
import { errMsg, Field, UI } from "@/components/ui";
import { parseSeedInput, type ShotFormValues } from "./shotHelpers";

export function ShotFields({
  idPrefix,
  characters,
  locations,
  values,
  onChange,
  promptPlaceholder,
  negativePlaceholder,
}: {
  idPrefix: string;
  characters: CharacterRead[];
  locations: LocationRead[];
  values: ShotFormValues;
  onChange: (patch: Partial<ShotFormValues>) => void;
  promptPlaceholder?: string;
  negativePlaceholder?: string;
}) {
  const selects = [
    { id: "character", label: "Character", value: values.characterId, onVal: (v: string) => onChange({ characterId: v }), options: [{ value: "", label: "None" }, ...characters.map((c) => ({ value: c.id, label: c.name }))] },
    { id: "location", label: "Location", value: values.locationId, onVal: (v: string) => onChange({ locationId: v }), options: [{ value: "", label: "None" }, ...locations.map((l) => ({ value: l.id, label: l.name }))] },
    { id: "camera", label: "Camera Preset", value: values.cameraPreset, onVal: (v: string) => onChange({ cameraPreset: v as CameraPreset }), options: CAMERA_PRESETS.map((p) => ({ value: p.id, label: p.label })) },
    { id: "duration", label: "Duration", value: String(values.durationSec), onVal: (v: string) => onChange({ durationSec: Number(v) === 5 ? 5 : 3 }), options: [{ value: "3", label: "3s" }, { value: "5", label: "5s" }] },
  ];

  return (
    <div className="space-y-3">
      <div className="grid gap-3 lg:grid-cols-2">
        <Field label="Prompt" htmlFor={`${idPrefix}-prompt`}>
          <textarea id={`${idPrefix}-prompt`} rows={2} value={values.prompt} onChange={(e) => onChange({ prompt: e.target.value })} placeholder={promptPlaceholder} className={UI.compactInput} />
        </Field>
        <Field label="Negative Prompt" htmlFor={`${idPrefix}-negative-prompt`}>
          <textarea id={`${idPrefix}-negative-prompt`} rows={2} value={values.negativePrompt} onChange={(e) => onChange({ negativePrompt: e.target.value })} placeholder={negativePlaceholder} className={UI.compactInput} />
        </Field>
      </div>

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
        {selects.map((s) => (
          <Field key={s.id} label={s.label} htmlFor={`${idPrefix}-${s.id}`}>
            <select id={`${idPrefix}-${s.id}`} value={s.value} onChange={(e) => s.onVal(e.target.value)} className={UI.compactInput}>
              {s.options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
            </select>
          </Field>
        ))}
        <Field label="Seed" htmlFor={`${idPrefix}-seed`}>
          <input id={`${idPrefix}-seed`} type="number" value={values.seedInput} onChange={(e) => onChange({ seedInput: e.target.value })} placeholder="Random" className={UI.compactInput} />
        </Field>
      </div>
    </div>
  );
}

const INITIAL_VALUES: ShotFormValues = { prompt: "", negativePrompt: "", characterId: "", locationId: "", cameraPreset: "static", durationSec: 3, seedInput: "" };

export function AddShotForm({ characters, locations, nextOrderIndex, onCreateShot }: {
  characters: CharacterRead[];
  locations: LocationRead[];
  nextOrderIndex: number;
  onCreateShot: (payload: ShotCreate) => Promise<void>;
}) {
  const [values, setValues] = useState<ShotFormValues>(INITIAL_VALUES);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmedPrompt = values.prompt.trim();
    if (!trimmedPrompt) return setError("Shot prompt is required.");
    const seed = parseSeedInput(values.seedInput);
    if (seed.error) return setError(seed.error);

    setSubmitting(true);
    setError(null);
    try {
      await onCreateShot({
        order_index: nextOrderIndex,
        prompt: trimmedPrompt,
        negative_prompt: values.negativePrompt.trim(),
        character_id: values.characterId || null,
        location_id: values.locationId || null,
        camera_preset: values.cameraPreset,
        duration_sec: values.durationSec,
        seed: seed.value,
      });
      setValues(INITIAL_VALUES);
    } catch (err) {
      setError(errMsg(err, "Failed to add shot"));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <section aria-label="Add Shot" className={`${UI.card} shadow-lg`}>
      <div className="mb-4 flex items-center justify-between">
        <div>
          <h2 className="text-base font-semibold text-white">Add Shot</h2>
          <p className="text-xs text-slate-400">Compose a new storyboard shot with character/location anchors and camera motion.</p>
        </div>
        <span className="rounded-full border border-slate-700 bg-obsidian-950 px-2.5 py-0.5 font-mono text-xs text-slate-400">order #{nextOrderIndex}</span>
      </div>

      <form onSubmit={(e) => void handleSubmit(e)} className="space-y-4">
        <ShotFields
          idPrefix="new-shot"
          characters={characters}
          locations={locations}
          values={values}
          onChange={(patch) => setValues((prev) => ({ ...prev, ...patch }))}
          promptPlaceholder="Describe the shot action, framing, lighting, and mood..."
          negativePlaceholder="Optional artifacts to avoid (e.g. blurry, extra limbs, watermark)"
        />
        {error && <p role="alert" className="text-xs text-rose-300">{error}</p>}
        <div className="flex justify-end">
          <button type="submit" disabled={submitting} className={UI.btnPrimary}>
            {submitting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Plus className="h-4 w-4" />}
            <span>Add Shot</span>
          </button>
        </div>
      </form>
    </section>
  );
}
