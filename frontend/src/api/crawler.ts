/**
 * Typed client for the crawler / job-pool API.
 *
 * REST calls go through the shared authenticated axios instance (bearer token
 * attached by an interceptor). The task event stream is an SSE endpoint that
 * MUST authenticate with an `Authorization: Bearer` header on a `fetch`
 * streaming reader — never by putting the JWT in the URL — so it is implemented
 * here directly. When streaming is unavailable the stream falls back to polling
 * `GET /api/crawl-tasks/{id}`.
 */

import api, { getStoredToken } from "./client";

/** Relative API base, matching the axios instance's `baseURL`. */
const API_BASE = "/api";

export type SessionStatus = "needs_login" | "ready" | "expired" | "error";

/** One selectable crawl site (generic id + human label). */
export interface SiteOption {
  id: string;
  label: string;
}

/**
 * Supported crawl sites, mirroring the backend `SITE_REGISTRY`
 * (boss/liepin/shixiseng). Boss stays first so it remains the default.
 */
export const SUPPORTED_SITES: readonly SiteOption[] = [
  { id: "boss", label: "Boss 直聘" },
  { id: "liepin", label: "猎聘" },
  { id: "shixiseng", label: "实习僧" },
];

/** Default selected site (existing behavior: Boss). */
export const DEFAULT_SITE = "boss";

export type TaskStatus =
  | "queued"
  | "running"
  | "paused"
  | "completed"
  | "failed"
  | "cancelled";

export const TERMINAL_TASK_STATUSES: ReadonlySet<TaskStatus> = new Set<TaskStatus>([
  "completed",
  "failed",
  "cancelled",
]);

export interface SiteSession {
  site: string;
  status: SessionStatus;
  last_error: string | null;
  updated_at: string | null;
}

export interface LoginFlow {
  flow_id: string;
  state: string;
  message: string | null;
}

export interface JobPreference {
  target_roles: string[];
  cities: string[];
  salary_min: number | null;
  salary_max: number | null;
  job_type: string | null;
  experience_level: string | null;
  degree: string | null;
  remote_ok: boolean;
  updated_at?: string | null;
}

export type JobPreferencePayload = Omit<JobPreference, "updated_at">;

export interface CrawlParams {
  keywords: string[];
  cities: string[];
  max_pages: number;
  filters: Record<string, unknown>;
}

export interface CrawlTaskCreate {
  site: string;
  params: CrawlParams;
}

