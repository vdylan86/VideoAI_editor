import { describe, expect, it } from "vitest";
import {
  initialSseState,
  selectActiveJobs,
  selectJobsForProject,
  selectLatestExportForProject,
  selectShotOverride,
  sseReducer,
} from "@/store/sse";
import type { ExportCompleteEvent, JobRead, ShotUpdateEvent } from "@/lib/types";

const makeJob = (overrides: Partial<JobRead> = {}): JobRead => ({
  id: "job-1",
  shot_id: "shot-1",
  project_id: "proj-1",
  stage: "stage1_keyframe",
  status: "queued",
  progress: 0,
  comfy_prompt_id: null,
  error_message: null,
  started_at: null,
  completed_at: null,
  created_at: "2026-12-30T10:00:00Z",
  ...overrides,
});

describe("sseReducer", () => {
  it("tracks job_update lifecycle from queued -> running -> completed", () => {
    const queued = makeJob({ id: "job-1", status: "queued", progress: 0 });
    let state = sseReducer(initialSseState, { type: "JOB_UPDATE", job: queued });

    expect(selectActiveJobs(state)).toHaveLength(1);
    expect(selectJobsForProject(state, "proj-1")).toHaveLength(1);

    const running = makeJob({
      id: "job-1",
      status: "running",
      progress: 0.55,
      comfy_prompt_id: "prompt-abc",
      started_at: "2026-12-30T10:00:02Z",
    });
    state = sseReducer(state, { type: "JOB_UPDATE", job: running });

    expect(state.jobsById["job-1"]?.progress).toBe(0.55);
    expect(selectActiveJobs(state)[0]?.status).toBe("running");

    const completed = makeJob({
      id: "job-1",
      status: "completed",
      progress: 1,
      completed_at: "2026-12-30T10:00:15Z",
    });
    state = sseReducer(state, { type: "JOB_UPDATE", job: completed });

    expect(selectActiveJobs(state)).toHaveLength(0);
    expect(state.jobsById["job-1"]?.status).toBe("completed");
  });

  it("merges partial shot_update overrides without dropping existing media paths", () => {
    const first: ShotUpdateEvent = {
      shot_id: "shot-9",
      project_id: "proj-1",
      status: "keyframe_ready",
      start_frame_path: "shots/shot-9/start.png",
    };
    let state = sseReducer(initialSseState, { type: "SHOT_UPDATE", shot: first });

    const second: ShotUpdateEvent = {
      shot_id: "shot-9",
      project_id: "proj-1",
      status: "animated",
      base_clip_path: "shots/shot-9/clip.mp4",
    };
    state = sseReducer(state, { type: "SHOT_UPDATE", shot: second });

    const override = selectShotOverride(state, "shot-9");
    expect(override).toEqual({
      shot_id: "shot-9",
      project_id: "proj-1",
      status: "animated",
      start_frame_path: "shots/shot-9/start.png",
      base_clip_path: "shots/shot-9/clip.mp4",
    });
  });

  it("records export_complete events and exposes latest export per project", () => {
    const exp1: ExportCompleteEvent = {
      export_id: "exp-1",
      id: "exp-1",
      project_id: "proj-2",
      job_id: "job-9",
      output_path: "exports/proj-2/exp-1.mp4",
      shot_ids: ["s1", "s2"],
      resolution: "1920x1080",
      fps: 24,
      created_at: "2026-12-30T11:00:00Z",
    };
    const state = sseReducer(initialSseState, { type: "EXPORT_COMPLETE", exportEvent: exp1 });

    expect(selectLatestExportForProject(state, "proj-2")?.output_path).toBe(
      "exports/proj-2/exp-1.mp4"
    );
    expect(selectLatestExportForProject(state, "other-proj")).toBeUndefined();
  });

  it("updates connection status and hydrates jobs", () => {
    let state = sseReducer(initialSseState, {
      type: "SET_CONNECTION",
      status: "open",
    });
    expect(state.connectionStatus).toBe("open");

    state = sseReducer(state, {
      type: "HYDRATE_JOBS",
      jobs: [
        makeJob({ id: "j1", status: "queued" }),
        makeJob({ id: "j2", status: "completed" }),
      ],
    });
    expect(selectActiveJobs(state).map((j) => j.id)).toEqual(["j1"]);
  });
});
