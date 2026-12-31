"use client";
/* eslint-disable @next/next/no-img-element */

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ImagePlus, Loader2, SlidersHorizontal, Trash2, Upload, type LucideIcon } from "lucide-react";
import { mediaUrl } from "@/lib/api";
import type { AssetBase } from "@/lib/types";
import { EmptyState, ErrorAlert, errMsg, Field, UI } from "@/components/ui";

const ACCEPTED_TYPES = new Set(["image/png", "image/jpeg", "image/webp"]);

export interface AssetBankConfig<TItem extends AssetBase, TInput> {
  entityLabel: string; entityLower: string; pluralLower: string;
  pageTitle: string; pageDescription: string; galleryLabel: string;
  emptyTitle: string; emptyDescription: string; emptyIcon: LucideIcon;
  formAriaLabel: string; formTitle: string; formSubtitle: string;
  nameInputId: string; nameLabel: string; namePlaceholder: string;
  tokensInputId: string; tokensPlaceholder: string;
  weightInputId: string; weightLabel: string; weightBadgePrefix: string;
  defaultWeight: number; weightHints: [string, string, string];
  fileInputId: string; fileLabel: string; multipleFiles: boolean; maxFiles: number;
  dropzoneTitle: (files: File[]) => string; dropzoneSubtitle: string; missingFilesError: string; submitLabel: string;
  getImages: (item: TItem) => Array<{ path: string; alt: string }>;
  getWeight: (item: TItem) => number;
  getFooterLabel: (item: TItem) => string;
  listItems: () => Promise<TItem[]>;
  buildInput: (fields: { name: string; prompt_tokens: string; weight: number; files: File[] }) => TInput;
  createItem: (input: TInput) => Promise<TItem>;
  deleteItem: (id: string) => Promise<void>;
}

const getPreviewUrl = (file: File) =>
  typeof URL !== "undefined" && typeof URL.createObjectURL === "function" ? URL.createObjectURL(file) : "";

