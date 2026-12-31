import React from "react";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type {
  CharacterRead,
  JobRead,
  LocationRead,
  ProjectDetailRead,
  ShotRead,
  ShotUpdateEvent,
} from "@/lib/types";
import * as api from "@/lib/api";
import { StudioProvider } from "@/store/StudioProvider";
import ProjectStoryboardPage from "@/app/projects/[id]/page";

vi.mock("next/navigation", () => ({
  useParams: () => ({ id: "proj-1" }),
  usePathname: () => "/projects/proj-1",
}));

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return {
    ...actual,
    getProject: vi.fn(),
    listCharacters: vi.fn(),
    listLocations: vi.fn(),
    listJobs: vi.fn(),
    createShot: vi.fn(),
    updateShot: vi.fn(),
    deleteShot: vi.fn(),
    generateKeyframe: vi.fn(),
    approveKeyframe: vi.fn(),
    animateShot: vi.fn(),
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

  addEventListener(type: string, listener: (ev: Event) => void) {
    if (!this.listeners.has(type)) {
      this.listeners.set(type, new Set());
    }
    this.listeners.get(type)!.add(listener);
  }

  removeEventListener(type: string, listener: (ev: Event) => void) {
    this.listeners.get(type)?.delete(listener);
  }

  close() {
    this.listeners.clear();
  }

  emit(type: string, payload: unknown) {
    const event = new MessageEvent(type, {
      data: JSON.stringify(payload),
    });
    for (const listener of this.listeners.get(type) ?? []) {
      listener(event);
    }
  }
}

const CHARACTERS: CharacterRead[] = [
  {
    id: "char-1",
    name: "Aria Vance",
    prompt_tokens: "cyberpunk detective, silver bob hair",
    face_weight: 0.85,
    reference_paths: ["characters/char-1/ref.png"],
    created_at: "2026-12-30T09:00:00Z",
  },
];

const LOCATIONS: LocationRead[] = [
  {
    id: "loc-1",
    name: "Neon Rain Alley",
    prompt_tokens: "wet asphalt, neon reflections, cyberpunk alley",
    scene_weight: 0.65,
    anchor_image_path: "locations/loc-1/anchor.png",
    created_at: "2026-12-30T09:05:00Z",
  },
];

function makeShot(overrides: Partial<ShotRead> = {}): ShotRead {
  return {
    id: "shot-1",
    project_id: "proj-1",
    order_index: 0,
    prompt: "Aria walks down the neon alley in heavy rain",
    negative_prompt: "blurry, deformed",
    character_id: "char-1",
    location_id: "loc-1",
    camera_preset: "dolly_in",
    duration_sec: 3,
    seed: 42,
    status: "draft",
    start_frame_path: null,
    end_frame_path: null,
    base_clip_path: null,
    created_at: "2026-12-30T10:00:00Z",
    updated_at: "2026-12-30T10:00:00Z",
    ...overrides,
  };
}

function makeProject(shots: ShotRead[]): ProjectDetailRead {
  return {
    id: "proj-1",
    name: "Neon Alley Chase",
    description: "Rain-slicked cyberpunk pursuit sequence.",
    created_at: "2026-12-30T08:00:00Z",
    updated_at: "2026-12-30T10:00:00Z",
    shots,
  };
}

function renderStoryboard() {
  return render(
    <StudioProvider>
      <ProjectStoryboardPage />
    </StudioProvider>
  );
}

