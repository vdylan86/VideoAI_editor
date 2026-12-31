"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { ArrowLeft, FolderKanban, LayoutGrid } from "lucide-react";
import { getProject, listExports, listJobs, triggerExport } from "@/lib/api";
import type { ExportRead, JobRead, ProjectDetailRead, ShotRead } from "@/lib/types";
import { selectExportsForProject, selectJobsForProject, selectShotOverride } from "@/store/sse";
import { useStudio } from "@/store/StudioProvider";
import { mergeShotWithOverride } from "@/components/storyboard/shotHelpers";
import { ErrorAlert, errMsg } from "@/components/ui";
import { ExportControlsPanel } from "./ExportControlsPanel";
import { ExportsGallery } from "./ExportsGallery";
import { isShotSelectable, TimelineShotStrip } from "./TimelineShotStrip";

export function TimelineWorkspace({ projectId }: { projectId: string }) {
  const { state, cancelJob, refreshJobs } = useStudio();
  const [project, setProject] = useState<ProjectDetailRead | null>(null);
  const [fetchedExports, setFetchedExports] = useState<ExportRead[]>([]);
  const [fetchedJobs, setFetchedJobs] = useState<JobRead[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selectedShotIds, setSelectedShotIds] = useState<string[]>([]);
  const initializedProjectRef = useRef<string | null>(null);
  const [resolution, setResolution] = useState("1920x1080");
  const [fps, setFps] = useState<24 | 30>(24);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [exportError, setExportError] = useState<string | null>(null);
  const [cancellingJobId, setCancellingJobId] = useState<string | null>(null);

  const loadTimelineData = useCallback(async () => {
    if (!projectId) return;
    setLoading(true); setError(null);
    try {
      const [projData, exportsData, jobsData] = await Promise.all([getProject(projectId), listExports(projectId), listJobs({ project_id: projectId })]);
      setProject(projData); setFetchedExports(exportsData); setFetchedJobs(jobsData);
      if (initializedProjectRef.current !== projectId) {
        initializedProjectRef.current = projectId;
        setSelectedShotIds([...projData.shots].sort((a, b) => a.order_index - b.order_index).filter(isShotSelectable).map((s) => s.id));
      }
    } catch (err) { setError(errMsg(err, "Failed to load project timeline")); } finally { setLoading(false); }
  }, [projectId]);

  useEffect(() => { initializedProjectRef.current = null; void loadTimelineData(); }, [loadTimelineData]);

  const orderedShots = useMemo<ShotRead[]>(
    () => (project ? [...project.shots].map((s) => mergeShotWithOverride(s, selectShotOverride(state, s.id))).sort((a, b) => a.order_index - b.order_index) : []),
    [project, state]
  );

  const orderedSelectedShotIds = useMemo(() => {
    const selectedSet = new Set(selectedShotIds);
    return orderedShots.filter((s) => isShotSelectable(s) && selectedSet.has(s.id)).map((s) => s.id);
  }, [orderedShots, selectedShotIds]);

  const totalSelectedDurationSec = useMemo(() => {
    const selectedSet = new Set(orderedSelectedShotIds);
    return orderedShots.filter((s) => selectedSet.has(s.id)).reduce((sum, s) => sum + s.duration_sec, 0);
  }, [orderedShots, orderedSelectedShotIds]);

  const projectExportJobs = useMemo(() => {
    const byId = new Map<string, JobRead>();
    for (const job of [...fetchedJobs, ...selectJobsForProject(state, projectId)]) if (job.stage === "stage3_export") byId.set(job.id, job);
    return Array.from(byId.values()).sort((a, b) => b.created_at.localeCompare(a.created_at));
  }, [fetchedJobs, state, projectId]);

  const activeExportJob = projectExportJobs.find((j) => j.status === "queued" || j.status === "running");
  const latestFailedJob = projectExportJobs[0]?.status === "failed" ? projectExportJobs[0] : undefined;

  const mergedExports = useMemo<ExportRead[]>(() => {
    const byId = new Map<string, ExportRead>();
    for (const exp of fetchedExports) byId.set(exp.id, exp);
    for (const live of selectExportsForProject(state, projectId)) byId.set(live.id || live.export_id, { ...live, id: live.id || live.export_id });
    return Array.from(byId.values()).sort((a, b) => b.created_at.localeCompare(a.created_at));
  }, [fetchedExports, state, projectId]);

  const handleToggleShot = useCallback((shotId: string) => setSelectedShotIds((p) => (p.includes(shotId) ? p.filter((id) => id !== shotId) : [...p, shotId])), []);

  const handleTriggerExport = useCallback(async () => {
    if (orderedSelectedShotIds.length === 0) return;
    setExportError(null); setIsSubmitting(true);
    try {
      const job = await triggerExport(projectId, { shot_ids: orderedSelectedShotIds, resolution, fps });
      setFetchedJobs((prev) => [job, ...prev.filter((item) => item.id !== job.id)]);
      void refreshJobs();
    } catch (err) { setExportError(errMsg(err, "Failed to start export job")); } finally { setIsSubmitting(false); }
  }, [orderedSelectedShotIds, projectId, resolution, fps, refreshJobs]);

  const handleCancelJob = useCallback(async (jobId: string) => {
    setExportError(null); setCancellingJobId(jobId);
    try {
      const updated = await cancelJob(jobId);
      setFetchedJobs((prev) => prev.map((item) => (item.id === updated.id ? updated : item)));
    } catch (err) { setExportError(errMsg(err, "Failed to cancel export job")); } finally { setCancellingJobId(null); }
  }, [cancelJob]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-800 pb-4">
        <div className="space-y-2">
          <nav aria-label="Breadcrumb" className="flex items-center gap-2 text-xs text-slate-400">
            <Link href="/" className="inline-flex items-center gap-1.5 rounded-md px-2 py-1 text-slate-300 transition hover:bg-obsidian-850 hover:text-white"><FolderKanban className="h-3.5 w-3.5" /><span>Projects</span></Link>
            <span className="text-slate-600">/</span>
            <Link href={`/projects/${projectId}`} className="inline-flex items-center gap-1.5 rounded-md px-2 py-1 text-slate-300 transition hover:bg-obsidian-850 hover:text-white"><ArrowLeft className="h-3.5 w-3.5" /><span>Storyboard</span></Link>
            <span className="text-slate-600">/</span>
            <span className="inline-flex items-center gap-1.5 font-medium text-amber-300"><LayoutGrid className="h-3.5 w-3.5" /><span>Timeline</span></span>
          </nav>
          <div>
            <h1 className="text-2xl font-semibold tracking-tight text-white">{project ? project.name : "Sequence Timeline"}</h1>
            {project?.description && <p className="mt-1 text-sm text-slate-400">{project.description}</p>}
          </div>
        </div>
      </div>

      {error && <ErrorAlert message={error} onRetry={() => void loadTimelineData()} />}

      {loading ? (
        <div className="space-y-4">
          <div className="h-56 animate-pulse rounded-2xl border border-slate-800 bg-obsidian-900/70" />
          <div className="h-28 animate-pulse rounded-2xl border border-slate-800 bg-obsidian-900/70" />
        </div>
      ) : (
        project && (
          <>
            <TimelineShotStrip
              projectId={projectId} shots={orderedShots} selectedShotIds={orderedSelectedShotIds} onToggleShot={handleToggleShot}
              onSelectAllAnimated={() => setSelectedShotIds(orderedShots.filter(isShotSelectable).map((s) => s.id))}
              onClearSelection={() => setSelectedShotIds([])}
            />
            <ExportControlsPanel
              selectedCount={orderedSelectedShotIds.length} totalDurationSec={totalSelectedDurationSec}
              resolution={resolution} onResolutionChange={setResolution} fps={fps} onFpsChange={setFps}
              isSubmitting={isSubmitting} activeExportJob={activeExportJob} latestFailedJob={latestFailedJob}
              exportError={exportError} cancellingJobId={cancellingJobId}
              onTriggerExport={() => void handleTriggerExport()} onCancelJob={(jobId) => void handleCancelJob(jobId)}
            />
            <ExportsGallery exportsList={mergedExports} />
          </>
        )
      )}
    </div>
  );
}
