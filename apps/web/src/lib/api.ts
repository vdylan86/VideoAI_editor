import type {
  AnimateShotRequest, CharacterCreateInput, CharacterRead, ExportCreate, ExportRead,
  GenerateKeyframeRequest, HealthResponse, JobRead, ListJobsParams, LocationCreateInput,
  LocationRead, ProjectCreate, ProjectDetailRead, ProjectRead, ProjectUpdate, ShotCreate,
  ShotRead, ShotUpdate,
} from "./types";

export const API_BASE_URL = process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000";

export function mediaUrl(relPath: string | null | undefined): string {
  const normalized = relPath?.replace(/^\/+/, "");
  return normalized ? `${API_BASE_URL}/media/${normalized}` : "";
}

export class ApiError extends Error {
  constructor(public status: number, public detail: string, public body?: unknown) {
    super(detail);
    this.name = "ApiError";
  }
}

function extractErrorDetail(body: unknown, fallback: string): string {
  if (!body || typeof body !== "object" || !("detail" in body)) return fallback;
  const detail = (body as { detail?: unknown }).detail;
  if (typeof detail === "string" && detail.trim()) return detail;
  if (Array.isArray(detail) && detail.length > 0) {
    return detail
      .map((item) => (item && typeof item === "object" && "msg" in item ? String((item as { msg: unknown }).msg) : JSON.stringify(item)))
      .join("; ");
  }
  return fallback;
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const isFormData = typeof FormData !== "undefined" && init?.body instanceof FormData;
  const headers = new Headers(init?.headers);
  if (!isFormData && init?.body !== undefined && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");

  const response = await fetch(`${API_BASE_URL}${path}`, { ...init, headers });
  if (response.status === 204) return undefined as T;

  const contentType = response.headers?.get("content-type") ?? "";
  let parsedBody: unknown;
  if (contentType.includes("application/json") || typeof response.json === "function") {
    try { parsedBody = await response.json(); } catch { parsedBody = undefined; }
  }
  if (!response.ok) {
    throw new ApiError(response.status, extractErrorDetail(parsedBody, `Request failed with status ${response.status}`), parsedBody);
  }
  return parsedBody as T;
}

const json = (method: string, payload?: unknown): RequestInit => ({
  method,
  body: payload !== undefined ? JSON.stringify(payload) : undefined,
});
const enc = encodeURIComponent;

function toFormData(entries: Record<string, string | Blob | Blob[]>): FormData {
  const body = new FormData();
  for (const [k, v] of Object.entries(entries)) {
    if (Array.isArray(v)) v.forEach((item) => body.append(k, item));
    else body.append(k, v);
  }
  return body;
}

export const fetchHealth = (signal?: AbortSignal) => requestJson<HealthResponse>("/health", { method: "GET", cache: "no-store", signal });
export const listProjects = () => requestJson<ProjectRead[]>("/api/projects", { method: "GET" });
export const createProject = (payload: ProjectCreate) => requestJson<ProjectRead>("/api/projects", json("POST", payload));
export const getProject = (id: string) => requestJson<ProjectDetailRead>(`/api/projects/${enc(id)}`, { method: "GET" });
export const updateProject = (id: string, payload: ProjectUpdate) => requestJson<ProjectRead>(`/api/projects/${enc(id)}`, json("PATCH", payload));
export const deleteProject = (id: string) => requestJson<void>(`/api/projects/${enc(id)}`, { method: "DELETE" });

export const listCharacters = () => requestJson<CharacterRead[]>("/api/characters", { method: "GET" });
export const createCharacter = (input: FormData | CharacterCreateInput) =>
  requestJson<CharacterRead>("/api/characters", {
    method: "POST",
    body: input instanceof FormData ? input : toFormData({ name: input.name, prompt_tokens: input.prompt_tokens, face_weight: String(input.face_weight ?? 0.85), files: input.files }),
  });
export const deleteCharacter = (id: string) => requestJson<void>(`/api/characters/${enc(id)}`, { method: "DELETE" });

export const listLocations = () => requestJson<LocationRead[]>("/api/locations", { method: "GET" });
export const createLocation = (input: FormData | LocationCreateInput) =>
  requestJson<LocationRead>("/api/locations", {
    method: "POST",
    body: input instanceof FormData ? input : toFormData({ name: input.name, prompt_tokens: input.prompt_tokens, scene_weight: String(input.scene_weight ?? 0.65), file: input.file }),
  });
export const deleteLocation = (id: string) => requestJson<void>(`/api/locations/${enc(id)}`, { method: "DELETE" });

export const createShot = (projectId: string, payload: ShotCreate) => requestJson<ShotRead>(`/api/projects/${enc(projectId)}/shots`, json("POST", payload));
export const updateShot = (shotId: string, payload: ShotUpdate) => requestJson<ShotRead>(`/api/shots/${enc(shotId)}`, json("PATCH", payload));
export const deleteShot = (shotId: string) => requestJson<void>(`/api/shots/${enc(shotId)}`, { method: "DELETE" });
export const generateKeyframe = (shotId: string, payload?: GenerateKeyframeRequest) => requestJson<JobRead>(`/api/shots/${enc(shotId)}/generate-keyframe`, json("POST", payload));
export const approveKeyframe = (shotId: string) => requestJson<ShotRead>(`/api/shots/${enc(shotId)}/approve-keyframe`, { method: "POST" });
export const animateShot = (shotId: string, payload?: AnimateShotRequest) => requestJson<JobRead>(`/api/shots/${enc(shotId)}/animate`, json("POST", payload));

export const triggerExport = (projectId: string, payload?: ExportCreate) => requestJson<JobRead>(`/api/projects/${enc(projectId)}/export`, json("POST", payload));
export const listExports = (projectId: string) => requestJson<ExportRead[]>(`/api/projects/${enc(projectId)}/exports`, { method: "GET" });

export const listJobs = (params?: ListJobsParams) => {
  const qs = new URLSearchParams(
    Object.entries({ project_id: params?.project_id, status: params?.status, limit: params?.limit !== undefined ? String(params.limit) : undefined })
      .filter((entry): entry is [string, string] => Boolean(entry[1]))
  ).toString();
  return requestJson<JobRead[]>(`/api/jobs${qs ? `?${qs}` : ""}`, { method: "GET" });
};
export const cancelJob = (jobId: string) => requestJson<JobRead>(`/api/jobs/${enc(jobId)}/cancel`, { method: "POST" });
