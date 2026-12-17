import type { FC } from "react";

import type { ResumeData } from "../types/resume";
import { ATSSingle } from "./ATSSingle";
import { ModernTwo } from "./ModernTwo";

/** A pure presentational template: it reads only `data` and never calls APIs. */
export type ResumeTemplate = FC<{ data: ResumeData }>;

/** Registry keyed by the `template_id` stored on a resume. */
export const templates: Record<string, ResumeTemplate> = {
  "ats-single": ATSSingle,
  "modern-two": ModernTwo,
};

export const DEFAULT_TEMPLATE_ID = "ats-single";

/**
 * Render a resume with the requested template. Unknown or missing ids fall back
 * to the ATS-safe single column so a stored id can never blank the page.
 */
export function renderTemplate(
  id: string | null | undefined,
  data: ResumeData,
) {
  const Template =
    (id && templates[id]) || templates[DEFAULT_TEMPLATE_ID];
  return <Template data={data} />;
}
