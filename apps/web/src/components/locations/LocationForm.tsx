"use client";
/* eslint-disable @next/next/no-img-element */

import React, { useEffect, useMemo, useRef, useState } from "react";
import { ImagePlus, Loader2, SlidersHorizontal, Trash2, Upload } from "lucide-react";
import type { LocationCreateInput } from "@/lib/types";

const ACCEPTED_TYPES = new Set(["image/png", "image/jpeg", "image/webp"]);
const DEFAULT_SCENE_WEIGHT = 0.65;

interface FieldErrors {
  name?: string;
  prompt_tokens?: string;
  file?: string;
}

export interface LocationFormProps {
  onSubmit: (input: LocationCreateInput) => Promise<void>;
}

function createPreviewUrl(file: File | null): string {
  if (!file) return "";
  if (typeof URL !== "undefined" && typeof URL.createObjectURL === "function") {
    return URL.createObjectURL(file);
  }
  return "";
}

function validateLocationFields(
  name: string,
  promptTokens: string,
  file: File | null
): FieldErrors {
  const errors: FieldErrors = {};
  if (!name.trim()) {
    errors.name = "Location name is required.";
  }
  if (!promptTokens.trim()) {
    errors.prompt_tokens = "Prompt tokens are required.";
  }
  if (!file) {
    errors.file = "An anchor image is required.";
  } else if (file.type && !ACCEPTED_TYPES.has(file.type)) {
    errors.file = "Only PNG, JPEG, and WebP images are supported.";
  }
  return errors;
}

