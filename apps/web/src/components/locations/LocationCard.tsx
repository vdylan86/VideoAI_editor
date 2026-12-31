"use client";
/* eslint-disable @next/next/no-img-element */

import React from "react";
import { Loader2, Trash2 } from "lucide-react";
import { mediaUrl } from "@/lib/api";
import type { LocationRead } from "@/lib/types";

export interface LocationCardProps {
  location: LocationRead;
  deleting: boolean;
  onDelete: (locationId: string) => void;
}

/** Gallery card displaying a location's anchor image, tokens, scene weight, and delete action. */
export function LocationCard({
  location,
  deleting,
  onDelete,
}: LocationCardProps) {
  return (
    <article className="flex flex-col justify-between rounded-2xl border border-slate-800 bg-obsidian-900 p-4 transition hover:border-slate-700">
      <div className="space-y-3">
        <div className="overflow-hidden rounded-xl border border-slate-800 bg-obsidian-950">
          <img
            src={mediaUrl(location.anchor_image_path)}
            alt={`${location.name} anchor`}
            className="h-40 w-full object-cover"
          />
        </div>

        <div className="flex items-start justify-between gap-2">
          <h3 className="text-base font-semibold text-white">
            {location.name}
          </h3>
          <span className="shrink-0 rounded-full border border-amber-500/30 bg-amber-500/10 px-2.5 py-0.5 font-mono text-xs font-medium text-amber-300">
            Scene {location.scene_weight.toFixed(2)}
          </span>
        </div>

        <p className="rounded-lg border border-slate-800/80 bg-obsidian-950/70 px-3 py-2 text-xs leading-relaxed text-slate-300">
          {location.prompt_tokens}
        </p>
      </div>

      <div className="mt-4 flex items-center justify-between border-t border-slate-800/80 pt-3">
        <span className="font-mono text-[11px] text-slate-500">
          {location.id.slice(0, 8)}
        </span>

        <button
          type="button"
          disabled={deleting}
          onClick={() => onDelete(location.id)}
          aria-label={`Delete location ${location.name}`}
          className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-1.5 text-xs font-medium text-rose-200 transition hover:bg-rose-500/20 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {deleting ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
          ) : (
            <Trash2 className="h-3.5 w-3.5" />
          )}
          <span>{deleting ? "Deleting..." : "Delete"}</span>
        </button>
      </div>
    </article>
  );
}
