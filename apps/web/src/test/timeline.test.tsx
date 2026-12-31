import React from "react";
import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import TimelinePage from "@/app/projects/[id]/timeline/page";
import * as api from "@/lib/api";
import type { ExportCompleteEvent, ExportRead } from "@/lib/types";
import { MockEventSource, changeInput, makeJob, makeProject, makeShot, renderWithStudio, setupMockEventSource } from "./testHelpers";

vi.mock("next/navigation", () => ({ useParams: () => ({ id: "proj-1" }) }));

vi.mock("@/lib/api", async () => ({
  ...(await vi.importActual<typeof import("@/lib/api")>("@/lib/api")),
  getProject: vi.fn(), listExports: vi.fn(), listJobs: vi.fn(), triggerExport: vi.fn(), cancelJob: vi.fn(),
}));

const animatedShot = (overrides: Parameters<typeof makeShot>[0] = {}) =>
  makeShot({ status: "animated", duration_sec: 5, start_frame_path: "projects/proj-1/shots/shot-1/start.png", base_clip_path: "projects/proj-1/shots/shot-1/clip.mp4", ...overrides });

describe("TimelinePage (/projects/[id]/timeline)", () => {
  let restoreEs: () => void;
  beforeEach(() => {
    restoreEs = setupMockEventSource();
    vi.mocked(api.listExports).mockResolvedValue([]);
    vi.mocked(api.listJobs).mockResolvedValue([]);
    vi.mocked(api.triggerExport).mockResolvedValue(makeJob({ id: "job-exp-1", shot_id: null, stage: "stage3_export", status: "queued" }));
  });
  afterEach(() => { restoreEs(); vi.clearAllMocks(); });

  it("renders ordered shot strip with checkboxes only enabled for animated shots with base_clip_path", async () => {
    const shot2 = animatedShot({ id: "shot-2", order_index: 2, prompt: "Rooftop jump", camera_preset: "pan_right", duration_sec: 3, base_clip_path: "projects/proj-1/shots/shot-2/clip.mp4" });
    const shot0 = animatedShot({ id: "shot-0", order_index: 0, prompt: "Alley establishing shot", camera_preset: "static", base_clip_path: "projects/proj-1/shots/shot-0/clip.mp4" });
    const shot1 = makeShot({ id: "shot-1", order_index: 1, prompt: "Unanimated close-up", camera_preset: "orbit_subtle", status: "keyframe_approved", start_frame_path: "projects/proj-1/shots/shot-1/start.png", base_clip_path: null });
    vi.mocked(api.getProject).mockResolvedValue(makeProject([shot2, shot0, shot1]));

    renderWithStudio(<TimelinePage />);
    await waitFor(() => expect(screen.getByRole("heading", { name: "Neon Alley Chase" })).toBeInTheDocument());
    expect(screen.getByRole("link", { name: /storyboard/i })).toHaveAttribute("href", "/projects/proj-1");
    expect(screen.getByRole("link", { name: /projects/i })).toHaveAttribute("href", "/");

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
    vi.mocked(api.getProject).mockResolvedValue(makeProject([
      animatedShot({ id: "shot-a", order_index: 0, prompt: "Shot A", duration_sec: 5, base_clip_path: "shots/a.mp4" }),
      animatedShot({ id: "shot-b", order_index: 1, prompt: "Shot B", duration_sec: 3, base_clip_path: "shots/b.mp4" }),
    ]));

    renderWithStudio(<TimelinePage />);
    await waitFor(() => expect(screen.getByText(/2 shots selected/i)).toBeInTheDocument());
    expect(screen.getByText(/8s total runtime/i)).toBeInTheDocument();

    const exportBtn = screen.getByRole("button", { name: /export 1080p film/i });
    expect(exportBtn).toBeEnabled();

    fireEvent.click(screen.getAllByRole("checkbox")[0]);
    expect(screen.getByText(/1 shot selected/i)).toBeInTheDocument();
    expect(screen.getByText(/3s total runtime/i)).toBeInTheDocument();
    expect(exportBtn).toBeEnabled();

    fireEvent.click(screen.getByRole("button", { name: /clear/i }));
    expect(screen.getByText(/0 shots selected/i)).toBeInTheDocument();
    expect(screen.getByText(/0s total runtime/i)).toBeInTheDocument();
    expect(exportBtn).toBeDisabled();

    fireEvent.click(screen.getByRole("button", { name: /select all animated/i }));
    expect(screen.getByText(/2 shots selected/i)).toBeInTheDocument();
    expect(screen.getByText(/8s total runtime/i)).toBeInTheDocument();
    expect(exportBtn).toBeEnabled();
  });

  it("calls triggerExport with ordered shot_ids, resolution, and fps when Export 1080p Film is clicked", async () => {
    vi.mocked(api.getProject).mockResolvedValue(makeProject([
      animatedShot({ id: "shot-2", order_index: 1, duration_sec: 3, base_clip_path: "shots/2.mp4" }),
      animatedShot({ id: "shot-1", order_index: 0, duration_sec: 5, base_clip_path: "shots/1.mp4" }),
    ]));

    renderWithStudio(<TimelinePage />);
    const exportBtn = await screen.findByRole("button", { name: /export 1080p film/i });
    await waitFor(() => expect(exportBtn).toBeEnabled());

    changeInput(/fps/i, "30");
    fireEvent.click(exportBtn);
    await waitFor(() => expect(api.triggerExport).toHaveBeenCalledWith("proj-1", { shot_ids: ["shot-1", "shot-2"], resolution: "1920x1080", fps: 30 }));
  });

  it("shows live stage3_export SSE job progress bar with Cancel Job button and renders completed export player + download link", async () => {
    const existingExport: ExportRead = {
      id: "exp-old", project_id: "proj-1", output_path: "projects/proj-1/exports/old.mp4",
      shot_ids: ["shot-1"], resolution: "1920x1080", fps: 24, created_at: "2026-12-30T11:00:00Z",
    };
    vi.mocked(api.getProject).mockResolvedValue(makeProject([animatedShot()]));
    vi.mocked(api.listExports).mockResolvedValue([existingExport]);

    renderWithStudio(<TimelinePage />);
    await waitFor(() => expect(screen.getAllByTestId("export-card")).toHaveLength(1));

    const sse = MockEventSource.instances[0];
    expect(sse).toBeDefined();
    const runningJob = makeJob({ id: "job-export-live", shot_id: null, stage: "stage3_export", status: "running", progress: 0.65 });
    act(() => sse.emit("job_update", runningJob));

    await waitFor(() => expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "65"));
    expect(screen.getByText("65%")).toBeInTheDocument();

    vi.mocked(api.cancelJob).mockResolvedValueOnce({ ...runningJob, status: "cancelled" });
    fireEvent.click(screen.getByRole("button", { name: /cancel job/i }));
    await waitFor(() => expect(api.cancelJob).toHaveBeenCalledWith("job-export-live"));

    act(() => sse.emit("job_update", runningJob));
    const newExport: ExportCompleteEvent = {
      export_id: "exp-new", id: "exp-new", project_id: "proj-1", job_id: "job-export-live",
      output_path: "projects/proj-1/exports/final_1080p.mp4", shot_ids: ["shot-1"], resolution: "1920x1080", fps: 30, created_at: "2026-12-30T12:00:10Z",
    };
    act(() => {
      sse.emit("job_update", { ...runningJob, status: "completed", progress: 1 });
      sse.emit("export_complete", newExport);
    });

    await waitFor(() => {
      expect(screen.queryByRole("progressbar")).not.toBeInTheDocument();
      expect(screen.getAllByTestId("export-card")).toHaveLength(2);
    });

    const videos = document.querySelectorAll("video");
    expect(videos).toHaveLength(2);
    expect(videos[0]).toHaveAttribute("controls");
    expect(videos[0]).toHaveAttribute("src", api.mediaUrl("projects/proj-1/exports/final_1080p.mp4"));

    const downloadLinks = screen.getAllByRole("link", { name: /download/i });
    expect(downloadLinks[0]).toHaveAttribute("href", api.mediaUrl("projects/proj-1/exports/final_1080p.mp4"));
    expect(downloadLinks[0]).toHaveAttribute("download");
  });
});
