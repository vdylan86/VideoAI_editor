"use client";
/* eslint-disable @next/next/no-img-element */

import React, { useEffect, useMemo, useRef, useState } from "react";
import { ImagePlus, Loader2, SlidersHorizontal, Trash2, Upload } from "lucide-react";
import type { CharacterCreateInput } from "@/lib/types";

const ACCEPTED_TYPES = new Set(["image/png", "image/jpeg", "image/webp"]);
const DEFAULT_FACE_WEIGHT = 0.85;
const MAX_REFERENCE_FILES = 5;

interface FieldErrors {
  name?: string;
  prompt_tokens?: string;
  files?: string;
}

interface PreviewItem {
  file: File;
  url: string;
}

export interface CharacterFormProps {
  onSubmit: (input: CharacterCreateInput) => Promise<void>;
}

function createPreviewUrl(file: File): string {
  if (typeof URL !== "undefined" && typeof URL.createObjectURL === "function") {
    return URL.createObjectURL(file);
  }
  return "";
}

function revokePreviewUrls(previews: PreviewItem[]): void {
  if (typeof URL === "undefined" || typeof URL.revokeObjectURL !== "function") {
    return;
  }
  for (const item of previews) {
    if (item.url) {
      URL.revokeObjectURL(item.url);
    }
  }
}

function validateCharacterFields(
  name: string,
  promptTokens: string,
  files: File[]
): FieldErrors {
  const errors: FieldErrors = {};
  if (!name.trim()) {
    errors.name = "Character name is required.";
  }
  if (!promptTokens.trim()) {
    errors.prompt_tokens = "Prompt tokens are required.";
  }
  if (files.length === 0) {
    errors.files = "Upload between 1 and 5 reference images.";
  } else if (files.length > MAX_REFERENCE_FILES) {
    errors.files = `You can upload at most ${MAX_REFERENCE_FILES} reference images.`;
  } else if (files.some((file) => file.type && !ACCEPTED_TYPES.has(file.type))) {
    errors.files = "Only PNG, JPEG, and WebP images are supported.";
  }
  return errors;
}

