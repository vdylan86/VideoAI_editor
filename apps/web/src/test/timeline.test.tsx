import React from "react";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import TimelinePage from "@/app/projects/[id]/timeline/page";
import { StudioProvider } from "@/store/StudioProvider";
import * as api from "@/lib/api";
import type {
  ExportCompleteEvent,
  ExportRead,
  JobRead,
  ProjectDetailRead,
  ShotRead,
} from "@/lib/types";

vi.mock("next/navigation", () => ({
  useParams: () => ({ id: "proj-1" }),
}));

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return {
    ...actual,
    getProject: vi.fn(),
    listExports: vi.fn(),
    listJobs: vi.fn(),
    triggerExport: vi.fn(),
    cancelJob: vi.fn(),
  };
});

class MockEventSource {
  static instances: MockEventSource[] = [];
  url: string;
  onopen: ((ev: Event) => void) | null = null;
  onerror: ((ev: Event) => void) | null = null;
  private listeners = new Map<string, Set<(ev: Event) => void>>();

  constructor(url: string) {
    this.url = url;
    MockEventSource.instances.push(this);
    queueMicrotask(() => {
      this.onopen?.(new Event("open"));
    });
  }

  addEventListener(type: string, listener: EventListenerOrEventListenerObject) {
    const fn =
      typeof listener === "function"
        ? listener
        : (ev: Event) => listener.handleEvent(ev);
    const set = this.listeners.get(type) ?? new Set();
    set.add(fn);
    this.listeners.set(type, set);
  }

  removeEventListener(
    type: string,
    listener: EventListenerOrEventListenerObject
  ) {
    const set = this.listeners.get(type);
    if (!set) return;
    if (typeof listener === "function") {
      set.delete(listener);
    }
  }

  close() {
    this.listeners.clear();
  }

  emit(type: string, payload: unknown) {
    const event = new MessageEvent(type, {
      data: JSON.stringify(payload),
    });
    const set = this.listeners.get(type);
    if (set) {
      for (const fn of set) {
        fn(event);
      }
    }
  }
}

function makeShot(overrides: Partial<ShotRead> = {}): ShotRead {
  return {
    id: "shot-1",
    project_id: "proj-1",
    order_index: 0,
    prompt: "Detective in neon rain",
    negative_prompt: "",
    character_id: null,
    location_id: null,
    camera_preset: "dolly_in",
    duration_sec: 5,
    seed: 42,
    status: "animated",
    start_frame_path: "projects/proj-1/shots/shot-1/start.png",
    end_frame_path: null,
    base_clip_path: "projects/proj-1/shots/shot-1/clip.mp4",
    created_at: "2026-12-30T10:00:00Z",
    updated_at: "2026-12-30T10:05:00Z",
    ...overrides,
  };
}

function makeProject(shots: ShotRead[]): ProjectDetailRead {
  return {
    id: "proj-1",
    name: "Neon Alley Chase",
    description: "Rainy cyberpunk pursuit",
    created_at: "2026-12-30T09:00:00Z",
    updated_at: "2026-12-30T10:05:00Z",
    shots,
  };
}

function renderTimeline() {
  return render(
    <StudioProvider>
      <TimelinePage />
    </StudioProvider>
  );
}

