import type { ResumeBasics, ResumeData } from "../types/resume";

/** One entry of a JSON Resume array section (work/education/...). */
export type Entry = Record<string, unknown>;

/** A CJK/emoji-safe font stack that also prints cleanly to PDF. */
export const FONT_STACK =
  "'Noto Sans SC', 'PingFang SC', 'Microsoft YaHei', system-ui, -apple-system, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif";

/**
 * Print styles shared by every template. Templates are pure components used by
 * both the editor preview and the standalone `/print/resume/:id` route, so the
 * print rules travel with the markup instead of relying on a page stylesheet.
 */
export const PRINT_CSS = `
@media print {
  @page { size: A4; margin: 12mm; }
  html, body { background: #ffffff !important; }
  .resume-doc {
    width: auto !important;
    min-height: 0 !important;
    margin: 0 !important;
    padding: 0 !important;
    box-shadow: none !important;
    border: 0 !important;
    -webkit-print-color-adjust: exact;
    print-color-adjust: exact;
  }
  .resume-doc .resume-section,
  .resume-doc .resume-entry {
    break-inside: avoid;
    page-break-inside: avoid;
  }
  .resume-doc a { color: inherit; text-decoration: none; }
}
`;

/** Read `data.basics` defensively (a raw document may omit or null it). */
export function basicsOf(data: ResumeData | null | undefined): Partial<ResumeBasics> {
  const value = data?.basics;
  return value !== null && typeof value === "object"
    ? (value as Partial<ResumeBasics>)
    : {};
}

/** Read a trimmed string field from an unknown value, tolerating numbers. */
export function readString(source: unknown, key: string): string {
  if (source === null || typeof source !== "object") {
    return "";
  }
  const raw = (source as Entry)[key];
  if (typeof raw === "string") {
    return raw.trim();
  }
  if (typeof raw === "number" && Number.isFinite(raw)) {
    return String(raw);
  }
  return "";
}

/** Read a JSON Resume string array (`highlights`, `keywords`), dropping blanks. */
export function readList(source: unknown, key: string): string[] {
  if (source === null || typeof source !== "object") {
    return [];
  }
  const raw = (source as Entry)[key];
  if (!Array.isArray(raw)) {
    return [];
  }
  return raw
    .filter((item): item is string => typeof item === "string")
    .map((item) => item.trim())
    .filter((item) => item.length > 0);
}

/** Read an array of object entries from an unknown section value. */
export function readEntries(source: unknown): Entry[] {
  if (!Array.isArray(source)) {
    return [];
  }
  return source.filter(
    (item): item is Entry => item !== null && typeof item === "object",
  );
}

/** Combine `startDate`/`endDate` into a single readable range. */
export function dateRange(start: string, end: string): string {
  if (start && end) {
    return `${start} — ${end}`;
  }
  return start || end;
}

/** Non-empty email/phone/location values in display order. */
export function contactParts(basics: Partial<ResumeBasics>): string[] {
  return [basics.email, basics.phone, basics.location]
    .map((value) => (typeof value === "string" ? value.trim() : ""))
    .filter((value) => value.length > 0);
}
