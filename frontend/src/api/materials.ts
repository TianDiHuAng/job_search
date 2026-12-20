/**
 * Typed client for the M5 materials API (tailored resume, greeting, cover
 * letter).
 *
 * All requests go through the shared authenticated axios instance from
 * `./client` (bearer token attached by its request interceptor, `/api` base,
 * same-origin in prod). Types mirror the backend `MaterialOut` allow-list:
 * `id, job_id, resume_id, kind, content, text, engine, model, created_at,
 * updated_at` — never raw job fields, LLM keys, or credentials.
 */

import api from "./client";

/** Generation kinds supported by the backend. */
export type MaterialKind = "tailored_resume" | "greeting" | "cover_letter";

/** Engine that produced a material (`rules` is the deterministic fallback). */
export type MaterialEngine = "rules" | "llm";

/** Mirror of the backend `MaterialOut` allow-list. */
export interface Material {
  id: number;
  job_id: number;
  resume_id: number;
  kind: string;
  /** Kind-specific payload: JSON-Resume dict for tailored_resume, {text} otherwise. */
  content: Record<string, unknown>;
  /** Flattened human-readable text (greeting/cover_letter; empty for tailored_resume). */
  text: string;
  engine: string;
  model: string | null;
  created_at: string;
  updated_at: string;
}

/** Paginated `GET /api/materials` response. */
export interface MaterialPage {
  items: Material[];
  total: number;
  limit: number;
  offset: number;
}

/** Body for generating/regenerating one material. */
export interface MaterialCreate {
  kind: MaterialKind;
  resume_id?: number;
  use_llm?: boolean;
}

/** Optional filters for listing materials. */
export interface MaterialListFilters {
  job_id?: number;
  kind?: string;
  limit?: number;
  offset?: number;
}

/** `POST /api/jobs/{jobId}/materials` — generate or regenerate one material. */
export async function createMaterial(
  jobId: number,
  payload: MaterialCreate,
): Promise<Material> {
  const { data } = await api.post<Material>(`/jobs/${jobId}/materials`, payload);
  return data;
}

/** `GET /api/materials` — the caller's materials, newest first. */
export async function listMaterials(
  filters: MaterialListFilters = {},
): Promise<MaterialPage> {
  const params: Record<string, string | number> = {};
  if (filters.job_id != null) params.job_id = filters.job_id;
  if (filters.kind) params.kind = filters.kind;
  if (filters.limit != null) params.limit = filters.limit;
  if (filters.offset != null) params.offset = filters.offset;
  const { data } = await api.get<MaterialPage>("/materials", { params });
  return data;
}

/** `GET /api/materials/{materialId}` — one owned material. */
export async function getMaterial(materialId: number): Promise<Material> {
  const { data } = await api.get<Material>(`/materials/${materialId}`);
  return data;
}

/** `DELETE /api/materials/{materialId}` — delete one owned material (204). */
export async function deleteMaterial(materialId: number): Promise<void> {
  await api.delete(`/materials/${materialId}`);
}

export default {
  createMaterial,
  listMaterials,
  getMaterial,
  deleteMaterial,
};