describe("TimelinePage (/projects/[id]/timeline)", () => {
  const originalEventSource = globalThis.EventSource;

  beforeEach(() => {
    MockEventSource.instances = [];
    globalThis.EventSource =
      MockEventSource as unknown as typeof EventSource;

    vi.mocked(api.listExports).mockResolvedValue([]);
    vi.mocked(api.listJobs).mockResolvedValue([]);
    vi.mocked(api.triggerExport).mockResolvedValue({
      id: "job-exp-1",
      shot_id: null,
      project_id: "proj-1",
      stage: "stage3_export",
      status: "queued",
      progress: 0,
      comfy_prompt_id: null,
      error_message: null,
      started_at: null,
      completed_at: null,
      created_at: "2026-12-30T12:00:00Z",
    });
  });

  afterEach(() => {
    globalThis.EventSource = originalEventSource;
    vi.clearAllMocks();
  });

  it("renders ordered shot strip with checkboxes only enabled for animated shots with base_clip_path", async () => {
    const shot2 = makeShot({
      id: "shot-2",
      order_index: 2,
      prompt: "Rooftop jump",
      camera_preset: "pan_right",
      duration_sec: 3,
      status: "animated",
      start_frame_path: "projects/proj-1/shots/shot-2/start.png",
      base_clip_path: "projects/proj-1/shots/shot-2/clip.mp4",
    });
    const shot0 = makeShot({
      id: "shot-0",
      order_index: 0,
      prompt: "Alley establishing shot",
      camera_preset: "static",
      duration_sec: 5,
      status: "animated",
      start_frame_path: "projects/proj-1/shots/shot-0/start.png",
      base_clip_path: "projects/proj-1/shots/shot-0/clip.mp4",
    });
    const shot1 = makeShot({
      id: "shot-1",
      order_index: 1,
      prompt: "Unanimated close-up",
      camera_preset: "orbit_subtle",
      duration_sec: 3,
      status: "keyframe_approved",
      start_frame_path: "projects/proj-1/shots/shot-1/start.png",
      base_clip_path: null,
    });

    vi.mocked(api.getProject).mockResolvedValue(
      makeProject([shot2, shot0, shot1])
    );

    renderTimeline();

    await waitFor(() => {
      expect(
        screen.getByRole("heading", { name: "Neon Alley Chase" })
      ).toBeInTheDocument();
    });

    // Navigation links back to Storyboard and Projects
    expect(screen.getByRole("link", { name: /storyboard/i })).toHaveAttribute(
      "href",
      "/projects/proj-1"
    );
    expect(screen.getByRole("link", { name: /projects/i })).toHaveAttribute(
      "href",
      "/"
    );

    // Ordered by order_index: shot-0, shot-1, shot-2
    const cards = screen.getAllByTestId("timeline-shot-card");
    expect(cards).toHaveLength(3);
    expect(cards[0]).toHaveTextContent("Alley establishing shot");
    expect(cards[1]).toHaveTextContent("Unanimated close-up");
    expect(cards[2]).toHaveTextContent("Rooftop jump");

    const checkboxes = screen.getAllByRole("checkbox");
    expect(checkboxes).toHaveLength(3);
    expect(checkboxes[0]).toBeEnabled();
    expect(checkboxes[0]).toBeChecked();

    expect(checkboxes[1]).toBeDisabled();
    expect(checkboxes[1]).not.toBeChecked();
    expect(cards[1]).toHaveTextContent(/unavailable|not animated/i);

    expect(checkboxes[2]).toBeEnabled();
    expect(checkboxes[2]).toBeChecked();
  });

  it("updates selected count and total duration on toggle and disables Export 1080p Film when 0 shots are selected", async () => {
    const shotA = makeShot({
      id: "shot-a",
      order_index: 0,
      prompt: "Shot A",
      duration_sec: 5,
      status: "animated",
      base_clip_path: "shots/a.mp4",
    });
    const shotB = makeShot({
      id: "shot-b",
      order_index: 1,
      prompt: "Shot B",
      duration_sec: 3,
      status: "animated",
      base_clip_path: "shots/b.mp4",
    });

    vi.mocked(api.getProject).mockResolvedValue(makeProject([shotA, shotB]));

    renderTimeline();

    await waitFor(() => {
      expect(screen.getByText(/2 shots selected/i)).toBeInTheDocument();
    });
    expect(screen.getByText(/8s total runtime/i)).toBeInTheDocument();

    const exportBtn = screen.getByRole("button", {
      name: /export 1080p film/i,
    });
    expect(exportBtn).toBeEnabled();

    // Uncheck Shot A (5s) -> 1 shot selected, 3s runtime
    const checkboxes = screen.getAllByRole("checkbox");
    fireEvent.click(checkboxes[0]);

    expect(screen.getByText(/1 shot selected/i)).toBeInTheDocument();
    expect(screen.getByText(/3s total runtime/i)).toBeInTheDocument();
    expect(exportBtn).toBeEnabled();

    // Clear all -> 0 shots selected, 0s runtime, Export button disabled
    fireEvent.click(screen.getByRole("button", { name: /clear/i }));

    expect(screen.getByText(/0 shots selected/i)).toBeInTheDocument();
    expect(screen.getByText(/0s total runtime/i)).toBeInTheDocument();
    expect(exportBtn).toBeDisabled();

    // Select All Animated restores both
    fireEvent.click(
      screen.getByRole("button", { name: /select all animated/i })
    );
    expect(screen.getByText(/2 shots selected/i)).toBeInTheDocument();
    expect(screen.getByText(/8s total runtime/i)).toBeInTheDocument();
    expect(exportBtn).toBeEnabled();
  });

  it("calls triggerExport with ordered shot_ids, resolution, and fps when Export 1080p Film is clicked", async () => {
    const shot1 = makeShot({
      id: "shot-1",
      order_index: 0,
      duration_sec: 5,
      status: "animated",
      base_clip_path: "shots/1.mp4",
    });
    const shot2 = makeShot({
      id: "shot-2",
      order_index: 1,
      duration_sec: 3,
      status: "animated",
      base_clip_path: "shots/2.mp4",
    });

    vi.mocked(api.getProject).mockResolvedValue(makeProject([shot2, shot1]));

    renderTimeline();

    await waitFor(() => {
      expect(
        screen.getByRole("button", { name: /export 1080p film/i })
      ).toBeEnabled();
    });

    const fpsSelect = screen.getByLabelText(/fps/i);
    fireEvent.change(fpsSelect, { target: { value: "30" } });

    const exportBtn = screen.getByRole("button", {
      name: /export 1080p film/i,
    });
    fireEvent.click(exportBtn);

    await waitFor(() => {
      expect(api.triggerExport).toHaveBeenCalledWith("proj-1", {
        shot_ids: ["shot-1", "shot-2"],
        resolution: "1920x1080",
        fps: 30,
      });
    });
  });

  it("shows live stage3_export SSE job progress bar with Cancel Job button and renders completed export player + download link", async () => {
    const shot1 = makeShot({
      id: "shot-1",
      order_index: 0,
      status: "animated",
      base_clip_path: "shots/1.mp4",
    });
    const existingExport: ExportRead = {
      id: "exp-old",
      project_id: "proj-1",
      output_path: "projects/proj-1/exports/old.mp4",
      shot_ids: ["shot-1"],
      resolution: "1920x1080",
      fps: 24,
      created_at: "2026-12-30T11:00:00Z",
    };

    vi.mocked(api.getProject).mockResolvedValue(makeProject([shot1]));
    vi.mocked(api.listExports).mockResolvedValue([existingExport]);

    renderTimeline();

    await waitFor(() => {
      expect(screen.getAllByTestId("export-card")).toHaveLength(1);
    });

    const sse = MockEventSource.instances[0];
    expect(sse).toBeDefined();

    // Emit running stage3_export job via SSE
    const runningJob: JobRead = {
      id: "job-export-live",
      shot_id: null,
      project_id: "proj-1",
      stage: "stage3_export",
      status: "running",
      progress: 0.65,
      comfy_prompt_id: null,
      error_message: null,
      started_at: "2026-12-30T12:00:01Z",
      completed_at: null,
      created_at: "2026-12-30T12:00:00Z",
    };

    act(() => {
      sse.emit("job_update", runningJob);
    });

    await waitFor(() => {
      const bar = screen.getByRole("progressbar");
      expect(bar).toHaveAttribute("aria-valuenow", "65");
    });
    expect(screen.getByText("65%")).toBeInTheDocument();

    const cancelBtn = screen.getByRole("button", { name: /cancel job/i });
    expect(cancelBtn).toBeInTheDocument();

    vi.mocked(api.cancelJob).mockResolvedValueOnce({
      ...runningJob,
      status: "cancelled",
    });
    fireEvent.click(cancelBtn);
    await waitFor(() => {
      expect(api.cancelJob).toHaveBeenCalledWith("job-export-live");
    });

    // Re-emit running and then complete job with export_complete
    act(() => {
      sse.emit("job_update", runningJob);
    });

    // Complete job and emit export_complete
    const completedJob: JobRead = {
      ...runningJob,
      status: "completed",
      progress: 1,
      completed_at: "2026-12-30T12:00:10Z",
    };
    const newExport: ExportCompleteEvent = {
      export_id: "exp-new",
      id: "exp-new",
      project_id: "proj-1",
      job_id: "job-export-live",
      output_path: "projects/proj-1/exports/final_1080p.mp4",
      shot_ids: ["shot-1"],
      resolution: "1920x1080",
      fps: 30,
      created_at: "2026-12-30T12:00:10Z",
    };

    act(() => {
      sse.emit("job_update", completedJob);
      sse.emit("export_complete", newExport);
    });

    await waitFor(() => {
      expect(screen.queryByRole("progressbar")).not.toBeInTheDocument();
      expect(screen.getAllByTestId("export-card")).toHaveLength(2);
    });

    const videos = document.querySelectorAll("video");
    expect(videos).toHaveLength(2);
    expect(videos[0]).toHaveAttribute("controls");
    expect(videos[0]).toHaveAttribute(
      "src",
      api.mediaUrl("projects/proj-1/exports/final_1080p.mp4")
    );

    const downloadLinks = screen.getAllByRole("link", { name: /download/i });
    expect(downloadLinks[0]).toHaveAttribute(
      "href",
      api.mediaUrl("projects/proj-1/exports/final_1080p.mp4")
    );
    expect(downloadLinks[0]).toHaveAttribute("download");
  });
});
