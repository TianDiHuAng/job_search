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

/** Own-property check so ids like "constructor"/"toString" never resolve. */
function hasTemplate(id: string): boolean {
  return Object.prototype.hasOwnProperty.call(templates, id);
}

/**
 * Render a resume with the requested template. Unknown, missing or
 * prototype-inherited ids fall back to the ATS-safe single column so a stored
 * id can never blank the page.
 */
export function renderTemplate(
  id: string | null | undefined,
  data: ResumeData,
) {
  const key = typeof id === "string" && hasTemplate(id) ? id : DEFAULT_TEMPLATE_ID;
  const Template = templates[key];
  return <Template data={data} />;
}
