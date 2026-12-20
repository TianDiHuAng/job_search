/** TypeScript mirror of the backend JSON Resume baseline (P1). */

export interface ResumeBasics {
  name: string;
  headline: string;
  email: string;
  phone: string;
  location: string;
}

export interface ResumeData {
  basics: ResumeBasics;
  summary: string;
  work: Record<string, unknown>[];
  education: Record<string, unknown>[];
  projects: Record<string, unknown>[];
  skills: Record<string, unknown>[];
  awards: Record<string, unknown>[];
  languages: Record<string, unknown>[];
  /** Extra JSON Resume sections are preserved by the backend. */
  [key: string]: unknown;
}

export interface Resume {
  id: number;
  name: string;
  template_id: string;
  theme: any;
  is_default: boolean;
  data: ResumeData;
  created_at: string;
  updated_at: string;
}

/** Shape returned by `GET /api/resumes` (list view, no document body). */
export interface ResumeListItem {
  id: number;
  name: string;
  template_id: string;
  is_default: boolean;
  updated_at: string;
}

/** Validated preview returned by `POST /api/resume-parser/parse`. */
export interface ResumeParseResult {
  name: string;
  data: ResumeData;
  warnings: string[];
}
