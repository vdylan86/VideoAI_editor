"use client";

import React from "react";
import type { LucideIcon } from "lucide-react";

export const UI = {
  card: "rounded-2xl border border-slate-800 bg-obsidian-900 p-5",
  label: "block text-xs font-medium uppercase tracking-wider text-slate-400",
  input: "mt-1.5 w-full rounded-lg border border-slate-700 bg-obsidian-950 px-3 py-2 text-sm text-white placeholder-slate-500 focus:border-amber-400 focus:outline-none disabled:opacity-60",
  compactInput: "mt-1 w-full rounded-lg border border-slate-700 bg-obsidian-950 px-3 py-2 text-sm text-white placeholder-slate-500 focus:border-amber-400 focus:outline-none",
  btnPrimary: "inline-flex items-center justify-center gap-2 rounded-lg bg-amber-500 px-4 py-2 text-sm font-semibold text-obsidian-950 shadow-sm transition hover:bg-amber-400 disabled:cursor-not-allowed disabled:opacity-60",
  btnSecondary: "inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-obsidian-850 px-3 py-1.5 text-xs font-medium text-slate-300 transition hover:border-slate-600 hover:text-white disabled:cursor-not-allowed disabled:opacity-45",
  btnDanger: "inline-flex items-center gap-1.5 rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-1.5 text-xs font-medium text-rose-200 transition hover:bg-rose-500/20 disabled:cursor-not-allowed disabled:opacity-50",
} as const;

export const errMsg = (err: unknown, fallback: string) =>
  err instanceof Error ? err.message : fallback;

export function formatTimestamp(iso: string): string {
  const date = new Date(iso);
  return Number.isNaN(date.getTime())
    ? iso
    : date.toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

export function Field({
  label,
  htmlFor,
  error,
  children,
}: {
  label: string;
  htmlFor: string;
  error?: string;
  children: React.ReactNode;
}) {
  return (
    <div>
      <label htmlFor={htmlFor} className={UI.label}>{label}</label>
      {children}
      {error && <p className="mt-1 text-xs text-rose-300">{error}</p>}
    </div>
  );
}

export function ErrorAlert({ message, onRetry, className = "rounded-xl px-4 py-3 text-sm" }: { message: string; onRetry?: () => void; className?: string }) {
  return (
    <div role="alert" className={`flex items-center justify-between border border-rose-500/30 bg-rose-500/10 text-rose-200 ${className}`}>
      <span>{message}</span>
      {onRetry && (
        <button type="button" onClick={onRetry} className="rounded-md border border-rose-500/40 px-2.5 py-1 text-xs font-medium hover:bg-rose-500/20">
          Retry
        </button>
      )}
    </div>
  );
}

export function EmptyState({
  icon: Icon,
  title,
  description,
  action,
  className = "rounded-2xl px-6 py-16",
}: {
  icon: LucideIcon;
  title: string;
  description: string;
  action?: React.ReactNode;
  className?: string;
}) {
  return (
    <div className={`border border-dashed border-slate-800 bg-obsidian-900/50 text-center ${className}`}>
      <Icon className="mx-auto h-9 w-9 text-slate-600" />
      <h2 className="mt-3 text-base font-semibold text-slate-200">{title}</h2>
      <p className="mx-auto mt-1 max-w-md text-sm text-slate-400">{description}</p>
      {action}
    </div>
  );
}

export function ProgressBar({ label, progress, running = true, heightClass = "h-2", trackClass = "bg-obsidian-800" }: { label?: string; progress: number; running?: boolean; heightClass?: string; trackClass?: string }) {
  const pct = Math.max(0, Math.min(100, Math.round(progress * 100)));
  return (
    <div role={label ? "progressbar" : undefined} aria-label={label} aria-valuemin={label ? 0 : undefined} aria-valuemax={label ? 100 : undefined} aria-valuenow={label ? pct : undefined} className={`${heightClass} w-full overflow-hidden rounded-full ${trackClass}`}>
      <div className={`h-full transition-all duration-300 ${running ? "bg-amber-400" : "bg-slate-600"}`} style={{ width: `${Math.max(4, pct)}%` }} />
    </div>
  );
}
