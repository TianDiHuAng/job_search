import type { CSSProperties, ReactNode } from "react";

import type { ResumeBasics, ResumeData } from "../types/resume";

/** One entry of a JSON Resume array section (work/education/...). */
export type Entry = Record<string, unknown>;

/** A CJK/emoji-safe font stack that also prints cleanly to PDF. */
export const FONT_STACK =
  "'Noto Sans SC', 'PingFang SC', 'Microsoft YaHei', system-ui, -apple-system, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif";

/** Shared palette so both templates stay visually consistent. */
export const COLOR = {
  base: "#1f2937",
  ink: "#111827",
  body: "#374151",
  muted: "#4b5563",
  subtle: "#6b7280",
  rule: "#d1d5db",
  accent: "#0f766e",
} as const;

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

// ---------------------------------------------------------------------------
// Shared style tokens
// ---------------------------------------------------------------------------

/** Margin under a section heading; identical across both templates. */
export const sectionBodyStyle: CSSProperties = { marginTop: "8px" };
/** Entry heading typography; identical across both templates. */
export const entryTitleStyle: CSSProperties = {
  fontSize: "12.5px",
  fontWeight: 600,
  color: COLOR.ink,
};
/** Entry body paragraph; identical across both templates. */
export const paragraphStyle: CSSProperties = {
  margin: "3px 0 0",
  color: COLOR.body,
};
/** Entry heading layout before the template adds its own column gap. */
export const entryHeaderBase: CSSProperties = {
  display: "flex",
  justifyContent: "space-between",
  alignItems: "baseline",
};
/** Secondary text next to an entry title (company / major). */
export const entrySubtitleBase: CSSProperties = {
  marginLeft: "6px",
  color: COLOR.muted,
};
/** Date range on the right of an entry heading. */
export const periodBase: CSSProperties = {
  color: COLOR.subtle,
  whiteSpace: "nowrap",
};
/** Highlight list before the template sets its indent. */
export const bulletListBase: CSSProperties = {
  margin: "4px 0 0",
  color: COLOR.body,
};
/** Single-line skills/languages line. */
export const inlineLineBase: CSSProperties = {
  margin: "0 0 4px",
  color: COLOR.body,
};

/** The per-template entry styles consumed by `EntryList`. */
export interface EntryStyles {
  entry: CSSProperties;
  header: CSSProperties;
  title: CSSProperties;
  subtitle: CSSProperties;
  period: CSSProperties;
  paragraph: CSSProperties;
  bullets: CSSProperties;
}

export type EntryKind = "work" | "education" | "projects";

// ---------------------------------------------------------------------------
// Shared presentational primitives
// ---------------------------------------------------------------------------

export interface SectionProps {
  title: string;
  /** Heading style differs per template (colour/size). */
  titleStyle: CSSProperties;
  /** Section spacing differs between sidebar and main columns. */
  style?: CSSProperties;
  children: ReactNode;
}

/** A titled resume section; markup is shared so both layouts stay in sync. */
export function Section({ title, titleStyle, style, children }: SectionProps) {
  return (
    <section className="resume-section" style={style}>
      <h2 style={titleStyle}>{title}</h2>
      <div style={sectionBodyStyle}>{children}</div>
    </section>
  );
}

/** Bulleted list of highlights/keywords. */
export function Bullets({
  items,
  style = bulletListBase,
}: {
  items: string[];
  style?: CSSProperties;
}) {
  if (items.length === 0) {
    return null;
  }
  return (
    <ul style={style}>
      {items.map((item, index) => (
        <li key={index} style={{ margin: "1px 0" }}>
          {item}
        </li>
      ))}
    </ul>
  );
}

function workBody(item: Entry, styles: EntryStyles): ReactNode {
  const company = readString(item, "name");
  const position = readString(item, "position");
  const period = dateRange(
    readString(item, "startDate"),
    readString(item, "endDate"),
  );
  const detail = readString(item, "summary");
  return (
    <>
      <div style={styles.header}>
        <div>
          <span style={styles.title}>
            {position || company || "工作经历"}
          </span>
          {position && company ? (
            <span style={styles.subtitle}>{company}</span>
          ) : null}
        </div>
        {period ? <span style={styles.period}>{period}</span> : null}
      </div>
      {detail ? <p style={styles.paragraph}>{detail}</p> : null}
      <Bullets items={readList(item, "highlights")} style={styles.bullets} />
    </>
  );
}

function educationBody(item: Entry, styles: EntryStyles): ReactNode {
  const institution = readString(item, "institution");
  const area = readString(item, "area");
  const studyType = readString(item, "studyType");
  const period = dateRange(
    readString(item, "startDate"),
    readString(item, "endDate"),
  );
  const subtitle = [studyType, area].filter(Boolean).join(" · ");
  return (
    <div style={styles.header}>
      <div>
        <span style={styles.title}>
          {institution || studyType || "教育经历"}
        </span>
        {institution && subtitle ? (
          <span style={styles.subtitle}>{subtitle}</span>
        ) : null}
      </div>
      {period ? <span style={styles.period}>{period}</span> : null}
    </div>
  );
}

function projectBody(item: Entry, styles: EntryStyles): ReactNode {
  const projectName = readString(item, "name");
  const description = readString(item, "description");
  return (
    <>
      <span style={styles.title}>{projectName || "项目经历"}</span>
      {description ? <p style={styles.paragraph}>{description}</p> : null}
      <Bullets items={readList(item, "highlights")} style={styles.bullets} />
    </>
  );
}

/**
 * Render the work / education / projects entry list. The structural markup is
 * shared; each template supplies its own spacing/typography via `styles` so the
 * single- and two-column layouts stay visually distinct.
 */
export function EntryList({
  kind,
  items,
  styles,
}: {
  kind: EntryKind;
  items: Entry[];
  styles: EntryStyles;
}) {
  return (
    <>
      {items.map((item, index) => (
        <div className="resume-entry" key={index} style={styles.entry}>
          {kind === "work"
            ? workBody(item, styles)
            : kind === "education"
              ? educationBody(item, styles)
              : projectBody(item, styles)}
        </div>
      ))}
    </>
  );
}
