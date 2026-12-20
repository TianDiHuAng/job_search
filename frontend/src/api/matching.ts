/**
 * Typed client for the M4 match-report API.
 *
 * All requests go through the shared authenticated axios instance from
 * `./client` (bearer token attached by its request interceptor, `/api` base,
 * same-origin in prod). Types mirror the backend `MatchReportOut` allow-list:
 * derived fields only — never raw job fields, JD, or credentials.
 */

import api from "./client";

/** Verdict buckets emitted by the backend rules/LLM scorer. */
export type MatchVerdict = "strong" | "good" | "fair" | "weak";

/** Scoring engine that produced a report. */
export type MatchEngine = "rules" | "llm" | "hybrid";

/**
 * One scored dimension. `score` is null when the dimension had no signal
 * (neutral); `weight` is the pre-renormalisation weight; `detail` is a short
 * human-readable explanation.
 */
export interface MatchDimension {
  score: number | null;
  weight: number;
  detail: string;
}

/** Dimension map keyed by skill/experience/education/salary/location/remote. */
export type MatchDimensions = Record<string, MatchDimension>;

/** Mirror of the backend `MatchReportOut`. */
export interface MatchReport {
  id: number;
  job_id: number;
  resume_id: number;
  score: number;
  verdict: string;
  dimensions: Record<string, unknown>;
  matched_skills: string[];
  missing_skills: string[];
  reasons: string[];
  gaps: string[];
  engine: string;
  model: string | null;
  created_at: string;
  updated_at: string;
}

/** Paginated `GET /api/matches` response. */
export interface MatchPage {
  items: MatchReport[];
  total: number;
  limit: number;
  offset: number;
}

/** `POST /api/match/batch` result. */
export interface BatchMatchResult {
  matched: number;
  skipped: number;
  report_ids: number[];
}

/** Body for a single-job match; every field is optional. */
export interface MatchRequest {
  resume_id?: number;
  use_llm?: boolean;
}

/** Optional job-pool filters for a filter-driven batch match. */
export interface BatchFilters {
  site?: string;
  title?: string;
  company?: string;
  location?: string;
}

/** Body for batch matching: either explicit `job_ids` or `filters`. */
export interface BatchMatchRequest {
  resume_id?: number;
  job_ids?: number[];
  filters?: BatchFilters;
  use_llm?: boolean;
  limit?: number;
}

/** Query filters for listing reports. */
export interface MatchListFilters {
  min_score?: number;
  verdict?: string;
  job_id?: number;
  limit?: number;
  offset?: number;
}

/** `POST /api/jobs/{jobId}/match` — score one job, upsert its report. */
export async function matchJob(
  jobId: number,
  payload: MatchRequest = {},
): Promise<MatchReport> {
  const { data } = await api.post<MatchReport>(`/jobs/${jobId}/match`, payload);
  return data;
}

/** `POST /api/match/batch` — score a bounded set of jobs. */
export async function batchMatch(
  payload: BatchMatchRequest = {},
): Promise<BatchMatchResult> {
  const { data } = await api.post<BatchMatchResult>("/match/batch", payload);
  return data;
}

/** `GET /api/matches` — the caller's reports, score desc then id. */
export async function listMatches(
  filters: MatchListFilters = {},
): Promise<MatchPage> {
  const params: Record<string, string | number> = {};
  if (filters.min_score != null) params.min_score = filters.min_score;
  if (filters.verdict) params.verdict = filters.verdict;
  if (filters.job_id != null) params.job_id = filters.job_id;
  if (filters.limit != null) params.limit = filters.limit;
  if (filters.offset != null) params.offset = filters.offset;
  const { data } = await api.get<MatchPage>("/matches", { params });
  return data;
}

/** `GET /api/matches/{reportId}` — one owned report. */
export async function getMatch(reportId: number): Promise<MatchReport> {
  const { data } = await api.get<MatchReport>(`/matches/${reportId}`);
  return data;
}

/** `GET /api/jobs/{jobId}/match` — the latest report for a job (404 if none). */
export async function getJobMatch(jobId: number): Promise<MatchReport> {
  const { data } = await api.get<MatchReport>(`/jobs/${jobId}/match`);
  return data;
}

export default {
  matchJob,
  batchMatch,
  listMatches,
  getMatch,
  getJobMatch,
};