export function AssetBank<TItem extends AssetBase, TInput>({ config }: { config: AssetBankConfig<TItem, TInput> }) {
  const [items, setItems] = useState<TItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [promptTokens, setPromptTokens] = useState("");
  const [weight, setWeight] = useState(config.defaultWeight);
  const [files, setFiles] = useState<File[]>([]);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string | undefined>>({});
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const loadItems = useCallback(async () => {
    setLoading(true);
    setError(null);
    try { setItems(await config.listItems()); } catch (err) { setError(errMsg(err, `Failed to load ${config.pluralLower}.`)); } finally { setLoading(false); }
  }, [config]);

  useEffect(() => { void loadItems(); }, [loadItems]);

  const previews = useMemo(() => files.map((file) => ({ file, url: getPreviewUrl(file) })), [files]);
  useEffect(() => () => {
    if (typeof URL !== "undefined" && typeof URL.revokeObjectURL === "function") previews.forEach((p) => p.url && URL.revokeObjectURL(p.url));
  }, [previews]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitError(null);
    const errors: Record<string, string> = {};
    if (!name.trim()) errors.name = `${config.entityLabel} name is required.`;
    if (!promptTokens.trim()) errors.prompt_tokens = "Prompt tokens are required.";
    if (files.length === 0) errors.files = config.missingFilesError;
    else if (files.length > config.maxFiles) errors.files = `You can upload at most ${config.maxFiles} reference images.`;
    else if (files.some((f) => f.type && !ACCEPTED_TYPES.has(f.type))) errors.files = "Only PNG, JPEG, and WebP images are supported.";

    setFieldErrors(errors);
    if (Object.keys(errors).length > 0) return;

    setSubmitting(true);
    try {
      const created = await config.createItem(config.buildInput({ name: name.trim(), prompt_tokens: promptTokens.trim(), weight, files }));
      setItems((prev) => [created, ...prev]);
      setName("");
      setPromptTokens("");
      setWeight(config.defaultWeight);
      setFiles([]);
      setFieldErrors({});
      if (fileInputRef.current) fileInputRef.current.value = "";
    } catch (err) {
      setSubmitError(errMsg(err, `Failed to create ${config.entityLower}.`));
    } finally {
      setSubmitting(false);
    }
  };

  const handleDelete = async (id: string) => {
    setDeletingId(id);
    setError(null);
    try {
      await config.deleteItem(id);
      setItems((prev) => prev.filter((item) => item.id !== id));
    } catch (err) {
      setError(errMsg(err, `Failed to delete ${config.entityLower}.`));
    } finally {
      setDeletingId(null);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-white">{config.pageTitle}</h1>
          <p className="mt-1 text-sm text-slate-400">{config.pageDescription}</p>
        </div>
        <span className="rounded-full border border-slate-800 bg-obsidian-900 px-3 py-1 text-xs font-medium text-slate-300">
          {items.length} {items.length === 1 ? config.entityLower : config.pluralLower}
        </span>
      </div>

      {error && <ErrorAlert message={error} onRetry={() => void loadItems()} />}

      <div className="grid items-start gap-6 lg:grid-cols-[380px_1fr]">
        <section aria-label={config.formAriaLabel} className={`${UI.card} shadow-xl`}>
          <div className="mb-4 flex items-center gap-2">
            <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-amber-500/15 text-amber-400"><ImagePlus className="h-4 w-4" /></span>
            <div>
              <h2 className="text-base font-semibold text-white">{config.formTitle}</h2>
              <p className="text-xs text-slate-400">{config.formSubtitle}</p>
            </div>
          </div>

          <form noValidate onSubmit={(e) => void handleSubmit(e)} className="space-y-4">
            <Field label={config.nameLabel} htmlFor={config.nameInputId} error={fieldErrors.name}>
              <input id={config.nameInputId} type="text" maxLength={200} disabled={submitting} value={name} onChange={(e) => { setName(e.target.value); setFieldErrors((p) => ({ ...p, name: undefined })); }} aria-invalid={Boolean(fieldErrors.name)} placeholder={config.namePlaceholder} className={UI.input} />
            </Field>

            <Field label="Prompt Tokens" htmlFor={config.tokensInputId} error={fieldErrors.prompt_tokens}>
              <textarea id={config.tokensInputId} rows={3} disabled={submitting} value={promptTokens} onChange={(e) => { setPromptTokens(e.target.value); setFieldErrors((p) => ({ ...p, prompt_tokens: undefined })); }} aria-invalid={Boolean(fieldErrors.prompt_tokens)} placeholder={config.tokensPlaceholder} className={UI.input} />
            </Field>

            <div>
              <div className="flex items-center justify-between">
                <label htmlFor={config.weightInputId} className="inline-flex items-center gap-1.5 text-xs font-medium uppercase tracking-wider text-slate-400">
                  <SlidersHorizontal className="h-3.5 w-3.5 text-amber-400" /><span>{config.weightLabel}</span>
                </label>
                <span className="rounded-md border border-amber-500/30 bg-amber-500/10 px-2 py-0.5 font-mono text-xs font-semibold text-amber-300">{weight.toFixed(2)}</span>
              </div>
              <input id={config.weightInputId} type="range" min={0} max={2} step={0.05} disabled={submitting} value={weight} onChange={(e) => setWeight(Number(e.target.value))} className="mt-2 w-full accent-amber-400 disabled:opacity-60" />
              <div className="mt-1 flex justify-between text-[11px] text-slate-500">{config.weightHints.map((h) => <span key={h}>{h}</span>)}</div>
            </div>

            <div>
              <div className="flex items-center justify-between">
                <label htmlFor={config.fileInputId} className={UI.label}>{config.fileLabel}</label>
                {config.multipleFiles && <span className="text-[11px] text-slate-400">{files.length} / {config.maxFiles} selected</span>}
              </div>

              <label htmlFor={config.fileInputId} className="mt-1.5 flex cursor-pointer flex-col items-center justify-center rounded-xl border border-dashed border-slate-700 bg-obsidian-950/70 px-4 py-5 text-center transition hover:border-amber-400/60 hover:bg-obsidian-950">
                <Upload className="h-5 w-5 text-slate-400" />
                <span className="mt-2 text-xs font-medium text-slate-200">{config.dropzoneTitle(files)}</span>
                <span className="mt-0.5 text-[11px] text-slate-500">{config.dropzoneSubtitle}</span>
                <input ref={fileInputRef} id={config.fileInputId} type="file" multiple={config.multipleFiles} disabled={submitting} accept="image/png,image/jpeg,image/webp" onChange={(e) => {
                  const list = Array.from(e.target.files ?? []);
                  setFiles(config.multipleFiles ? list : list.slice(0, 1));
                  setFieldErrors((p) => ({ ...p, files: undefined }));
                  setSubmitError(null);
                }} aria-invalid={Boolean(fieldErrors.files)} className="sr-only" />
              </label>

              {fieldErrors.files && <p className="mt-1 text-xs text-rose-300">{fieldErrors.files}</p>}

              {previews.length > 0 && (
                <div className={`mt-3 ${config.multipleFiles ? "grid grid-cols-3 gap-2" : "space-y-2"}`}>
                  {previews.map((item, idx) => (
                    <div key={`${item.file.name}-${idx}`} className="group relative overflow-hidden rounded-lg border border-slate-800 bg-obsidian-950">
                      {item.url ? (
                        <img src={item.url} alt={`Preview ${item.file.name}`} className={`${config.multipleFiles ? "h-20" : "h-36"} w-full object-cover`} />
                      ) : (
                        <div className="flex h-20 items-center justify-center px-1 text-center text-[11px] text-slate-400">{item.file.name}</div>
                      )}
                      <button type="button" disabled={submitting} onClick={() => { setFiles((prev) => prev.filter((_, i) => i !== idx)); if (fileInputRef.current) fileInputRef.current.value = ""; }} aria-label={`Remove ${item.file.name}`} className="absolute right-1 top-1 rounded-md bg-obsidian-950/80 p-1 text-slate-300 opacity-90 transition hover:bg-rose-600 hover:text-white">
                        <Trash2 className="h-3 w-3" />
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </div>

            {submitError && <ErrorAlert message={submitError} className="rounded-lg px-3 py-2 text-xs" />}

            <button type="submit" disabled={submitting} aria-busy={submitting} className={`${UI.btnPrimary} w-full py-2.5`}>
              {submitting && <Loader2 className="h-4 w-4 animate-spin" />}
              <span>{submitting ? "Creating..." : config.submitLabel}</span>
            </button>
          </form>
        </section>

        <section aria-label={config.galleryLabel}>
          {loading ? (
            <div className="grid gap-4 sm:grid-cols-2">
              {[1, 2, 3, 4].map((i) => <div key={i} className="h-64 animate-pulse rounded-2xl border border-slate-800 bg-obsidian-900/70 p-4" />)}
            </div>
          ) : items.length === 0 ? (
            <EmptyState icon={config.emptyIcon} title={config.emptyTitle} description={config.emptyDescription} />
          ) : (
            <div className="grid gap-4 sm:grid-cols-2">
              {items.map((item) => {
                const imgs = config.getImages(item);
                const deleting = deletingId === item.id;
                return (
                  <article key={item.id} className="flex flex-col justify-between rounded-2xl border border-slate-800 bg-obsidian-900 p-4 transition hover:border-slate-700">
                    <div className="space-y-3">
                      <div className={`grid gap-2 ${imgs.length === 1 ? "grid-cols-1" : "grid-cols-2"}`}>
                        {imgs.map((img, idx) => (
                          <div key={`${item.id}-img-${idx}`} className="overflow-hidden rounded-xl border border-slate-800 bg-obsidian-950">
                            <img src={mediaUrl(img.path)} alt={img.alt} className={`${config.multipleFiles ? "h-32" : "h-40"} w-full object-cover`} />
                          </div>
                        ))}
                      </div>
                      <div className="flex items-start justify-between gap-2">
                        <h3 className="text-base font-semibold text-white">{item.name}</h3>
                        <span className="shrink-0 rounded-full border border-amber-500/30 bg-amber-500/10 px-2.5 py-0.5 font-mono text-xs font-medium text-amber-300">
                          {config.weightBadgePrefix} {config.getWeight(item).toFixed(2)}
                        </span>
                      </div>
                      <p className="rounded-lg border border-slate-800/80 bg-obsidian-950/70 px-3 py-2 text-xs leading-relaxed text-slate-300">{item.prompt_tokens}</p>
                    </div>
                    <div className="mt-4 flex items-center justify-between border-t border-slate-800/80 pt-3">
                      <span className="font-mono text-[11px] text-slate-500">{config.getFooterLabel(item)}</span>
                      <button type="button" disabled={deleting} onClick={() => void handleDelete(item.id)} aria-label={`Delete ${config.entityLower} ${item.name}`} className={UI.btnDanger}>
                        {deleting ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Trash2 className="h-3.5 w-3.5" />}
                        <span>{deleting ? "Deleting..." : "Delete"}</span>
                      </button>
                    </div>
                  </article>
                );
              })}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