describe("Project Storyboard & Shot Editor", () => {
  const originalEventSource = globalThis.EventSource;

  beforeEach(() => {
    vi.clearAllMocks();
    MockEventSource.instances = [];
    globalThis.EventSource = MockEventSource as unknown as typeof EventSource;

    vi.mocked(api.listCharacters).mockResolvedValue(CHARACTERS);
    vi.mocked(api.listLocations).mockResolvedValue(LOCATIONS);
    vi.mocked(api.listJobs).mockResolvedValue([]);
  });

  afterEach(() => {
    globalThis.EventSource = originalEventSource;
  });

  it("renders project metadata, navigation links, and supports adding, editing, and reordering shots", async () => {
    const shotA = makeShot({
      id: "shot-a",
      order_index: 0,
      prompt: "Wide establishing shot of the alley",
      camera_preset: "static",
      duration_sec: 3,
    });
    const shotB = makeShot({
      id: "shot-b",
      order_index: 1,
      prompt: "Close-up of Aria checking her scanner",
      camera_preset: "dolly_in",
      duration_sec: 5,
    });

    vi.mocked(api.getProject).mockResolvedValue(makeProject([shotA, shotB]));

    const createdShot = makeShot({
      id: "shot-c",
      order_index: 2,
      prompt: "Aria sprints past glowing holo-signs",
      character_id: "char-1",
      location_id: "loc-1",
      camera_preset: "pan_right",
      duration_sec: 5,
    });
    vi.mocked(api.createShot).mockResolvedValue(createdShot);
    vi.mocked(api.updateShot).mockImplementation(async (shotId, payload) => {
      const base = shotId === "shot-a" ? shotA : shotB;
      return { ...base, ...payload };
    });

    renderStoryboard();

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "Neon Alley Chase" })).toBeInTheDocument();
    });

    expect(screen.getByRole("link", { name: /timeline & export/i })).toHaveAttribute(
      "href",
      "/projects/proj-1/timeline"
    );
    expect(screen.getByRole("link", { name: /back to projects/i })).toHaveAttribute(
      "href",
      "/"
    );

    // Add a new shot with Character, Location, Camera Preset, Duration 5s
    const addSection = screen.getByRole("region", { name: /add shot/i });
    fireEvent.change(within(addSection).getByLabelText(/^prompt$/i), {
      target: { value: "Aria sprints past glowing holo-signs" },
    });
    fireEvent.change(within(addSection).getByLabelText(/character/i), {
      target: { value: "char-1" },
    });
    fireEvent.change(within(addSection).getByLabelText(/location/i), {
      target: { value: "loc-1" },
    });
    fireEvent.change(within(addSection).getByLabelText(/camera preset/i), {
      target: { value: "pan_right" },
    });
    fireEvent.change(within(addSection).getByLabelText(/duration/i), {
      target: { value: "5" },
    });

    fireEvent.click(within(addSection).getByRole("button", { name: /add shot/i }));

    await waitFor(() => {
      expect(api.createShot).toHaveBeenCalledWith(
        "proj-1",
        expect.objectContaining({
          order_index: 2,
          prompt: "Aria sprints past glowing holo-signs",
          character_id: "char-1",
          location_id: "loc-1",
          camera_preset: "pan_right",
          duration_sec: 5,
        })
      );
    });

    await waitFor(() => {
      expect(screen.getByRole("article", { name: /shot 3/i })).toBeInTheDocument();
    });

    // Edit Shot 1 (camera preset + duration + prompt)
    const shot1Card = screen.getByRole("article", { name: /shot 1/i });
    fireEvent.change(within(shot1Card).getByLabelText(/^prompt$/i), {
      target: { value: "Updated wide establishing shot" },
    });
    fireEvent.change(within(shot1Card).getByLabelText(/camera preset/i), {
      target: { value: "orbit_subtle" },
    });
    fireEvent.change(within(shot1Card).getByLabelText(/duration/i), {
      target: { value: "5" },
    });
    fireEvent.click(within(shot1Card).getByRole("button", { name: /save changes/i }));

    await waitFor(() => {
      expect(api.updateShot).toHaveBeenCalledWith(
        "shot-a",
        expect.objectContaining({
          prompt: "Updated wide establishing shot",
          camera_preset: "orbit_subtle",
          duration_sec: 5,
        })
      );
    });

    // Reorder Shot 2 up (swaps order_index with Shot 1)
    vi.mocked(api.updateShot).mockClear();
    const shot2Card = screen.getByRole("article", { name: /shot 2/i });
    fireEvent.click(within(shot2Card).getByRole("button", { name: /move shot up/i }));

    await waitFor(() => {
      expect(api.updateShot).toHaveBeenCalledWith("shot-b", { order_index: 0 });
      expect(api.updateShot).toHaveBeenCalledWith("shot-a", { order_index: 1 });
    });
  });

  it("strictly disables Animate until shot status is keyframe_approved or animated", async () => {
    const draftShot = makeShot({ id: "s-draft", order_index: 0, status: "draft" });
    const pendingShot = makeShot({
      id: "s-pending",
      order_index: 1,
      status: "keyframe_pending",
    });
    const readyShot = makeShot({
      id: "s-ready",
      order_index: 2,
      status: "keyframe_ready",
      start_frame_path: "shots/s-ready/start.png",
    });
    const approvedShot = makeShot({
      id: "s-approved",
      order_index: 3,
      status: "keyframe_approved",
      start_frame_path: "shots/s-approved/start.png",
    });
    const animatedShot = makeShot({
      id: "s-animated",
      order_index: 4,
      status: "animated",
      start_frame_path: "shots/s-animated/start.png",
      base_clip_path: "shots/s-animated/clip.mp4",
    });

    vi.mocked(api.getProject).mockResolvedValue(
      makeProject([draftShot, pendingShot, readyShot, approvedShot, animatedShot])
    );
    vi.mocked(api.animateShot).mockResolvedValue({
      id: "job-anim-1",
      shot_id: "s-approved",
      project_id: "proj-1",
      stage: "stage2_animate",
      status: "queued",
      progress: 0,
      comfy_prompt_id: null,
      error_message: null,
      started_at: null,
      completed_at: null,
      created_at: "2026-12-30T10:10:00Z",
    });

    renderStoryboard();

    await waitFor(() => {
      expect(screen.getByRole("article", { name: /shot 1/i })).toBeInTheDocument();
    });

    expect(
      within(screen.getByRole("article", { name: /shot 1/i })).getByRole("button", {
        name: /^animate$/i,
      })
    ).toBeDisabled();

    expect(
      within(screen.getByRole("article", { name: /shot 2/i })).getByRole("button", {
        name: /^animate$/i,
      })
    ).toBeDisabled();

    expect(
      within(screen.getByRole("article", { name: /shot 3/i })).getByRole("button", {
        name: /^animate$/i,
      })
    ).toBeDisabled();

    const approvedCard = screen.getByRole("article", { name: /shot 4/i });
    const approvedAnimateBtn = within(approvedCard).getByRole("button", {
      name: /^animate$/i,
    });
    expect(approvedAnimateBtn).toBeEnabled();

    const animatedCard = screen.getByRole("article", { name: /shot 5/i });
    expect(
      within(animatedCard).getByRole("button", { name: /^animate$/i })
    ).toBeEnabled();

    // Toggle high-detail resolution and trigger animate on Shot 4
    fireEvent.click(within(approvedCard).getByRole("button", { name: /832x480/i }));
    fireEvent.click(approvedAnimateBtn);

    await waitFor(() => {
      expect(api.animateShot).toHaveBeenCalledWith(
        "s-approved",
        expect.objectContaining({ width: 832, height: 480 })
      );
    });
  });

  it("calls approveKeyframe when status is keyframe_ready and unlocks Animate", async () => {
    const readyShot = makeShot({
      id: "shot-ready",
      order_index: 0,
      status: "keyframe_ready",
      start_frame_path: "shots/shot-ready/start.png",
    });

    vi.mocked(api.getProject).mockResolvedValue(makeProject([readyShot]));
    vi.mocked(api.approveKeyframe).mockResolvedValue({
      ...readyShot,
      status: "keyframe_approved",
    });

    renderStoryboard();

    const card = await screen.findByRole("article", { name: /shot 1/i });
    expect(within(card).getByRole("button", { name: /^animate$/i })).toBeDisabled();

    const approveBtn = within(card).getByRole("button", {
      name: /approve keyframe/i,
    });
    expect(approveBtn).toBeEnabled();
    fireEvent.click(approveBtn);

    await waitFor(() => {
      expect(api.approveKeyframe).toHaveBeenCalledWith("shot-ready");
    });

    await waitFor(() => {
      expect(within(card).getByText(/^keyframe approved$/i)).toBeInTheDocument();
      expect(within(card).getByRole("button", { name: /^animate$/i })).toBeEnabled();
    });
  });

  it("supports Stage 1 end-frame options, job cancellation, duplicate, and delete", async () => {
    const shot = makeShot({
      id: "shot-ops",
      order_index: 0,
      status: "draft",
      prompt: "Hero steps onto neon rooftop",
    });

    vi.mocked(api.getProject).mockResolvedValue(makeProject([shot]));
    vi.mocked(api.generateKeyframe).mockResolvedValue({
      id: "job-kf-1",
      shot_id: "shot-ops",
      project_id: "proj-1",
      stage: "stage1_keyframe",
      status: "running",
      progress: 0.25,
      comfy_prompt_id: "p-1",
      error_message: null,
      started_at: "2026-12-30T10:05:00Z",
      completed_at: null,
      created_at: "2026-12-30T10:05:00Z",
    });
    vi.mocked(api.cancelJob).mockResolvedValue({
      id: "job-kf-1",
      shot_id: "shot-ops",
      project_id: "proj-1",
      stage: "stage1_keyframe",
      status: "cancelled",
      progress: 0.25,
      comfy_prompt_id: "p-1",
      error_message: null,
      started_at: "2026-12-30T10:05:00Z",
      completed_at: "2026-12-30T10:05:05Z",
      created_at: "2026-12-30T10:05:00Z",
    });
    vi.mocked(api.createShot).mockResolvedValue({
      ...shot,
      id: "shot-dup",
      order_index: 1,
    });
    vi.mocked(api.deleteShot).mockResolvedValue(undefined);

    renderStoryboard();

    const card = await screen.findByRole("article", { name: /shot 1/i });

    // Enable optional end frame inputs and generate keyframe
    fireEvent.click(within(card).getByLabelText(/include end frame/i));
    fireEvent.change(within(card).getByLabelText(/end frame prompt/i), {
      target: { value: "Hero looks over city skyline" },
    });
    fireEvent.change(within(card).getByLabelText(/end frame seed/i), {
      target: { value: "777" },
    });
    fireEvent.click(within(card).getByRole("button", { name: /generate keyframe/i }));

    await waitFor(() => {
      expect(api.generateKeyframe).toHaveBeenCalledWith("shot-ops", {
        include_end_frame: true,
        end_frame_prompt: "Hero looks over city skyline",
        end_frame_seed: 777,
      });
    });

    // Cancel active job
    const cancelBtn = await within(card).findByRole("button", { name: /cancel job/i });
    fireEvent.click(cancelBtn);
    await waitFor(() => {
      expect(api.cancelJob).toHaveBeenCalledWith("job-kf-1");
    });

    // Duplicate & delete
    fireEvent.click(within(card).getByRole("button", { name: /duplicate shot/i }));
    await waitFor(() => {
      expect(api.createShot).toHaveBeenCalledWith(
        "proj-1",
        expect.objectContaining({
          order_index: 1,
          prompt: "Hero steps onto neon rooftop",
        })
      );
    });

    fireEvent.click(within(card).getByRole("button", { name: /delete shot/i }));
    await waitFor(() => {
      expect(api.deleteShot).toHaveBeenCalledWith("shot-ops");
    });
  });

  it("renders live SSE job_update progress bar and shot_update media including video preview", async () => {
    const shot = makeShot({
      id: "shot-sse",
      order_index: 0,
      status: "draft",
    });

    vi.mocked(api.getProject).mockResolvedValue(makeProject([shot]));

    renderStoryboard();

    const card = await screen.findByRole("article", { name: /shot 1/i });
    const es = MockEventSource.instances[0];
    expect(es).toBeDefined();

    // Stage 1: keyframe_pending + job_update at 45%
    const stage1ShotUpdate: ShotUpdateEvent = {
      shot_id: "shot-sse",
      project_id: "proj-1",
      status: "keyframe_pending",
    };
    const stage1JobUpdate: JobRead = {
      id: "job-1",
      shot_id: "shot-sse",
      project_id: "proj-1",
      stage: "stage1_keyframe",
      status: "running",
      progress: 0.45,
      comfy_prompt_id: "prompt-1",
      error_message: null,
      started_at: "2026-12-30T10:01:00Z",
      completed_at: null,
      created_at: "2026-12-30T10:01:00Z",
    };

    act(() => {
      es.emit("shot_update", stage1ShotUpdate);
      es.emit("job_update", stage1JobUpdate);
    });

    await waitFor(() => {
      const progressBar = within(card).getByRole("progressbar");
      expect(progressBar).toHaveAttribute("aria-valuenow", "45");
      expect(within(card).getByText("45%")).toBeInTheDocument();
      expect(
        within(card).getByRole("button", { name: /cancel job/i })
      ).toBeInTheDocument();
    });

    // Stage 1 completes -> keyframe_ready with start_frame_path
    act(() => {
      es.emit("job_update", {
        ...stage1JobUpdate,
        status: "completed",
        progress: 1,
        completed_at: "2026-12-30T10:01:20Z",
      });
      es.emit("shot_update", {
        shot_id: "shot-sse",
        project_id: "proj-1",
        status: "keyframe_ready",
        start_frame_path: "shots/shot-sse/start.png",
      } satisfies ShotUpdateEvent);
    });

    await waitFor(() => {
      const img = within(card).getByRole("img", { name: /start frame/i });
      expect(img).toHaveAttribute(
        "src",
        api.mediaUrl("shots/shot-sse/start.png")
      );
      expect(
        within(card).getByRole("button", { name: /approve keyframe/i })
      ).toBeEnabled();
    });

    // Stage 2 completes -> animated with base_clip_path -> <video> preview renders
    act(() => {
      es.emit("shot_update", {
        shot_id: "shot-sse",
        project_id: "proj-1",
        status: "animated",
        base_clip_path: "shots/shot-sse/clip.mp4",
      } satisfies ShotUpdateEvent);
    });

    await waitFor(() => {
      const video = within(card).getByTestId("shot-video-shot-sse");
      expect(video.tagName).toBe("VIDEO");
      expect(video).toHaveAttribute(
        "src",
        api.mediaUrl("shots/shot-sse/clip.mp4")
      );
    });
  });
});
