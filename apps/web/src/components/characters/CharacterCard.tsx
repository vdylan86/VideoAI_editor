"use client";
/* eslint-disable @next/next/no-img-element */

import React from "react";
import { Loader2, Trash2 } from "lucide-react";
import { mediaUrl } from "@/lib/api";
import type { CharacterRead } from "@/lib/types";

export interface CharacterCardProps {
  character: CharacterRead;
  deleting: boolean;
  onDelete: (characterId: string) => void;
}

/** Gallery card displaying a character's reference thumbnails, tokens, face weight, and delete action. */
export function CharacterCard({
  character,
  deleting,
  onDelete,
}: CharacterCardProps) {
  return (
    <article className="flex flex-col justify-between rounded-2xl border border-slate-800 bg-obsidian-900 p-4 transition hover:border-slate-700">
      <div className="space-y-3">
        <div
          className={`grid gap-2 ${
            character.reference_paths.length === 1
              ? "grid-cols-1"
              : "grid-cols-2"
          }`}
        >
          {character.reference_paths.map((relPath, idx) => (
            <div
              key={`${character.id}-ref-${idx}`}
              className="overflow-hidden rounded-xl border border-slate-800 bg-obsidian-950"
            >
              <img
                src={mediaUrl(relPath)}
                alt={`${character.name} reference ${idx + 1}`}
                className="h-32 w-full object-cover"
              />
            </div>
          ))}
        </div>

        <div className="flex items-start justify-between gap-2">
          <h3 className="text-base font-semibold text-white">
            {character.name}
          </h3>
          <span className="shrink-0 rounded-full border border-amber-500/30 bg-amber-500/10 px-2.5 py-0.5 font-mono text-xs font-medium text-amber-300">
            Face {character.face_weight.toFixed(2)}
          </span>
        </div>

        <p className="rounded-lg border border-slate-800/80 bg-obsidian-950/70 px-3 py-2 text-xs leading-relaxed text-slate-300">
          {character.prompt_tokens}
        </p>
      </div>

      <div className="mt-4 flex items-center justify-between border-t border-slate-800/80 pt-3">
        <span className="font-mono text-[11px] text-slate-500">
          {character.reference_paths.length} ref
          {character.reference_paths.length === 1 ? "" : "s"}
        </span>

        <button
          type="button"
          disabled={deleting}
          onClick={() => onDelete(character.id)}
          aria-label={`Delete character ${character.name}`}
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