/** Form for uploading 1-5 reference images and creating a character identity anchor. */
export function CharacterForm({ onSubmit }: CharacterFormProps) {
  const [name, setName] = useState("");
  const [promptTokens, setPromptTokens] = useState("");
  const [faceWeight, setFaceWeight] = useState(DEFAULT_FACE_WEIGHT);
  const [files, setFiles] = useState<File[]>([]);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const previews = useMemo<PreviewItem[]>(
    () => files.map((file) => ({ file, url: createPreviewUrl(file) })),
    [files]
  );

  useEffect(() => {
    return () => {
      revokePreviewUrls(previews);
    };
  }, [previews]);

  const handleFilesChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const selected = Array.from(e.target.files ?? []);
    setFiles(selected);
    setFieldErrors((prev) => ({ ...prev, files: undefined }));
    setSubmitError(null);
  };

  const handleRemoveFile = (indexToRemove: number) => {
    setFiles((prev) => prev.filter((_, idx) => idx !== indexToRemove));
    if (fileInputRef.current) {
      fileInputRef.current.value = "";
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitError(null);

    const errors = validateCharacterFields(name, promptTokens, files);
    setFieldErrors(errors);
    if (Object.keys(errors).length > 0) {
      return;
    }

    setSubmitting(true);
    try {
      await onSubmit({
        name: name.trim(),
        prompt_tokens: promptTokens.trim(),
        face_weight: faceWeight,
        files,
      });
      setName("");
      setPromptTokens("");
      setFaceWeight(DEFAULT_FACE_WEIGHT);
      setFiles([]);
      setFieldErrors({});
      if (fileInputRef.current) {
        fileInputRef.current.value = "";
      }
    } catch (err) {
      setSubmitError(
        err instanceof Error ? err.message : "Failed to create character."
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <section
      aria-label="Create character"
      className="rounded-2xl border border-slate-800 bg-obsidian-900 p-5 shadow-xl"
    >
      <div className="mb-4 flex items-center gap-2">
        <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-amber-500/15 text-amber-400">
          <ImagePlus className="h-4 w-4" />
        </span>
        <div>
          <h2 className="text-base font-semibold text-white">New Character</h2>
          <p className="text-xs text-slate-400">
            Lock facial identity across storyboard keyframes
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
            htmlFor="character-name"
            className="block text-xs font-medium uppercase tracking-wider text-slate-400"
          >
            Character Name
          </label>
          <input
            id="character-name"
            type="text"
            maxLength={200}
            disabled={submitting}
            value={name}
            onChange={(e) => {
              setName(e.target.value);
              setFieldErrors((prev) => ({ ...prev, name: undefined }));
            }}
            aria-invalid={Boolean(fieldErrors.name)}
            placeholder="e.g. Elena Vance"
            className="mt-1.5 w-full rounded-lg border border-slate-700 bg-obsidian-950 px-3 py-2 text-sm text-white placeholder-slate-500 focus:border-amber-400 focus:outline-none disabled:opacity-60"
          />
          {fieldErrors.name && (
            <p className="mt-1 text-xs text-rose-300">{fieldErrors.name}</p>
          )}
        </div>

        <div>
          <label
            htmlFor="character-prompt-tokens"
            className="block text-xs font-medium uppercase tracking-wider text-slate-400"
          >
            Prompt Tokens
          </label>
          <textarea
            id="character-prompt-tokens"
            rows={3}
            disabled={submitting}
            value={promptTokens}
            onChange={(e) => {
              setPromptTokens(e.target.value);
              setFieldErrors((prev) => ({ ...prev, prompt_tokens: undefined }));
            }}
            aria-invalid={Boolean(fieldErrors.prompt_tokens)}
            placeholder="e.g. young woman, silver bob haircut, cyberpunk trench coat"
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
              htmlFor="character-face-weight"
              className="inline-flex items-center gap-1.5 text-xs font-medium uppercase tracking-wider text-slate-400"
            >
              <SlidersHorizontal className="h-3.5 w-3.5 text-amber-400" />
              <span>Face Weight</span>
            </label>
            <span className="rounded-md border border-amber-500/30 bg-amber-500/10 px-2 py-0.5 font-mono text-xs font-semibold text-amber-300">
              {faceWeight.toFixed(2)}
            </span>
          </div>
          <input
            id="character-face-weight"
            type="range"
            min={0}
            max={2}
            step={0.05}
            disabled={submitting}
            value={faceWeight}
            onChange={(e) => setFaceWeight(Number(e.target.value))}
            className="mt-2 w-full accent-amber-400 disabled:opacity-60"
          />
          <div className="mt-1 flex justify-between text-[11px] text-slate-500">
            <span>0.00 (Subtle)</span>
            <span>0.85 (Default)</span>
            <span>2.00 (Strict)</span>
          </div>
        </div>

        <div>
          <div className="flex items-center justify-between">
            <label
              htmlFor="character-images"
              className="block text-xs font-medium uppercase tracking-wider text-slate-400"
            >
              Reference Images (1–5)
            </label>
            <span className="text-[11px] text-slate-400">
              {files.length} / {MAX_REFERENCE_FILES} selected
            </span>
          </div>

          <label
            htmlFor="character-images"
            className="mt-1.5 flex cursor-pointer flex-col items-center justify-center rounded-xl border border-dashed border-slate-700 bg-obsidian-950/70 px-4 py-5 text-center transition hover:border-amber-400/60 hover:bg-obsidian-950"
          >
            <Upload className="h-5 w-5 text-slate-400" />
            <span className="mt-2 text-xs font-medium text-slate-200">
              Choose PNG, JPEG, or WebP portraits
            </span>
            <span className="mt-0.5 text-[11px] text-slate-500">
              Upload 1 to 5 clear angles for IP-Adapter face lock
            </span>
            <input
              ref={fileInputRef}
              id="character-images"
              type="file"
              multiple
              disabled={submitting}
              accept="image/png,image/jpeg,image/webp"
              onChange={handleFilesChange}
              aria-invalid={Boolean(fieldErrors.files)}
              className="sr-only"
            />
          </label>

          {fieldErrors.files && (
            <p className="mt-1 text-xs text-rose-300">{fieldErrors.files}</p>
          )}

          {previews.length > 0 && (
            <div className="mt-3 grid grid-cols-3 gap-2">
              {previews.map((item, idx) => (
                <div
                  key={`${item.file.name}-${idx}`}
                  className="group relative overflow-hidden rounded-lg border border-slate-800 bg-obsidian-950"
                >
                  {item.url ? (
                    <img
                      src={item.url}
                      alt={`Preview ${item.file.name}`}
                      className="h-20 w-full object-cover"
                    />
                  ) : (
                    <div className="flex h-20 items-center justify-center px-1 text-center text-[11px] text-slate-400">
                      {item.file.name}
                    </div>
                  )}
                  <button
                    type="button"
                    disabled={submitting}
                    onClick={() => handleRemoveFile(idx)}
                    aria-label={`Remove ${item.file.name}`}
                    className="absolute right-1 top-1 rounded-md bg-obsidian-950/80 p-1 text-slate-300 opacity-90 transition hover:bg-rose-600 hover:text-white"
                  >
                    <Trash2 className="h-3 w-3" />
                  </button>
                </div>
              ))}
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
          <span>{submitting ? "Creating..." : "Create Character"}</span>
        </button>
      </form>
    </section>
  );
}