/** Form for uploading a single anchor image and creating a location consistency anchor. */
export function LocationForm({ onSubmit }: LocationFormProps) {
  const [name, setName] = useState("");
  const [promptTokens, setPromptTokens] = useState("");
  const [sceneWeight, setSceneWeight] = useState(DEFAULT_SCENE_WEIGHT);
  const [file, setFile] = useState<File | null>(null);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const previewUrl = useMemo(() => createPreviewUrl(file), [file]);

  useEffect(() => {
    return () => {
      if (
        previewUrl &&
        typeof URL !== "undefined" &&
        typeof URL.revokeObjectURL === "function"
      ) {
        URL.revokeObjectURL(previewUrl);
      }
    };
  }, [previewUrl]);

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const selected = e.target.files?.[0] ?? null;
    setFile(selected);
    setFieldErrors((prev) => ({ ...prev, file: undefined }));
    setSubmitError(null);
  };

  const handleClearFile = () => {
    setFile(null);
    if (fileInputRef.current) {
      fileInputRef.current.value = "";
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitError(null);

    const errors = validateLocationFields(name, promptTokens, file);
    setFieldErrors(errors);
    if (Object.keys(errors).length > 0 || !file) {
      return;
    }

    setSubmitting(true);
    try {
      await onSubmit({
        name: name.trim(),
        prompt_tokens: promptTokens.trim(),
        scene_weight: sceneWeight,
        file,
      });
      setName("");
      setPromptTokens("");
      setSceneWeight(DEFAULT_SCENE_WEIGHT);
      setFile(null);
      setFieldErrors({});
      if (fileInputRef.current) {
        fileInputRef.current.value = "";
      }
    } catch (err) {
      setSubmitError(
        err instanceof Error ? err.message : "Failed to create location."
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <section
      aria-label="Create location"
      className="rounded-2xl border border-slate-800 bg-obsidian-900 p-5 shadow-xl"
    >
      <div className="mb-4 flex items-center gap-2">
        <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-amber-500/15 text-amber-400">
          <ImagePlus className="h-4 w-4" />
        </span>
        <div>
          <h2 className="text-base font-semibold text-white">New Location</h2>
          <p className="text-xs text-slate-400">
            Anchor environment lighting, layout, and atmosphere
          </p>
        </div>
      </div>

      <form
        noValidate
        onSubmit={(e) => void handleSubmit(e)}
        className="space-y-4"
      >
        <div>
          <label
            htmlFor="location-name"
            className="block text-xs font-medium uppercase tracking-wider text-slate-400"
          >
            Location Name
          </label>
          <input
            id="location-name"
            type="text"
            maxLength={200}
            disabled={submitting}
            value={name}
            onChange={(e) => {
              setName(e.target.value);
              setFieldErrors((prev) => ({ ...prev, name: undefined }));
            }}
            aria-invalid={Boolean(fieldErrors.name)}
            placeholder="e.g. Rainy Neon Alley"
            className="mt-1.5 w-full rounded-lg border border-slate-700 bg-obsidian-950 px-3 py-2 text-sm text-white placeholder-slate-500 focus:border-amber-400 focus:outline-none disabled:opacity-60"
          />
          {fieldErrors.name && (
            <p className="mt-1 text-xs text-rose-300">{fieldErrors.name}</p>
          )}
        </div>

        <div>
          <label
            htmlFor="location-prompt-tokens"
            className="block text-xs font-medium uppercase tracking-wider text-slate-400"
          >
            Prompt Tokens
          </label>
          <textarea
            id="location-prompt-tokens"
            rows={3}
            disabled={submitting}
            value={promptTokens}
            onChange={(e) => {
              setPromptTokens(e.target.value);
              setFieldErrors((prev) => ({ ...prev, prompt_tokens: undefined }));
            }}
            aria-invalid={Boolean(fieldErrors.prompt_tokens)}
            placeholder="e.g. wet cobblestone alley, holographic signs, steam vents"
            className="mt-1.5 w-full rounded-lg border border-slate-700 bg-obsidian-950 px-3 py-2 text-sm text-white placeholder-slate-500 focus:border-amber-400 focus:outline-none disabled:opacity-60"
          />
          {fieldErrors.prompt_tokens && (
            <p className="mt-1 text-xs text-rose-300">
              {fieldErrors.prompt_tokens}
            </p>
          )}
        </div>

        <div>
          <div className="flex items-center justify-between">
            <label
              htmlFor="location-scene-weight"
              className="inline-flex items-center gap-1.5 text-xs font-medium uppercase tracking-wider text-slate-400"
            >
              <SlidersHorizontal className="h-3.5 w-3.5 text-amber-400" />
              <span>Scene Weight</span>
            </label>
            <span className="rounded-md border border-amber-500/30 bg-amber-500/10 px-2 py-0.5 font-mono text-xs font-semibold text-amber-300">
              {sceneWeight.toFixed(2)}
            </span>
          </div>
          <input
            id="location-scene-weight"
            type="range"
            min={0}
            max={2}
            step={0.05}
            disabled={submitting}
            value={sceneWeight}
            onChange={(e) => setSceneWeight(Number(e.target.value))}
            className="mt-2 w-full accent-amber-400 disabled:opacity-60"
          />
          <div className="mt-1 flex justify-between text-[11px] text-slate-500">
            <span>0.00 (Loose)</span>
            <span>0.65 (Default)</span>
            <span>2.00 (Locked)</span>
          </div>
        </div>

        <div>
          <label
            htmlFor="location-anchor-image"
            className="block text-xs font-medium uppercase tracking-wider text-slate-400"
          >
            Anchor Image
          </label>

          <label
            htmlFor="location-anchor-image"
            className="mt-1.5 flex cursor-pointer flex-col items-center justify-center rounded-xl border border-dashed border-slate-700 bg-obsidian-950/70 px-4 py-5 text-center transition hover:border-amber-400/60 hover:bg-obsidian-950"
          >
            <Upload className="h-5 w-5 text-slate-400" />
            <span className="mt-2 text-xs font-medium text-slate-200">
              {file ? file.name : "Choose PNG, JPEG, or WebP scene anchor"}
            </span>
            <span className="mt-0.5 text-[11px] text-slate-500">
              Single reference frame for environment conditioning
            </span>
            <input
              ref={fileInputRef}
              id="location-anchor-image"
              type="file"
              disabled={submitting}
              accept="image/png,image/jpeg,image/webp"
              onChange={handleFileChange}
              aria-invalid={Boolean(fieldErrors.file)}
              className="sr-only"
            />
          </label>

          {fieldErrors.file && (
            <p className="mt-1 text-xs text-rose-300">{fieldErrors.file}</p>
          )}

          {file && (
            <div className="relative mt-3 overflow-hidden rounded-xl border border-slate-800 bg-obsidian-950">
              {previewUrl ? (
                <img
                  src={previewUrl}
                  alt={`Preview ${file.name}`}
                  className="h-36 w-full object-cover"
                />
              ) : (
                <div className="flex h-24 items-center justify-center px-3 text-xs text-slate-400">
                  {file.name}
                </div>
              )}
              <button
                type="button"
                disabled={submitting}
                onClick={handleClearFile}
                aria-label={`Remove ${file.name}`}
                className="absolute right-2 top-2 rounded-md bg-obsidian-950/80 p-1.5 text-slate-300 transition hover:bg-rose-600 hover:text-white"
              >
                <Trash2 className="h-3.5 w-3.5" />
              </button>
            </div>
          )}
        </div>

        {submitError && (
          <div
            role="alert"
            className="rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-200"
          >
            {submitError}
          </div>
        )}

        <button
          type="submit"
          disabled={submitting}
          aria-busy={submitting}
          className="inline-flex w-full items-center justify-center gap-2 rounded-lg bg-amber-500 px-4 py-2.5 text-sm font-semibold text-obsidian-950 shadow-sm transition hover:bg-amber-400 disabled:cursor-not-allowed disabled:opacity-60"
        >
          {submitting && <Loader2 className="h-4 w-4 animate-spin" />}
          <span>{submitting ? "Creating..." : "Create Location"}</span>
        </button>
      </form>
    </section>
  );
}
