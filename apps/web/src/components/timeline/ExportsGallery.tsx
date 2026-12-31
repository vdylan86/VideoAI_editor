"use client";

import React from "react";
import { Download, Film } from "lucide-react";
import { mediaUrl } from "@/lib/api";
import type { ExportRead } from "@/lib/types";

function formatTimestamp(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export interface ExportsGalleryProps {
  exportsList: ExportRead[];
}

export function ExportsGallery({ exportsList }: ExportsGalleryProps) {
  return (
    <section
      aria-label="Exports Gallery"
      className="rounded-2xl border border-slate-800 bg-obsidian-900 p-5 space-y-4"
    >
      <div className="flex items-center justify-between border-b border-slate-800 pb-4">
        <div>
          <h2 className="text-base font-semibold text-white">
            Exports &amp; Final Film Player
          </h2>
          <p className="mt-1 text-xs text-slate-400">
            Completed 1080p MP4 renders appear here automatically as exports
            finish.
          </p>
        </div>
        <span className="rounded-full border border-slate-800 bg-obsidian-950 px-2.5 py-1 text-xs font-medium text-slate-300">
          {exportsList.length}{" "}
          {exportsList.length === 1 ? "export" : "exports"}
        </span>
      </div>

      {exportsList.length === 0 ? (
        <div className="rounded-xl border border-dashed border-slate-800 bg-obsidian-950/60 px-6 py-12 text-center">
          <Film className="mx-auto h-8 w-8 text-slate-600" />
          <p className="mt-3 text-sm font-medium text-slate-200">
            No exported films yet
          </p>
          <p className="mt-1 text-xs text-slate-400">
            Select animated shots and click Export 1080p Film to generate your
            first master video.
          </p>
        </div>
      ) : (
        <div className="grid gap-5 lg:grid-cols-2">
          {exportsList.map((exp, idx) => {
            const videoSrc = mediaUrl(exp.output_path);
            const shotCount = exp.shot_ids.length;

            return (
              <article
                key={exp.id}
                data-testid="export-card"
                className={`overflow-hidden rounded-xl border bg-obsidian-950 ${
                  idx === 0
                    ? "border-amber-500/40 lg:col-span-2"
                    : "border-slate-800"
                }`}
              >
                <div className="bg-black">
                  <video
                    controls
                    preload="metadata"
                    src={videoSrc}
                    className="aspect-video w-full bg-black"
                  />
                </div>

                <div className="flex flex-wrap items-center justify-between gap-3 p-4">
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      {idx === 0 && (
                        <span className="rounded-full border border-amber-500/40 bg-amber-500/15 px-2 py-0.5 text-[11px] font-semibold text-amber-300">
                          Latest Export
                        </span>
                      )}
                      <span className="rounded-md border border-slate-800 bg-obsidian-900 px-2 py-0.5 text-xs font-medium text-slate-200">
                        {exp.resolution}
                      </span>
                      <span className="rounded-md border border-slate-800 bg-obsidian-900 px-2 py-0.5 text-xs font-medium text-slate-200">
                        {exp.fps} fps
                      </span>
                      <span className="text-xs text-slate-400">
                        {shotCount} {shotCount === 1 ? "shot" : "shots"}
                      </span>
                    </div>
                    <p className="text-xs text-slate-500">
                      Exported {formatTimestamp(exp.created_at)} ·{" "}
                      <span className="font-mono">{exp.id.slice(0, 8)}</span>
                    </p>
                  </div>

                  <a
                    href={videoSrc}
                    download={`film-${exp.id.slice(0, 8)}.mp4`}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-obsidian-850 px-3.5 py-2 text-xs font-semibold text-slate-100 transition hover:border-amber-500/50 hover:bg-obsidian-800"
                  >
                    <Download className="h-3.5 w-3.5 text-amber-400" />
                    <span>Download MP4</span>
                  </a>
                </div>
              </article>
            );
          })}
        </div>
      )}
    </section>
  );
}
