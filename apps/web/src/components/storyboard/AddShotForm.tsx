"use client";

import React, { useState } from "react";
import { Loader2, Plus } from "lucide-react";
import {
  CAMERA_PRESETS,
  type CameraPreset,
  type CharacterRead,
  type LocationRead,
  type ShotCreate,
} from "@/lib/types";

interface AddShotFormProps {
  characters: CharacterRead[];
  locations: LocationRead[];
  nextOrderIndex: number;
  onCreateShot: (payload: ShotCreate) => Promise<void>;
}

export function AddShotForm({
  characters,
  locations,
  nextOrderIndex,
  onCreateShot,
}: AddShotFormProps) {
  const [prompt, setPrompt] = useState("");
  const [negativePrompt, setNegativePrompt] = useState("");
  const [characterId, setCharacterId] = useState("");
  const [locationId, setLocationId] = useState("");
  const [cameraPreset, setCameraPreset] = useState<CameraPreset>("static");
  const [durationSec, setDurationSec] = useState<3 | 5>(3);
  const [seedInput, setSeedInput] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmedPrompt = prompt.trim();
    if (!trimmedPrompt) {
      setError("Shot prompt is required.");
      return;
    }

    let parsedSeed: number | null = null;
    if (seedInput.trim() !== "") {
      const n = Number(seedInput.trim());
      if (!Number.isInteger(n)) {
        setError("Seed must be an integer.");
        return;
      }
      parsedSeed = n;
    }

    setSubmitting(true);
    setError(null);
    try {
      await onCreateShot({
        order_index: nextOrderIndex,
        prompt: trimmedPrompt,
        negative_prompt: negativePrompt.trim(),
        character_id: characterId || null,
        location_id: locationId || null,
        camera_preset: cameraPreset,
        duration_sec: durationSec,
        seed: parsedSeed,
      });
      setPrompt("");
      setNegativePrompt("");
      setCharacterId("");
      setLocationId("");
      setCameraPreset("static");
      setDurationSec(3);
      setSeedInput("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to add shot");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <section
      aria-label="Add Shot"
      className="rounded-2xl border border-slate-800 bg-obsidian-900 p-5 shadow-lg"
    >
      <div className="mb-4 flex items-center justify-between">
        <div>
          <h2 className="text-base font-semibold text-white">Add Shot</h2>
          <p className="text-xs text-slate-400">
            Compose a new storyboard shot with character/location anchors and
            camera motion.
          </p>
        </div>
        <span className="rounded-full border border-slate-700 bg-obsidian-950 px-2.5 py-0.5 text-xs font-mono text-slate-400">
          order #{nextOrderIndex}
        </span>
      </div>

      <form onSubmit={(e) => void handleSubmit(e)} className="space-y-4">
        <div className="grid gap-4 lg:grid-cols-2">
          <div>
            <label
              htmlFor="new-shot-prompt"
              className="block text-xs font-medium uppercase tracking-wider text-slate-400"
            >
              Prompt
            </label>
            <textarea
              id="new-shot-prompt"
              rows={2}
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              placeholder="Describe the shot action, framing, lighting, and mood..."
              className="mt-1.5 w-full rounded-lg border border-slate-700 bg-obsidian-950 px-3 py-2 text-sm text-white placeholder-slate-500 focus:border-amber-400 focus:outline-none"
            />
          </div>

          <div>
            <label
              htmlFor="new-shot-negative-prompt"
              className="block text-xs font-medium uppercase tracking-wider text-slate-400"
            >
              Negative Prompt
            </label>
            <textarea
              id="new-shot-negative-prompt"
              rows={2}
              value={negativePrompt}
              onChange={(e) => setNegativePrompt(e.target.value)}
              placeholder="Optional artifacts to avoid (e.g. blurry, extra limbs, watermark)"
              className="mt-1.5 w-full rounded-lg border border-slate-700 bg-obsidian-950 px-3 py-2 text-sm text-white placeholder-slate-500 focus:border-amber-400 focus:outline-none"
            />
          </div>
        </div>

        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <div>
            <label
              htmlFor="new-shot-character"
              className="block text-xs font-medium uppercase tracking-wider text-slate-400"
            >
              Character
            </label>
            <select
              id="new-shot-character"
              value={characterId}
              onChange={(e) => setCharacterId(e.target.value)}
              className="mt-1.5 w-full rounded-lg border border-slate-700 bg-obsidian-950 px-3 py-2 text-sm text-white focus:border-amber-400 focus:outline-none"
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
              htmlFor="new-shot-location"
              className="block text-xs font-medium uppercase tracking-wider text-slate-400"
            >
              Location
            </label>
            <select
              id="new-shot-location"
              value={locationId}
              onChange={(e) => setLocationId(e.target.value)}
              className="mt-1.5 w-full rounded-lg border border-slate-700 bg-obsidian-950 px-3 py-2 text-sm text-white focus:border-amber-400 focus:outline-none"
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
              htmlFor="new-shot-camera"
              className="block text-xs font-medium uppercase tracking-wider text-slate-400"
            >
              Camera Preset
            </label>
            <select
              id="new-shot-camera"
              value={cameraPreset}
              onChange={(e) => setCameraPreset(e.target.value as CameraPreset)}
              className="mt-1.5 w-full rounded-lg border border-slate-700 bg-obsidian-950 px-3 py-2 text-sm text-white focus:border-amber-400 focus:outline-none"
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
              htmlFor="new-shot-duration"
              className="block text-xs font-medium uppercase tracking-wider text-slate-400"
            >
              Duration
            </label>
            <select
              id="new-shot-duration"
              value={String(durationSec)}
              onChange={(e) =>
                setDurationSec(Number(e.target.value) === 5 ? 5 : 3)
              }
              className="mt-1.5 w-full rounded-lg border border-slate-700 bg-obsidian-950 px-3 py-2 text-sm text-white focus:border-amber-400 focus:outline-none"
            >
              <option value="3">3s</option>
              <option value="5">5s</option>
            </select>
          </div>

          <div>
            <label
              htmlFor="new-shot-seed"
              className="block text-xs font-medium uppercase tracking-wider text-slate-400"
            >
              Seed
            </label>
            <input
              id="new-shot-seed"
              type="number"
              value={seedInput}
              onChange={(e) => setSeedInput(e.target.value)}
              placeholder="Random"
              className="mt-1.5 w-full rounded-lg border border-slate-700 bg-obsidian-950 px-3 py-2 text-sm text-white placeholder-slate-500 focus:border-amber-400 focus:outline-none"
            />
          </div>
        </div>

        {error && (
          <p role="alert" className="text-xs text-rose-300">
            {error}
          </p>
        )}

        <div className="flex justify-end">
          <button
            type="submit"
            disabled={submitting}
            className="inline-flex items-center gap-2 rounded-lg bg-amber-500 px-4 py-2 text-sm font-semibold text-obsidian-950 shadow-sm transition hover:bg-amber-400 disabled:opacity-60"
          >
            {submitting ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <Plus className="h-4 w-4" />
            )}
            <span>Add Shot</span>
          </button>
        </div>
      </form>
    </section>
  );
}
