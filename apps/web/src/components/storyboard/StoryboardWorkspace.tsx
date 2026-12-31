"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { ArrowLeft, Clapperboard, Film, RefreshCw } from "lucide-react";
import {
  animateShot,
  approveKeyframe,
  createShot,
  deleteShot,
  generateKeyframe,
  getProject,
  listCharacters,
  listJobs,
  listLocations,
  updateShot,
} from "@/lib/api";
import type {
  AnimateShotRequest,
  CharacterRead,
  GenerateKeyframeRequest,
  JobRead,
  LocationRead,
  ProjectDetailRead,
  ShotCreate,
  ShotRead,
  ShotUpdate,
} from "@/lib/types";
import { selectShotOverride } from "@/store/sse";
import { useStudio } from "@/store/StudioProvider";
import { AddShotForm } from "./AddShotForm";
import { ShotCard } from "./ShotCard";
import {
  mergeProjectJobs,
  mergeShotWithOverride,
  selectLatestJobForShotFromMap,
} from "./shotHelpers";

interface StoryboardWorkspaceProps {
  projectId: string;
}

export function StoryboardWorkspace({ projectId }: StoryboardWorkspaceProps) {
  const { state: sseState, cancelJob, clearShotOverride } = useStudio();

  const [project, setProject] = useState<ProjectDetailRead | null>(null);
  const [shots, setShots] = useState<ShotRead[]>([]);
  const [characters, setCharacters] = useState<CharacterRead[]>([]);
  const [locations, setLocations] = useState<LocationRead[]>([]);
  const [initialJobs, setInitialJobs] = useState<JobRead[]>([]);
  const [localJobsById, setLocalJobsById] = useState<Record<string, JobRead>>(
    {}
  );

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [reordering, setReordering] = useState(false);

  const loadWorkspace = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [projectData, charsData, locsData, jobsData] = await Promise.all([
        getProject(projectId),
        listCharacters(),
        listLocations(),
        listJobs({ project_id: projectId }),
      ]);
      setProject(projectData);
      setShots(projectData.shots);
      setCharacters(charsData);
      setLocations(locsData);
      setInitialJobs(jobsData);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to load storyboard"
      );
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    void loadWorkspace();
  }, [loadWorkspace]);

  const sortedEffectiveShots = useMemo(() => {
    return [...shots]
      .sort((a, b) => a.order_index - b.order_index)
      .map((shot) =>
        mergeShotWithOverride(shot, selectShotOverride(sseState, shot.id))
      );
  }, [shots, sseState]);

  const jobsById = useMemo(
    () =>
      mergeProjectJobs(
        initialJobs,
        localJobsById,
        sseState.jobsById,
        projectId
      ),
    [initialJobs, localJobsById, sseState.jobsById, projectId]
  );

  const nextOrderIndex = useMemo(() => {
    if (shots.length === 0) return 0;
    return Math.max(...shots.map((s) => s.order_index)) + 1;
  }, [shots]);

  const handleCreateShot = async (payload: ShotCreate) => {
    const created = await createShot(projectId, payload);
    setShots((prev) => [...prev, created]);
  };

  const handleSaveShot = async (shotId: string, payload: ShotUpdate) => {
    const updated = await updateShot(shotId, payload);
    setShots((prev) => prev.map((s) => (s.id === shotId ? updated : s)));
  };

  const handleDeleteShot = async (shotId: string) => {
    await deleteShot(shotId);
    clearShotOverride(shotId);
    setShots((prev) => prev.filter((s) => s.id !== shotId));
  };

  const handleDuplicateShot = async (shot: ShotRead) => {
    const duplicated = await createShot(projectId, {
      order_index: nextOrderIndex,
      prompt: shot.prompt,
      negative_prompt: shot.negative_prompt,
      character_id: shot.character_id,
      location_id: shot.location_id,
      camera_preset: shot.camera_preset,
      duration_sec: shot.duration_sec === 5 ? 5 : 3,
      seed: shot.seed,
    });
    setShots((prev) => [...prev, duplicated]);
  };

  const handleMoveShot = async (index: number, direction: -1 | 1) => {
    const targetIndex = index + direction;
    if (targetIndex < 0 || targetIndex >= sortedEffectiveShots.length) {
      return;
    }

    const currentShot = sortedEffectiveShots[index];
    const swapShot = sortedEffectiveShots[targetIndex];
    const currentOrder =
      currentShot.order_index === swapShot.order_index
        ? index
        : currentShot.order_index;
    const swapOrder =
      currentShot.order_index === swapShot.order_index
        ? targetIndex
        : swapShot.order_index;

    setReordering(true);
    setError(null);
    try {
      const [updatedCurrent, updatedSwap] = await Promise.all([
        updateShot(currentShot.id, { order_index: swapOrder }),
        updateShot(swapShot.id, { order_index: currentOrder }),
      ]);
      setShots((prev) =>
        prev.map((s) => {
          if (s.id === updatedCurrent.id) return updatedCurrent;
          if (s.id === updatedSwap.id) return updatedSwap;
          return s;
        })
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to reorder shots");
    } finally {
      setReordering(false);
    }
  };

  const handleGenerateKeyframe = async (
    shotId: string,
    payload: GenerateKeyframeRequest
  ) => {
    clearShotOverride(shotId);
    const job = await generateKeyframe(shotId, payload);
    setLocalJobsById((prev) => ({ ...prev, [job.id]: job }));
    setShots((prev) =>
      prev.map((s) =>
        s.id === shotId ? { ...s, status: "keyframe_pending" } : s
      )
    );
  };

  const handleApproveKeyframe = async (shotId: string) => {
    const updated = await approveKeyframe(shotId);
    clearShotOverride(shotId);
    setShots((prev) => prev.map((s) => (s.id === shotId ? updated : s)));
  };

  const handleAnimateShot = async (
    shotId: string,
    payload: AnimateShotRequest
  ) => {
    clearShotOverride(shotId);
    const job = await animateShot(shotId, payload);
    setLocalJobsById((prev) => ({ ...prev, [job.id]: job }));
    setShots((prev) =>
      prev.map((s) => (s.id === shotId ? { ...s, status: "animating" } : s))
    );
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
        <Link
          href="/"
          className="inline-flex items-center gap-1.5 text-sm text-slate-300 hover:text-white"
        >
          <ArrowLeft className="h-4 w-4" />
          <span>Back to Projects</span>
        </Link>
        <div
          role="alert"
          className="flex items-center justify-between rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-sm text-rose-200"
        >
          <span>{error}</span>
          <button
            type="button"
            onClick={() => void loadWorkspace()}
            className="rounded-md border border-rose-500/40 px-3 py-1 text-xs font-medium hover:bg-rose-500/20"
          >
            Retry
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Top Bar */}
      <div className="flex flex-wrap items-start justify-between gap-4 rounded-2xl border border-slate-800 bg-obsidian-900 p-5">
        <div className="space-y-1.5">
          <Link
            href="/"
            className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-400 transition hover:text-amber-300"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            <span>Back to Projects</span>
          </Link>
          <h1 className="text-2xl font-semibold tracking-tight text-white">
            {project?.name ?? "Project Storyboard"}
          </h1>
          <p className="max-w-2xl text-sm text-slate-400">
            {project?.description || "No description provided."}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => void loadWorkspace()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-obsidian-850 px-3 py-2 text-xs font-medium text-slate-300 transition hover:border-slate-600 hover:text-white"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            <span>Refresh</span>
          </button>

          <Link
            href={`/projects/${projectId}/timeline`}
            className="inline-flex items-center gap-2 rounded-lg bg-amber-500 px-4 py-2 text-sm font-semibold text-obsidian-950 shadow-sm transition hover:bg-amber-400"
          >
            <Film className="h-4 w-4" />
            <span>Timeline &amp; Export</span>
          </Link>
        </div>
      </div>

      {error && (
        <div
          role="alert"
          className="rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-sm text-rose-200"
        >
          {error}
        </div>
      )}

      <AddShotForm
        characters={characters}
        locations={locations}
        nextOrderIndex={nextOrderIndex}
        onCreateShot={handleCreateShot}
      />

      {sortedEffectiveShots.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-slate-800 bg-obsidian-900/50 px-6 py-14 text-center">
          <Clapperboard className="mx-auto h-10 w-10 text-slate-600" />
          <h2 className="mt-3 text-base font-semibold text-slate-200">
            No shots in this storyboard yet
          </h2>
          <p className="mx-auto mt-1 max-w-md text-sm text-slate-400">
            Use the Add Shot panel above to create your first shot, bind a
            character or location anchor, and generate a Stage 1 keyframe.
          </p>
        </div>
      ) : (
        <div className="space-y-4">
          {sortedEffectiveShots.map((shot, index) => (
            <ShotCard
              key={shot.id}
              shot={shot}
              index={index}
              totalShots={sortedEffectiveShots.length}
              characters={characters}
              locations={locations}
              latestJob={selectLatestJobForShotFromMap(jobsById, shot.id)}
              reordering={reordering}
              onSave={handleSaveShot}
              onDelete={handleDeleteShot}
              onDuplicate={handleDuplicateShot}
              onMove={handleMoveShot}
              onGenerateKeyframe={handleGenerateKeyframe}
              onApproveKeyframe={handleApproveKeyframe}
              onAnimate={handleAnimateShot}
              onCancelJob={handleCancelJob}
            />
          ))}
        </div>
      )}
    </div>
  );
}
