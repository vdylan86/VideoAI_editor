import React from "react";
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { CharacterRead, LocationRead, ShotUpdateEvent } from "@/lib/types";
import * as api from "@/lib/api";
import ProjectStoryboardPage from "@/app/projects/[id]/page";
import { MockEventSource, changeInput, makeJob, makeProject, makeShot, renderWithStudio, setupMockEventSource } from "./testHelpers";

vi.mock("next/navigation", () => ({ useParams: () => ({ id: "proj-1" }), usePathname: () => "/projects/proj-1" }));

vi.mock("@/lib/api", async () => ({
  ...(await vi.importActual<typeof import("@/lib/api")>("@/lib/api")),
  getProject: vi.fn(), listCharacters: vi.fn(), listLocations: vi.fn(), listJobs: vi.fn(),
  createShot: vi.fn(), updateShot: vi.fn(), deleteShot: vi.fn(), generateKeyframe: vi.fn(),
  approveKeyframe: vi.fn(), animateShot: vi.fn(), cancelJob: vi.fn(),
}));

const CHARACTERS: CharacterRead[] = [{ id: "char-1", name: "Aria Vance", prompt_tokens: "cyberpunk detective, silver bob hair", face_weight: 0.85, reference_paths: ["characters/char-1/ref.png"], created_at: "2026-12-30T09:00:00Z" }];
const LOCATIONS: LocationRead[] = [{ id: "loc-1", name: "Neon Rain Alley", prompt_tokens: "wet asphalt, neon reflections, cyberpunk alley", scene_weight: 0.65, anchor_image_path: "locations/loc-1/anchor.png", created_at: "2026-12-30T09:05:00Z" }];

