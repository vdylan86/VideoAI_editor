import type {
  AnimateShotRequest,
  CharacterCreateInput,
  CharacterRead,
  ExportCreate,
  ExportRead,
  GenerateKeyframeRequest,
  HealthResponse,
  JobRead,
  ListJobsParams,
  LocationCreateInput,
  LocationRead,
  ProjectCreate,
  ProjectDetailRead,
  ProjectRead,
  ProjectUpdate,
  ShotCreate,
  ShotRead,
  ShotUpdate,
} from "./types";

export const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000";

export function mediaUrl(relPath: string | null | undefined): string {
  if (!relPath) {
    return "";
  }
  const normalized = relPath.replace(/^\/+/, "");
  if (!normalized) {
    return "";
  }
  return `${API_BASE_URL}/media/${normalized}`;
}

export class ApiError extends Error {
  status: number;
  detail: string;
  body?: unknown;

  constructor(status: number, detail: string, body?: unknown) {
    super(detail);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
    this.body = body;
  }
}

function extractErrorDetail(body: unknown, fallback: string): string {
  if (body && typeof body === "object" && "detail" in body) {
    const detail = (body as { detail?: unknown }).detail;
    if (typeof detail === "string" && detail.trim().length > 0) {
      return detail;
    }
    if (Array.isArray(detail) && detail.length > 0) {
      return detail
        .map((item) =>
          item && typeof item === "object" && "msg" in item
            ? String((item as { msg: unknown }).msg)
            : JSON.stringify(item)
        )
        .join("; ");
    }
  }
  return fallback;
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const url = `${API_BASE_URL}${path}`;
  const isFormData =
    typeof FormData !== "undefined" && init?.body instanceof FormData;

  const headers = new Headers(init?.headers);
  if (!isFormData && init?.body !== undefined && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const response = await fetch(url, {
    ...init,
    headers,
  });

  if (response.status === 204) {
    return undefined as T;
  }

  const contentType = response.headers?.get("content-type") ?? "";
  let parsedBody: unknown = undefined;
  if (contentType.includes("application/json") || typeof response.json === "function") {
    try {
      parsedBody = await response.json();
    } catch {
      parsedBody = undefined;
    }
  }

  if (!response.ok) {
    const fallback = `Request failed with status ${response.status}`;
    throw new ApiError(
      response.status,
      extractErrorDetail(parsedBody, fallback),
      parsedBody
    );
  }

  return parsedBody as T;
}

export async function fetchHealth(signal?: AbortSignal): Promise<HealthResponse> {
  return requestJson<HealthResponse>("/health", {
    method: "GET",
    cache: "no-store",
    signal,
  });
}

// Projects
export async function listProjects(): Promise<ProjectRead[]> {
  return requestJson<ProjectRead[]>("/api/projects", { method: "GET" });
}

export async function createProject(
  payload: ProjectCreate
): Promise<ProjectRead> {
  return requestJson<ProjectRead>("/api/projects", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function getProject(projectId: string): Promise<ProjectDetailRead> {
  return requestJson<ProjectDetailRead>(
    `/api/projects/${encodeURIComponent(projectId)}`,
    { method: "GET" }
  );
}

export async function updateProject(
  projectId: string,
  payload: ProjectUpdate
): Promise<ProjectRead> {
  return requestJson<ProjectRead>(
    `/api/projects/${encodeURIComponent(projectId)}`,
    {
      method: "PATCH",
      body: JSON.stringify(payload),
    }
  );
}

export async function deleteProject(projectId: string): Promise<void> {
  return requestJson<void>(`/api/projects/${encodeURIComponent(projectId)}`, {
    method: "DELETE",
  });
}

// Characters
export async function listCharacters(): Promise<CharacterRead[]> {
  return requestJson<CharacterRead[]>("/api/characters", { method: "GET" });
}

export async function createCharacter(
  input: FormData | CharacterCreateInput
): Promise<CharacterRead> {
  let body: FormData;
  if (input instanceof FormData) {
    body = input;
  } else {
    body = new FormData();
    body.append("name", input.name);
    body.append("prompt_tokens", input.prompt_tokens);
    body.append("face_weight", String(input.face_weight ?? 0.85));
    for (const file of input.files) {
      body.append("files", file);
    }
  }
  return requestJson<CharacterRead>("/api/characters", {
    method: "POST",
    body,
  });
}

export async function deleteCharacter(characterId: string): Promise<void> {
  return requestJson<void>(
    `/api/characters/${encodeURIComponent(characterId)}`,
    { method: "DELETE" }
  );
}

// Locations
export async function listLocations(): Promise<LocationRead[]> {
  return requestJson<LocationRead[]>("/api/locations", { method: "GET" });
}

export async function createLocation(
  input: FormData | LocationCreateInput
): Promise<LocationRead> {
  let body: FormData;
  if (input instanceof FormData) {
    body = input;
  } else {
    body = new FormData();
    body.append("name", input.name);
    body.append("prompt_tokens", input.prompt_tokens);
    body.append("scene_weight", String(input.scene_weight ?? 0.65));
    body.append("file", input.file);
  }
  return requestJson<LocationRead>("/api/locations", {
    method: "POST",
    body,
  });
}

export async function deleteLocation(locationId: string): Promise<void> {
  return requestJson<void>(`/api/locations/${encodeURIComponent(locationId)}`, {
    method: "DELETE",
  });
}

// Shots
export async function createShot(
  projectId: string,
  payload: ShotCreate
): Promise<ShotRead> {
  return requestJson<ShotRead>(
    `/api/projects/${encodeURIComponent(projectId)}/shots`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    }
  );
}

export async function updateShot(
  shotId: string,
  payload: ShotUpdate
): Promise<ShotRead> {
  return requestJson<ShotRead>(`/api/shots/${encodeURIComponent(shotId)}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export async function deleteShot(shotId: string): Promise<void> {
  return requestJson<void>(`/api/shots/${encodeURIComponent(shotId)}`, {
    method: "DELETE",
  });
}

export async function generateKeyframe(
  shotId: string,
  payload?: GenerateKeyframeRequest
): Promise<JobRead> {
  return requestJson<JobRead>(
    `/api/shots/${encodeURIComponent(shotId)}/generate-keyframe`,
    {
      method: "POST",
      body: payload ? JSON.stringify(payload) : undefined,
    }
  );
}

export async function approveKeyframe(shotId: string): Promise<ShotRead> {
  return requestJson<ShotRead>(
    `/api/shots/${encodeURIComponent(shotId)}/approve-keyframe`,
    { method: "POST" }
  );
}

export async function animateShot(
  shotId: string,
  payload?: AnimateShotRequest
): Promise<JobRead> {
  return requestJson<JobRead>(
    `/api/shots/${encodeURIComponent(shotId)}/animate`,
    {
      method: "POST",
      body: payload ? JSON.stringify(payload) : undefined,
    }
  );
}

// Exports
export async function triggerExport(
  projectId: string,
  payload?: ExportCreate
): Promise<JobRead> {
  return requestJson<JobRead>(
    `/api/projects/${encodeURIComponent(projectId)}/export`,
    {
      method: "POST",
      body: payload ? JSON.stringify(payload) : undefined,
    }
  );
}

export async function listExports(projectId: string): Promise<ExportRead[]> {
  return requestJson<ExportRead[]>(
    `/api/projects/${encodeURIComponent(projectId)}/exports`,
    { method: "GET" }
  );
}

// Jobs
export async function listJobs(params?: ListJobsParams): Promise<JobRead[]> {
  const search = new URLSearchParams();
  if (params?.project_id) {
    search.set("project_id", params.project_id);
  }
  if (params?.status) {
    search.set("status", params.status);
  }
  if (params?.limit !== undefined) {
    search.set("limit", String(params.limit));
  }
  const qs = search.toString();
  return requestJson<JobRead[]>(`/api/jobs${qs ? `?${qs}` : ""}`, {
    method: "GET",
  });
}

export async function cancelJob(jobId: string): Promise<JobRead> {
  return requestJson<JobRead>(
    `/api/jobs/${encodeURIComponent(jobId)}/cancel`,
    { method: "POST" }
  );
}
