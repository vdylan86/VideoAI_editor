import React from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import { vi } from "vitest";
import type { JobRead, ProjectDetailRead, ShotRead } from "@/lib/types";
import { StudioProvider } from "@/store/StudioProvider";

export class MockEventSource {
  static instances: MockEventSource[] = [];
  url: string;
  onopen: ((ev: Event) => void) | null = null;
  onerror: ((ev: Event) => void) | null = null;
  private listeners = new Map<string, Set<(ev: Event) => void>>();

  constructor(url: string) {
    this.url = url;
    MockEventSource.instances.push(this);
    queueMicrotask(() => this.onopen?.(new Event("open")));
  }
  addEventListener(type: string, listener: EventListenerOrEventListenerObject) {
    const fn = typeof listener === "function" ? listener : (ev: Event) => listener.handleEvent(ev);
    const set = this.listeners.get(type) ?? new Set();
    set.add(fn);
    this.listeners.set(type, set);
  }
  removeEventListener(type: string, listener: EventListenerOrEventListenerObject) {
    if (typeof listener === "function") this.listeners.get(type)?.delete(listener);
  }
  close() { this.listeners.clear(); }
  emit(type: string, payload: unknown) {
    const event = new MessageEvent(type, { data: JSON.stringify(payload) });
    this.listeners.get(type)?.forEach((fn) => fn(event));
  }
}

export function setupMockEventSource() {
  const original = globalThis.EventSource;
  MockEventSource.instances = [];
  globalThis.EventSource = MockEventSource as unknown as typeof EventSource;
  return () => { globalThis.EventSource = original; };
}

export function setupMockObjectUrls() {
  const [origCreate, origRevoke] = [URL.createObjectURL, URL.revokeObjectURL];
  URL.createObjectURL = vi.fn((file: Blob) => `blob:preview-${(file as File).name ?? "file"}`);
  URL.revokeObjectURL = vi.fn();
  return () => { URL.createObjectURL = origCreate; URL.revokeObjectURL = origRevoke; };
}

export const makeImageFile = (name: string, type = "image/png") => new File(["binary-image-data"], name, { type });

export const makeShot = (overrides: Partial<ShotRead> = {}): ShotRead => ({
  id: "shot-1", project_id: "proj-1", order_index: 0, prompt: "Aria walks down the neon alley in heavy rain",
  negative_prompt: "blurry, deformed", character_id: "char-1", location_id: "loc-1", camera_preset: "dolly_in",
  duration_sec: 3, seed: 42, status: "draft", start_frame_path: null, end_frame_path: null, base_clip_path: null,
  created_at: "2026-12-30T10:00:00Z", updated_at: "2026-12-30T10:00:00Z", ...overrides,
});

export const makeProject = (shots: ShotRead[], overrides: Partial<ProjectDetailRead> = {}): ProjectDetailRead => ({
  id: "proj-1", name: "Neon Alley Chase", description: "Rain-slicked cyberpunk pursuit sequence.",
  created_at: "2026-12-30T08:00:00Z", updated_at: "2026-12-30T10:00:00Z", shots, ...overrides,
});

export const makeJob = (overrides: Partial<JobRead> = {}): JobRead => ({
  id: "job-1", shot_id: "shot-1", project_id: "proj-1", stage: "stage1_keyframe", status: "queued",
  progress: 0, comfy_prompt_id: null, error_message: null, started_at: null, completed_at: null,
  created_at: "2026-12-30T10:00:00Z", ...overrides,
});

export const renderWithStudio = (ui: React.ReactElement) => render(<StudioProvider>{ui}</StudioProvider>);

export const changeInput = (label: RegExp, value: string, scope?: { getByLabelText: typeof screen.getByLabelText }) =>
  fireEvent.change((scope ?? screen).getByLabelText(label), { target: { value } });
