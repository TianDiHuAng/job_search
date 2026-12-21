/**
 * Typed client for the M6 application-tracking / kanban API.
 *
 * All requests go through the shared authenticated axios instance from
 * `./client` (bearer token attached by its request interceptor, `/api` base,
 * same-origin in prod). Types mirror the backend `ApplicationOut` allow-list:
 * the application's own scalar fields, a compact job summary
 * (`id, title, company, city, url, site`), an optional match `score` and the
 * status `events` timeline — never raw job fields, LLM keys, or credentials.
 */

import api from "./client";
import type { Material } from "./materials";

/** Statuses of the application kanban workflow. */
export type ApplicationStatus =
  | "saved"
  | "preparing"
  | "applied"
  | "interviewing"
  | "offer"
  | "rejected"
  | "archived";

/** Compact job reference embedded in an application (allow-listed fields). */
export interface ApplicationJob {
  id: number;
  title: string;
  company: string;
  city: string | null;
  url: string;
  site: string;
}

/** One status/timeline event of an application. */
export interface ApplicationEvent {
  id: number;
  kind: string;
  note: string;
  sequence: number;
  created_at: string;
}

/** Mirror of the backend `ApplicationOut` allow-list. */
export interface Application {
  id: number;
  job_id: number;
  resume_id: number | null;
  status: string;
  notes: string;
  applied_at: string | null;
  /** Follow-up reminder time (ISO datetime), or null when unset. */
  next_follow_up_at: string | null;
  created_at: string;
  updated_at: string;
  job: ApplicationJob;
  /** Best-effort match score (null when no match report exists). */
  score: number | null;
  events: ApplicationEvent[];
}

/** Paginated `GET /api/applications` response. */
export interface ApplicationPage {
  items: Application[];
  total: number;
  limit: number;
  offset: number;
}

/** Body for `POST /api/applications` (create-or-return, idempotent per user+job). */
export interface ApplicationCreate {
  job_id: number;
  resume_id?: number;
}

/** Body for `POST /api/applications/prepare`. */
export interface ApplicationPrepareRequest {
  job_id: number;
  resume_id?: number;
  use_llm?: boolean;
}

/** The two guaranteed materials returned by the prepare assist. */
export interface PreparedMaterials {
  tailored_resume: Material;
  greeting: Material;
}

/** `POST /api/applications/prepare` response. */
export interface ApplicationPrepareResult {
  application: Application;
  job_url: string;
  materials: PreparedMaterials;
}

/** Optional filters for listing applications. */
export interface ApplicationListFilters {
  status?: string;
  limit?: number;
  offset?: number;
}

/** Body for `PATCH /api/applications/{id}` (status move and/or notes edit). */
export interface ApplicationUpdate {
  status?: string;
  notes?: string;
  /** Follow-up reminder time (ISO datetime); pass null to clear it. */
  next_follow_up_at?: string | null;
}

/** `POST /api/applications` — create-or-return the caller's application for a job. */
export async function createApplication(
  payload: ApplicationCreate,
): Promise<Application> {
  const { data } = await api.post<Application>("/applications", payload);
  return data;
}

/** `POST /api/applications/prepare` — prepare materials and record `preparing`. */
export async function prepareApplication(
  payload: ApplicationPrepareRequest,
): Promise<ApplicationPrepareResult> {
  const { data } = await api.post<ApplicationPrepareResult>(
    "/applications/prepare",
    payload,
  );
  return data;
}

/** `GET /api/applications` — the caller's applications (newest first). */
export async function listApplications(
  filters: ApplicationListFilters = {},
): Promise<ApplicationPage> {
  const params: Record<string, string | number> = {};
  if (filters.status) params.status = filters.status;
  if (filters.limit != null) params.limit = filters.limit;
  if (filters.offset != null) params.offset = filters.offset;
  const { data } = await api.get<ApplicationPage>("/applications", { params });
  return data;
}

/** `GET /api/applications/{applicationId}` — one owned application (with events). */
export async function getApplication(
  applicationId: number,
): Promise<Application> {
  const { data } = await api.get<Application>(`/applications/${applicationId}`);
  return data;
}

/** `PATCH /api/applications/{applicationId}` — move status and/or edit notes. */
export async function updateApplication(
  applicationId: number,
  payload: ApplicationUpdate,
): Promise<Application> {
  const { data } = await api.patch<Application>(
    `/applications/${applicationId}`,
    payload,
  );
  return data;
}

/** `DELETE /api/applications/{applicationId}` — delete one owned application (204). */
export async function deleteApplication(applicationId: number): Promise<void> {
  await api.delete(`/applications/${applicationId}`);
}

export default {
  createApplication,
  prepareApplication,
  listApplications,
  getApplication,
  updateApplication,
  deleteApplication,
};
