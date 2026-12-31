"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { ArrowRight, Clapperboard, Film, FolderPlus, Loader2, Trash2, X } from "lucide-react";
import { createProject, deleteProject, listProjects } from "@/lib/api";
import type { ProjectRead } from "@/lib/types";
import { EmptyState, ErrorAlert, errMsg, Field, formatTimestamp, UI } from "@/components/ui";

export default function ProjectsDashboardPage() {
  const [projects, setProjects] = useState<ProjectRead[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [showCreate, setShowCreate] = useState(false);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);

  const loadProjects = useCallback(async () => {
    setLoading(true); setError(null);
    try { setProjects(await listProjects()); } catch (err) { setError(errMsg(err, "Failed to load projects")); } finally { setLoading(false); }
  }, []);

  useEffect(() => { void loadProjects(); }, [loadProjects]);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = name.trim();
    if (!trimmed) return setCreateError("Project name is required.");
    setCreating(true); setCreateError(null);
    try {
      const created = await createProject({ name: trimmed, description: description.trim() });
      setProjects((prev) => [created, ...prev]);
      setName(""); setDescription(""); setShowCreate(false);
    } catch (err) { setCreateError(errMsg(err, "Failed to create project")); } finally { setCreating(false); }
  };

  const handleDelete = async (projectId: string) => {
    setDeletingId(projectId); setError(null);
    try {
      await deleteProject(projectId);
      setProjects((prev) => prev.filter((p) => p.id !== projectId));
      setConfirmDeleteId(null);
    } catch (err) { setError(errMsg(err, "Failed to delete project")); } finally { setDeletingId(null); }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-white">Studio Projects</h1>
          <p className="mt-1 text-sm text-slate-400">Organize storyboards, cast consistent characters, generate keyframes, and assemble Wan 2.2 shots.</p>
        </div>
        <button type="button" onClick={() => { setShowCreate(true); setCreateError(null); }} className={UI.btnPrimary}>
          <FolderPlus className="h-4 w-4" /><span>New Project</span>
        </button>
      </div>

      {error && <ErrorAlert message={error} onRetry={() => void loadProjects()} />}

      {showCreate && (
        <div className="rounded-2xl border border-slate-700 bg-obsidian-900 p-5 shadow-xl">
          <div className="mb-4 flex items-center justify-between">
            <h2 className="text-base font-semibold text-white">Create New Project</h2>
            <button type="button" onClick={() => setShowCreate(false)} className="rounded-md p-1 text-slate-400 hover:bg-obsidian-800 hover:text-white" aria-label="Close create project form">
              <X className="h-4 w-4" />
            </button>
          </div>
          <form onSubmit={(e) => void handleCreate(e)} className="space-y-4">
            <Field label="Project Name" htmlFor="project-name">
              <input id="project-name" type="text" required maxLength={200} value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Neon Alley Chase" className={UI.input} />
            </Field>
            <Field label="Description" htmlFor="project-description">
              <textarea id="project-description" rows={3} value={description} onChange={(e) => setDescription(e.target.value)} placeholder="Brief visual direction, mood, or scene sequence notes..." className={UI.input} />
            </Field>
            {createError && <p className="text-xs text-rose-300">{createError}</p>}
            <div className="flex items-center justify-end gap-2">
              <button type="button" onClick={() => setShowCreate(false)} className="rounded-lg border border-slate-700 px-3.5 py-2 text-sm text-slate-300 hover:bg-obsidian-800">Cancel</button>
              <button type="submit" disabled={creating} className={UI.btnPrimary}>
                {creating && <Loader2 className="h-4 w-4 animate-spin" />}<span>Create Project</span>
              </button>
            </div>
          </form>
        </div>
      )}

      {loading ? (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {[1, 2, 3].map((i) => <div key={i} className="h-44 animate-pulse rounded-2xl border border-slate-800 bg-obsidian-900/70 p-5" />)}
        </div>
      ) : projects.length === 0 ? (
        <EmptyState
          icon={Clapperboard} title="No projects yet"
          description="Create your first video project to compose shots, bind character & location consistency anchors, and export assembled scenes."
          action={<button type="button" onClick={() => setShowCreate(true)} className={`${UI.btnPrimary} mt-5`}><FolderPlus className="h-4 w-4" /><span>Create First Project</span></button>}
        />
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {projects.map((project) => {
            const confirming = confirmDeleteId === project.id;
            const deleting = deletingId === project.id;
            return (
              <article key={project.id} className="group flex flex-col justify-between rounded-2xl border border-slate-800 bg-obsidian-900 p-5 transition hover:border-slate-700">
                <div>
                  <div className="flex items-start justify-between gap-2">
                    <Link href={`/projects/${project.id}`} className="text-base font-semibold text-white transition group-hover:text-amber-300">{project.name}</Link>
                    {confirming ? (
                      <div className="flex items-center gap-1">
                        <button type="button" disabled={deleting} onClick={() => void handleDelete(project.id)} className="rounded-md bg-rose-600 px-2 py-1 text-xs font-medium text-white hover:bg-rose-500 disabled:opacity-50">{deleting ? "..." : "Confirm"}</button>
                        <button type="button" onClick={() => setConfirmDeleteId(null)} className="rounded-md border border-slate-700 px-2 py-1 text-xs text-slate-300 hover:bg-obsidian-800">Keep</button>
                      </div>
                    ) : (
                      <button type="button" onClick={() => setConfirmDeleteId(project.id)} className="rounded-md p-1.5 text-slate-500 transition hover:bg-rose-500/10 hover:text-rose-400" aria-label={`Delete project ${project.name}`} title="Delete project">
                        <Trash2 className="h-4 w-4" />
                      </button>
                    )}
                  </div>
                  <p className="mt-2 line-clamp-3 text-sm text-slate-400">{project.description || "No description provided."}</p>
                </div>

                <div className="mt-5 space-y-3 border-t border-slate-800/80 pt-3">
                  <div className="flex items-center justify-between text-[11px] text-slate-500">
                    <span>Updated {formatTimestamp(project.updated_at)}</span>
                    <span className="font-mono">{project.id.slice(0, 8)}</span>
                  </div>
                  <div className="flex items-center gap-2">
                    <Link href={`/projects/${project.id}`} className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg bg-obsidian-800 px-3 py-1.5 text-xs font-medium text-slate-100 transition hover:bg-amber-500 hover:text-obsidian-950">
                      <span>Storyboard</span><ArrowRight className="h-3.5 w-3.5" />
                    </Link>
                    <Link href={`/projects/${project.id}/timeline`} className={UI.btnSecondary}><Film className="h-3.5 w-3.5" /><span>Timeline</span></Link>
                  </div>
                </div>
              </article>
            );
          })}
        </div>
      )}
    </div>
  );
}