export interface CrawlTask {
  id: number;
  site: string;
  status: TaskStatus;
  params: Record<string, unknown>;
  checkpoint: Record<string, unknown>;
  progress: Record<string, unknown>;
  stats: Record<string, unknown>;
  error_code: string | null;
  error_message: string | null;
  created_at: string;
  updated_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface CrawlTaskEvent {
  sequence: number;
  kind: string;
  message: string;
  payload: Record<string, unknown>;
  created_at?: string | null;
}

export interface Job {
  id: number;
  site: string;
  external_id: string | null;
  url: string;
  title: string;
  company: string;
  company_info: string | null;
  city: string | null;
  salary_text: string | null;
  salary_min: number | null;
  salary_max: number | null;
  salary_unit: string | null;
  experience_text: string | null;
  exp_level: string | null;
  degree_text: string | null;
  degree_level: string | null;
  tags: string[];
  jd: string | null;
  /** Optional enriched detail block (contact, address, benefits, company meta). */
  detail?: Record<string, unknown> | null;
  source: string | null;
  crawled_at: string;
  created_at: string;
  updated_at: string;
}

export interface JobPage {
  items: Job[];
  total: number;
  limit: number;
  offset: number;
}

export interface JobFilters {
  site?: string;
  title?: string;
  company?: string;
  location?: string;
  limit?: number;
  offset?: number;
}

// ---------------------------------------------------------------------------
// Sessions / login
// ---------------------------------------------------------------------------

export async function listSiteSessions(site?: string): Promise<SiteSession[]> {
  const { data } = await api.get<SiteSession[]>(
    "/site-sessions",
    site ? { params: { site } } : undefined,
  );
  return data;
}

export async function beginSiteLogin(site: string): Promise<LoginFlow> {
  const { data } = await api.post<LoginFlow>(`/site-sessions/${site}/login`);
  return data;
}

export async function getSiteLogin(site: string, flowId: string): Promise<LoginFlow> {
  const { data } = await api.get<LoginFlow>(`/site-sessions/${site}/login/${flowId}`);
  return data;
}

// ---------------------------------------------------------------------------
// Preferences
// ---------------------------------------------------------------------------

export async function getPreferences(): Promise<JobPreference> {
  const { data } = await api.get<JobPreference>("/preferences");
  return data;
}

export async function putPreferences(
  payload: JobPreferencePayload,
): Promise<JobPreference> {
  const { data } = await api.put<JobPreference>("/preferences", payload);
  return data;
}

// ---------------------------------------------------------------------------
// Crawl tasks
// ---------------------------------------------------------------------------

export async function createCrawlTask(input: CrawlTaskCreate): Promise<CrawlTask> {
  const { data } = await api.post<CrawlTask>("/crawl-tasks", input);
  return data;
}

export async function listCrawlTasks(): Promise<CrawlTask[]> {
  const { data } = await api.get<CrawlTask[]>("/crawl-tasks");
  return data;
}

export async function getCrawlTask(taskId: number): Promise<CrawlTask> {
  const { data } = await api.get<CrawlTask>(`/crawl-tasks/${taskId}`);
  return data;
}

export async function pauseCrawlTask(taskId: number): Promise<CrawlTask> {
  const { data } = await api.post<CrawlTask>(`/crawl-tasks/${taskId}/pause`);
  return data;
}

export async function resumeCrawlTask(taskId: number): Promise<CrawlTask> {
  const { data } = await api.post<CrawlTask>(`/crawl-tasks/${taskId}/resume`);
  return data;
}

export async function cancelCrawlTask(taskId: number): Promise<CrawlTask> {
  const { data } = await api.post<CrawlTask>(`/crawl-tasks/${taskId}/cancel`);
  return data;
}

// ---------------------------------------------------------------------------
// Jobs
// ---------------------------------------------------------------------------

export async function listJobs(filters: JobFilters = {}): Promise<JobPage> {
  const params: Record<string, string | number> = {};
  if (filters.site) params.site = filters.site;
  if (filters.title) params.title = filters.title;
  if (filters.company) params.company = filters.company;
  if (filters.location) params.location = filters.location;
  if (filters.limit != null) params.limit = filters.limit;
  if (filters.offset != null) params.offset = filters.offset;
  const { data } = await api.get<JobPage>("/jobs", { params });
  return data;
}

export async function getJob(jobId: number): Promise<Job> {
  const { data } = await api.get<Job>(`/jobs/${jobId}`);
  return data;
}

// ---------------------------------------------------------------------------
// SSE task event stream (authenticated fetch reader) + polling fallback
// ---------------------------------------------------------------------------

export interface CrawlStreamHandlers {
  /** Called for every parsed event (used to update progress). */
  onEvent?: (event: CrawlTaskEvent) => void;
  /** Called with a full task snapshot from the polling fallback. */
  onTask?: (task: CrawlTask) => void;
  /** Called once when a terminal event/status is observed. */
  onTerminal?: (status: TaskStatus) => void;
  /** Called when the stream/fallback encounters an error. */
  onError?: (error: unknown) => void;
}

export interface CrawlStreamOptions {
  /** Last event sequence already seen; replayed events are skipped by the server. */
  lastEventId?: number;
  signal?: AbortSignal;
  /** Delay between polling fallback requests (ms). */
  pollIntervalMs?: number;
  /** Maximum polling attempts before giving up. */
  maxPolls?: number;
}

interface ParsedSse {
  id?: number;
  event?: string;
  data?: string;
}

function parseSseBlock(block: string): ParsedSse | null {
  const parsed: ParsedSse = {};
  const dataLines: string[] = [];
  for (const rawLine of block.split("\n")) {
    const line = rawLine.replace(/\r$/, "");
    if (!line || line.startsWith(":")) continue;
    const colon = line.indexOf(":");
    const field = colon === -1 ? line : line.slice(0, colon);
    let value = colon === -1 ? "" : line.slice(colon + 1);
    if (value.startsWith(" ")) value = value.slice(1);
    if (field === "id") {
      const id = Number(value);
      if (Number.isFinite(id)) parsed.id = id;
    } else if (field === "event") {
      parsed.event = value;
    } else if (field === "data") {
      dataLines.push(value);
    }
  }
  if (dataLines.length === 0 && parsed.event === undefined) {
    return null;
  }
  parsed.data = dataLines.join("\n");
  return parsed;
}

function decodeChunk(value: unknown): string {
  if (typeof value === "string") return value;
  if (value instanceof Uint8Array) {
    if (typeof TextDecoder !== "undefined") {
      return new TextDecoder().decode(value, { stream: true });
    }
    return Array.from(value)
      .map((byte) => String.fromCharCode(byte))
      .join("");
  }
  return "";
}

function toTaskEvent(parsed: ParsedSse): CrawlTaskEvent | null {
  let payload: Record<string, unknown> = {};
  let sequence = parsed.id ?? 0;
  let kind = parsed.event ?? "message";
  let message = "";
  if (parsed.data) {
    try {
      const decoded = JSON.parse(parsed.data) as Record<string, unknown>;
      if (typeof decoded.sequence === "number") sequence = decoded.sequence;
      if (typeof decoded.kind === "string") kind = decoded.kind;
      if (typeof decoded.message === "string") message = decoded.message;
      if (decoded.payload && typeof decoded.payload === "object") {
        payload = decoded.payload as Record<string, unknown>;
      }
    } catch {
      message = parsed.data;
    }
  }
  return {
    sequence,
    kind,
    message,
    payload,
    created_at: typeof payload.created_at === "string" ? payload.created_at : null,
  };
}

function isAbortError(error: unknown): boolean {
  return (
    typeof error === "object" &&
    error !== null &&
    "name" in error &&
    (error as { name?: unknown }).name === "AbortError"
  );
}

function sleep(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    if (signal?.aborted) {
      resolve();
      return;
    }
    const timer = setTimeout(resolve, ms);
    signal?.addEventListener(
      "abort",
      () => {
        clearTimeout(timer);
        resolve();
      },
      { once: true },
    );
  });
}