describe("Project Storyboard & Shot Editor", () => {
  let restoreEs: () => void;
  beforeEach(() => {
    vi.clearAllMocks();
    restoreEs = setupMockEventSource();
    vi.mocked(api.listCharacters).mockResolvedValue(CHARACTERS);
    vi.mocked(api.listLocations).mockResolvedValue(LOCATIONS);
    vi.mocked(api.listJobs).mockResolvedValue([]);
  });
  afterEach(() => restoreEs());

  it("renders project metadata, navigation links, and supports adding, editing, and reordering shots", async () => {
    const shotA = makeShot({ id: "shot-a", order_index: 0, prompt: "Wide establishing shot of the alley", camera_preset: "static", duration_sec: 3 });
    const shotB = makeShot({ id: "shot-b", order_index: 1, prompt: "Close-up of Aria checking her scanner", camera_preset: "dolly_in", duration_sec: 5 });
    vi.mocked(api.getProject).mockResolvedValue(makeProject([shotA, shotB]));
    vi.mocked(api.createShot).mockResolvedValue(makeShot({ id: "shot-c", order_index: 2, prompt: "Aria sprints past glowing holo-signs", camera_preset: "pan_right", duration_sec: 5 }));
    vi.mocked(api.updateShot).mockImplementation(async (id, payload) => ({ ...(id === "shot-a" ? shotA : shotB), ...payload }));

    renderWithStudio(<ProjectStoryboardPage />);
    await waitFor(() => expect(screen.getByRole("heading", { name: "Neon Alley Chase" })).toBeInTheDocument());
    expect(screen.getByRole("link", { name: /timeline & export/i })).toHaveAttribute("href", "/projects/proj-1/timeline");
    expect(screen.getByRole("link", { name: /back to projects/i })).toHaveAttribute("href", "/");

    const addScope = within(screen.getByRole("region", { name: /add shot/i }));
    changeInput(/^prompt$/i, "Aria sprints past glowing holo-signs", addScope);
    changeInput(/character/i, "char-1", addScope);
    changeInput(/location/i, "loc-1", addScope);
    changeInput(/camera preset/i, "pan_right", addScope);
    changeInput(/duration/i, "5", addScope);
    fireEvent.click(addScope.getByRole("button", { name: /add shot/i }));

    await waitFor(() => expect(api.createShot).toHaveBeenCalledWith("proj-1", expect.objectContaining({
      order_index: 2, prompt: "Aria sprints past glowing holo-signs", character_id: "char-1", location_id: "loc-1", camera_preset: "pan_right", duration_sec: 5,
    })));
    await waitFor(() => expect(screen.getByRole("article", { name: /shot 3/i })).toBeInTheDocument());

    const shot1Scope = within(screen.getByRole("article", { name: /shot 1/i }));
    changeInput(/^prompt$/i, "Updated wide establishing shot", shot1Scope);
    changeInput(/camera preset/i, "orbit_subtle", shot1Scope);
    changeInput(/duration/i, "5", shot1Scope);
    fireEvent.click(shot1Scope.getByRole("button", { name: /save changes/i }));
    await waitFor(() => expect(api.updateShot).toHaveBeenCalledWith("shot-a", expect.objectContaining({ prompt: "Updated wide establishing shot", camera_preset: "orbit_subtle", duration_sec: 5 })));

    vi.mocked(api.updateShot).mockClear();
    fireEvent.click(within(screen.getByRole("article", { name: /shot 2/i })).getByRole("button", { name: /move shot up/i }));
    await waitFor(() => {
      expect(api.updateShot).toHaveBeenCalledWith("shot-b", { order_index: 0 });
      expect(api.updateShot).toHaveBeenCalledWith("shot-a", { order_index: 1 });
    });
  });

  it("strictly disables Animate until shot status is keyframe_approved or animated", async () => {
    vi.mocked(api.getProject).mockResolvedValue(makeProject([
      makeShot({ id: "s-draft", order_index: 0, status: "draft" }),
      makeShot({ id: "s-pending", order_index: 1, status: "keyframe_pending" }),
      makeShot({ id: "s-ready", order_index: 2, status: "keyframe_ready", start_frame_path: "shots/s-ready/start.png" }),
      makeShot({ id: "s-approved", order_index: 3, status: "keyframe_approved", start_frame_path: "shots/s-approved/start.png" }),
      makeShot({ id: "s-animated", order_index: 4, status: "animated", start_frame_path: "shots/s-animated/start.png", base_clip_path: "shots/s-animated/clip.mp4" }),
    ]));
    vi.mocked(api.animateShot).mockResolvedValue(makeJob({ id: "job-anim-1", shot_id: "s-approved", stage: "stage2_animate" }));

    renderWithStudio(<ProjectStoryboardPage />);
    await waitFor(() => expect(screen.getByRole("article", { name: /shot 1/i })).toBeInTheDocument());

    for (const label of [/shot 1/i, /shot 2/i, /shot 3/i]) {
      expect(within(screen.getByRole("article", { name: label })).getByRole("button", { name: /^animate$/i })).toBeDisabled();
    }
    const approvedCard = screen.getByRole("article", { name: /shot 4/i });
    const approvedAnimateBtn = within(approvedCard).getByRole("button", { name: /^animate$/i });
    expect(approvedAnimateBtn).toBeEnabled();
    expect(within(screen.getByRole("article", { name: /shot 5/i })).getByRole("button", { name: /^animate$/i })).toBeEnabled();

    fireEvent.click(within(approvedCard).getByRole("button", { name: /832x480/i }));
    fireEvent.click(approvedAnimateBtn);
    await waitFor(() => expect(api.animateShot).toHaveBeenCalledWith("s-approved", expect.objectContaining({ width: 832, height: 480 })));
  });

  it("calls approveKeyframe when status is keyframe_ready and unlocks Animate", async () => {
    const readyShot = makeShot({ id: "shot-ready", order_index: 0, status: "keyframe_ready", start_frame_path: "shots/shot-ready/start.png" });
    vi.mocked(api.getProject).mockResolvedValue(makeProject([readyShot]));
    vi.mocked(api.approveKeyframe).mockResolvedValue({ ...readyShot, status: "keyframe_approved" });

    renderWithStudio(<ProjectStoryboardPage />);
    const card = await screen.findByRole("article", { name: /shot 1/i });
    expect(within(card).getByRole("button", { name: /^animate$/i })).toBeDisabled();

    const approveBtn = within(card).getByRole("button", { name: /approve keyframe/i });
    expect(approveBtn).toBeEnabled();
    fireEvent.click(approveBtn);

    await waitFor(() => expect(api.approveKeyframe).toHaveBeenCalledWith("shot-ready"));
    await waitFor(() => {
      expect(within(card).getByText(/^keyframe approved$/i)).toBeInTheDocument();
      expect(within(card).getByRole("button", { name: /^animate$/i })).toBeEnabled();
    });
  });

  it("supports Stage 1 end-frame options, job cancellation, duplicate, and delete", async () => {
    const shot = makeShot({ id: "shot-ops", order_index: 0, status: "draft", prompt: "Hero steps onto neon rooftop" });
    vi.mocked(api.getProject).mockResolvedValue(makeProject([shot]));
    const runningJob = makeJob({ id: "job-kf-1", shot_id: "shot-ops", status: "running", progress: 0.25, comfy_prompt_id: "p-1" });
    vi.mocked(api.generateKeyframe).mockResolvedValue(runningJob);
    vi.mocked(api.cancelJob).mockResolvedValue({ ...runningJob, status: "cancelled" });
    vi.mocked(api.createShot).mockResolvedValue({ ...shot, id: "shot-dup", order_index: 1 });
    vi.mocked(api.deleteShot).mockResolvedValue(undefined);

    renderWithStudio(<ProjectStoryboardPage />);
    const card = await screen.findByRole("article", { name: /shot 1/i });
    const cardScope = within(card);

    fireEvent.click(cardScope.getByLabelText(/include end frame/i));
    changeInput(/end frame prompt/i, "Hero looks over city skyline", cardScope);
    changeInput(/end frame seed/i, "777", cardScope);
    fireEvent.click(cardScope.getByRole("button", { name: /generate keyframe/i }));

    await waitFor(() => expect(api.generateKeyframe).toHaveBeenCalledWith("shot-ops", {
      include_end_frame: true, end_frame_prompt: "Hero looks over city skyline", end_frame_seed: 777,
    }));

    fireEvent.click(await cardScope.findByRole("button", { name: /cancel job/i }));
    await waitFor(() => expect(api.cancelJob).toHaveBeenCalledWith("job-kf-1"));

    fireEvent.click(cardScope.getByRole("button", { name: /duplicate shot/i }));
    await waitFor(() => expect(api.createShot).toHaveBeenCalledWith("proj-1", expect.objectContaining({ order_index: 1, prompt: "Hero steps onto neon rooftop" })));

    fireEvent.click(cardScope.getByRole("button", { name: /delete shot/i }));
    await waitFor(() => expect(api.deleteShot).toHaveBeenCalledWith("shot-ops"));
  });

  it("renders live SSE job_update progress bar and shot_update media including video preview", async () => {
    vi.mocked(api.getProject).mockResolvedValue(makeProject([makeShot({ id: "shot-sse", order_index: 0, status: "draft" })]));
    renderWithStudio(<ProjectStoryboardPage />);

    const card = await screen.findByRole("article", { name: /shot 1/i });
    const es = MockEventSource.instances[0];
    expect(es).toBeDefined();

    const job = makeJob({ id: "job-1", shot_id: "shot-sse", status: "running", progress: 0.45, comfy_prompt_id: "prompt-1" });
    act(() => {
      es.emit("shot_update", { shot_id: "shot-sse", project_id: "proj-1", status: "keyframe_pending" } satisfies ShotUpdateEvent);
      es.emit("job_update", job);
    });

    await waitFor(() => {
      expect(within(card).getByRole("progressbar")).toHaveAttribute("aria-valuenow", "45");
      expect(within(card).getByText("45%")).toBeInTheDocument();
      expect(within(card).getByRole("button", { name: /cancel job/i })).toBeInTheDocument();
    });

    act(() => {
      es.emit("job_update", { ...job, status: "completed", progress: 1 });
      es.emit("shot_update", { shot_id: "shot-sse", project_id: "proj-1", status: "keyframe_ready", start_frame_path: "shots/shot-sse/start.png" } satisfies ShotUpdateEvent);
    });

    await waitFor(() => {
      expect(within(card).getByRole("img", { name: /start frame/i })).toHaveAttribute("src", api.mediaUrl("shots/shot-sse/start.png"));
      expect(within(card).getByRole("button", { name: /approve keyframe/i })).toBeEnabled();
    });

    act(() => es.emit("shot_update", { shot_id: "shot-sse", project_id: "proj-1", status: "animated", base_clip_path: "shots/shot-sse/clip.mp4" } satisfies ShotUpdateEvent));
    await waitFor(() => {
      const video = within(card).getByTestId("shot-video-shot-sse");
      expect(video.tagName).toBe("VIDEO");
      expect(video).toHaveAttribute("src", api.mediaUrl("shots/shot-sse/clip.mp4"));
    });
  });
});
