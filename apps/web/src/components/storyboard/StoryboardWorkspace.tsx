"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { ArrowLeft, Clapperboard, Film, RefreshCw } from "lucide-react";
import { animateShot, approveKeyframe, createShot, deleteShot, generateKeyframe, getProject, listCharacters, listJobs, listLocations, updateShot } from "@/lib/api";
import type { AnimateShotRequest, CharacterRead, GenerateKeyframeRequest, JobRead, LocationRead, ProjectDetailRead, ShotCreate, ShotRead, ShotUpdate } from "@/lib/types";
import { selectShotOverride } from "@/store/sse";
import { useStudio } from "@/store/StudioProvider";
import { EmptyState, ErrorAlert, errMsg, UI } from "@/components/ui";
import { AddShotForm } from "./AddShotForm";
import { ShotCard } from "./ShotCard";
import { mergeProjectJobs, mergeShotWithOverride, selectLatestJobForShotFromMap } from "./shotHelpers";

export function StoryboardWorkspace({ projectId }: { projectId: string }) {
  const { state: sseState, cancelJob, clearShotOverride } = useStudio();
  const [project, setProject] = useState<ProjectDetailRead | null>(null);
  const [shots, setShots] = useState<ShotRead[]>([]);
  const [characters, setCharacters] = useState<CharacterRead[]>([]);
  const [locations, setLocations] = useState<LocationRead[]>([]);
  const [initialJobs, setInitialJobs] = useState<JobRead[]>([]);
  const [localJobsById, setLocalJobsById] = useState<Record<string, JobRead>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [reordering, setReordering] = useState(false);

  const loadWorkspace = useCallback(async () => {
    setLoading(true); setError(null);
    try {
      const [projectData, charsData, locsData, jobsData] = await Promise.all([
        getProject(projectId), listCharacters(), listLocations(), listJobs({ project_id: projectId }),
      ]);
      setProject(projectData); setShots(projectData.shots); setCharacters(charsData); setLocations(locsData); setInitialJobs(jobsData);
    } catch (err) { setError(errMsg(err, "Failed to load storyboard")); } finally { setLoading(false); }
  }, [projectId]);

  useEffect(() => { void loadWorkspace(); }, [loadWorkspace]);

  const sortedShots = useMemo(() => [...shots].sort((a, b) => a.order_index - b.order_index).map((s) => mergeShotWithOverride(s, selectShotOverride(sseState, s.id))), [shots, sseState]);
  const jobsById = useMemo(() => mergeProjectJobs(initialJobs, localJobsById, sseState.jobsById, projectId), [initialJobs, localJobsById, sseState.jobsById, projectId]);
  const nextOrderIndex = useMemo(() => (shots.length === 0 ? 0 : Math.max(...shots.map((s) => s.order_index)) + 1), [shots]);

  const handleCreateShot = async (payload: ShotCreate) => { const c = await createShot(projectId, payload); setShots((p) => [...p, c]); };
  const handleSaveShot = async (shotId: string, payload: ShotUpdate) => { const u = await updateShot(shotId, payload); setShots((p) => p.map((s) => (s.id === shotId ? u : s))); };
  const handleDeleteShot = async (shotId: string) => { await deleteShot(shotId); clearShotOverride(shotId); setShots((p) => p.filter((s) => s.id !== shotId)); };
  const handleDuplicateShot = (shot: ShotRead) => handleCreateShot({
    order_index: nextOrderIndex, prompt: shot.prompt, negative_prompt: shot.negative_prompt,
    character_id: shot.character_id, location_id: shot.location_id, camera_preset: shot.camera_preset,
    duration_sec: shot.duration_sec === 5 ? 5 : 3, seed: shot.seed,
  });

  const handleMoveShot = async (index: number, direction: -1 | 1) => {
    const targetIndex = index + direction;
    if (targetIndex < 0 || targetIndex >= sortedShots.length) return;
    const [current, swap] = [sortedShots[index], sortedShots[targetIndex]];
    const sameOrder = current.order_index === swap.order_index;
    setReordering(true); setError(null);
    try {
      const [uA, uB] = await Promise.all([
        updateShot(current.id, { order_index: sameOrder ? targetIndex : swap.order_index }),
        updateShot(swap.id, { order_index: sameOrder ? index : current.order_index }),
      ]);
      setShots((prev) => prev.map((s) => (s.id === uA.id ? uA : s.id === uB.id ? uB : s)));
    } catch (err) { setError(errMsg(err, "Failed to reorder shots")); } finally { setReordering(false); }
  };

  const triggerShotJob = async (shotId: string, pendingStatus: "keyframe_pending" | "animating", run: () => Promise<JobRead>) => {
    clearShotOverride(shotId);
    const job = await run();
    setLocalJobsById((prev) => ({ ...prev, [job.id]: job }));
    setShots((prev) => prev.map((s) => (s.id === shotId ? { ...s, status: pendingStatus } : s)));
  };

  const handleApproveKeyframe = async (shotId: string) => {
    const updated = await approveKeyframe(shotId);
    clearShotOverride(shotId);
    setShots((prev) => prev.map((s) => (s.id === shotId ? updated : s)));
  };

  const handleCancelJob = async (jobId: string) => {
    const updated = await cancelJob(jobId);
    setLocalJobsById((prev) => ({ ...prev, [updated.id]: updated }));
  };

  if (loading) {
    return (
      <div className="space-y-4">
        <div className="h-20 animate-pulse rounded-2xl border border-slate-800 bg-obsidian-900" />
        <div className="h-52 animate-pulse rounded-2xl border border-slate-800 bg-obsidian-900" />
      </div>
    );
  }

  if (error && !project) {
    return (
      <div className="space-y-4">
        <Link href="/" className="inline-flex items-center gap-1.5 text-sm text-slate-300 hover:text-white"><ArrowLeft className="h-4 w-4" /><span>Back to Projects</span></Link>
        <ErrorAlert message={error} onRetry={() => void loadWorkspace()} />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className={`${UI.card} flex flex-wrap items-start justify-between gap-4`}>
        <div className="space-y-1.5">
          <Link href="/" className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-400 transition hover:text-amber-300">
            <ArrowLeft className="h-3.5 w-3.5" /><span>Back to Projects</span>
          </Link>
          <h1 className="text-2xl font-semibold tracking-tight text-white">{project?.name ?? "Project Storyboard"}</h1>
          <p className="max-w-2xl text-sm text-slate-400">{project?.description || "No description provided."}</p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button type="button" onClick={() => void loadWorkspace()} className={`${UI.btnSecondary} py-2`}><RefreshCw className="h-3.5 w-3.5" /><span>Refresh</span></button>
          <Link href={`/projects/${projectId}/timeline`} className={UI.btnPrimary}><Film className="h-4 w-4" /><span>Timeline &amp; Export</span></Link>
        </div>
      </div>

      {error && <ErrorAlert message={error} />}
      <AddShotForm characters={characters} locations={locations} nextOrderIndex={nextOrderIndex} onCreateShot={handleCreateShot} />

      {sortedShots.length === 0 ? (
        <EmptyState icon={Clapperboard} title="No shots in this storyboard yet" description="Use the Add Shot panel above to create your first shot, bind a character or location anchor, and generate a Stage 1 keyframe." className="rounded-2xl px-6 py-14" />
      ) : (
        <div className="space-y-4">
          {sortedShots.map((shot, index) => (
            <ShotCard
              key={shot.id} shot={shot} index={index} totalShots={sortedShots.length}
              characters={characters} locations={locations}
              latestJob={selectLatestJobForShotFromMap(jobsById, shot.id)} reordering={reordering}
              onSave={handleSaveShot} onDelete={handleDeleteShot} onDuplicate={handleDuplicateShot} onMove={handleMoveShot}
              onGenerateKeyframe={(id, payload: GenerateKeyframeRequest) => triggerShotJob(id, "keyframe_pending", () => generateKeyframe(id, payload))}
              onApproveKeyframe={handleApproveKeyframe}
              onAnimate={(id, payload: AnimateShotRequest) => triggerShotJob(id, "animating", () => animateShot(id, payload))}
              onCancelJob={handleCancelJob}
            />
          ))}
        </div>
      )}
    </div>
  );
}