async function pollTask(
  taskId: number,
  handlers: CrawlStreamHandlers,
  options: CrawlStreamOptions,
): Promise<void> {
  const interval = options.pollIntervalMs ?? 1500;
  const maxPolls = options.maxPolls ?? 60;
  for (let attempt = 0; attempt < maxPolls; attempt += 1) {
    if (options.signal?.aborted) return;
    try {
      const task = await getCrawlTask(taskId);
      handlers.onTask?.(task);
      if (TERMINAL_TASK_STATUSES.has(task.status)) {
        handlers.onTerminal?.(task.status);
        return;
      }
    } catch (error) {
      handlers.onError?.(error);
    }
    await sleep(interval, options.signal);
  }
}

/**
 * Consume `GET /api/crawl-tasks/{id}/events` with an authenticated fetch reader.
 *
 * The bearer token comes from `getStoredToken()` and is sent as an
 * `Authorization` header (never in the URL). `Last-Event-ID` enables replay.
 * If the connection fails, returns a non-OK status, or closes before a terminal
 * event, the function transparently falls back to polling the task detail.
 */
export async function streamCrawlTaskEvents(
  taskId: number,
  handlers: CrawlStreamHandlers = {},
  options: CrawlStreamOptions = {},
): Promise<void> {
  const token = getStoredToken();
  const headers: Record<string, string> = { Accept: "text/event-stream" };
  if (token) headers.Authorization = `Bearer ${token}`;
  if (options.lastEventId != null && options.lastEventId > 0) {
    headers["Last-Event-ID"] = String(options.lastEventId);
  }

  let terminated = false;
  let lastSequence = options.lastEventId ?? 0;

  try {
    const response = await fetch(`${API_BASE}/crawl-tasks/${taskId}/events`, {
      headers,
      signal: options.signal,
    });
    if (!response || !response.ok || !response.body) {
      throw new Error(`Event stream unavailable (HTTP ${response?.status ?? "?"}).`);
    }

    const reader = response.body.getReader();
    let buffer = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (options.signal?.aborted) return;
      if (done) break;
      buffer += decodeChunk(value);
      let boundary = buffer.indexOf("\n\n");
      while (boundary !== -1) {
        const block = buffer.slice(0, boundary);
        buffer = buffer.slice(boundary + 2);
        const parsed = parseSseBlock(block);
        if (parsed) {
          if (parsed.id != null) lastSequence = parsed.id;
          const event = toTaskEvent(parsed);
          if (event) {
            handlers.onEvent?.(event);
            lastSequence = Math.max(lastSequence, event.sequence);
            if (TERMINAL_TASK_STATUSES.has(event.kind as TaskStatus)) {
              terminated = true;
              handlers.onTerminal?.(event.kind as TaskStatus);
              return;
            }
          }
        }
        boundary = buffer.indexOf("\n\n");
      }
    }
    if (!terminated) {
      throw new Error("Event stream closed before a terminal event.");
    }
  } catch (error) {
    if (isAbortError(error) || options.signal?.aborted) return;
    handlers.onError?.(error);
  }

  if (!terminated && !options.signal?.aborted) {
    await pollTask(taskId, handlers, { ...options, lastEventId: lastSequence });
  }
}
