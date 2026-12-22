/**
 * Job detail drawer: a modal that surfaces a single job's full JD, company
 * introduction and the enriched `detail` block (contact, address, benefits and
 * company meta) returned by the backend.
 *
 * Every value is rendered as a plain React text node (never raw HTML). The
 * dialog is a focus-trapped modal labelled by its heading; Escape, the close
 * button, or a backdrop press closes it, and focus is restored to the control
 * that opened it via `useFocusTrap`. The body scrolls inside a ~70vh cap and the
 * layout stays full-width friendly on small screens.
 */

import { useEffect, useId, useRef } from "react";

import type { Job } from "../api/crawler";
import Icon from "../ui/Icon";
import { useFocusTrap } from "../ui/useFocusTrap";

export interface JobDetailDialogProps {
  /** The job whose detail is shown. */
  job: Job;
  /** Request to close the dialog. */
  onClose: () => void;
}

/**
 * Only allow absolute http(s) job URLs in the "打开原岗位" anchor, so a hostile
 * `javascript:`/`data:` URL from untrusted job data can never be navigated to.
 * Returns `null` for anything unparseable or of another scheme. Mirrors the
 * guard used on the applications board.
 */
function safeJobUrl(raw: string | null | undefined): string | null {
  if (!raw) return null;
  try {
    const parsed = new URL(raw);
    if (parsed.protocol === "http:" || parsed.protocol === "https:") {
      return raw;
    }
  } catch {
    // Not an absolute URL.
  }
  return null;
}

/** Salary as display text: the crawled label, numeric range, or 面议. */
function salaryText(job: Job): string {
  if (job.salary_text && job.salary_text.trim()) return job.salary_text;
  if (job.salary_min != null || job.salary_max != null) {
    const min = job.salary_min ?? "?";
    const max = job.salary_max ?? "?";
    const unit = job.salary_unit ?? "";
    return `${min}-${max}${unit}`;
  }
  return "面议";
}

/**
 * Coerce one untrusted `detail` value into display text: strings/numbers as-is,
 * arrays joined with a separator, and anything else omitted. Never throws.
 */
function detailText(value: unknown): string {
  if (typeof value === "string") return value.trim();
  if (typeof value === "number" && Number.isFinite(value)) return String(value);
  if (Array.isArray(value)) {
    return value
      .map((entry) => (typeof entry === "string" ? entry.trim() : ""))
      .filter(Boolean)
      .join("、");
  }
  return "";
}

/** Join the contact name and title, omitting whichever is missing. */
function contactText(detail: Record<string, unknown>): string {
  const name = detailText(detail.contact_name);
  const title = detailText(detail.contact_title);
  if (name && title) return `${name} · ${title}`;
  return name || title;
}

interface DetailRow {
  label: string;
  value: string;
}

/** Ordered detail rows, omitting any key with no usable text value. */
function detailRows(detail: Record<string, unknown> | null | undefined): DetailRow[] {
  if (!detail) return [];
  const rows: DetailRow[] = [
    { label: "招聘者", value: contactText(detail) },
    { label: "地址", value: detailText(detail.address) },
    { label: "福利", value: detailText(detail.benefits) },
    { label: "行业", value: detailText(detail.company_industry) },
    { label: "规模", value: detailText(detail.company_scale) },
    { label: "融资", value: detailText(detail.company_stage) },
  ];
  return rows.filter((row) => row.value.length > 0);
}

/** One labelled section with pre-wrapped multi-line text. */
function TextSection({ title, body }: { title: string; body: string }) {
  return (
    <section>
      <h3 className="jp-section-title text-base">{title}</h3>
      <p className="mt-2 whitespace-pre-wrap break-words text-sm text-fg">{body}</p>
    </section>
  );
}

export default function JobDetailDialog({ job, onClose }: JobDetailDialogProps) {
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const titleId = useId();

  useFocusTrap(dialogRef, true);

  // Escape closes the dialog (document-level so it works regardless of focus).
  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.stopPropagation();
        onClose();
      }
    }
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [onClose]);

  const jd = job.jd?.trim() ?? "";
  const companyInfo = job.company_info?.trim() ?? "";
  const rows = detailRows(job.detail);
  const hasExtra = jd.length > 0 || companyInfo.length > 0 || rows.length > 0;
  const url = safeJobUrl(job.url);

  const subtitle = [job.city, salaryText(job), job.experience_text, job.degree_text]
    .filter((part): part is string => Boolean(part && part.trim()))
    .join(" · ");

  return (
    <div
      className="fixed inset-0 z-[75] flex items-center justify-center px-2 py-6 sm:px-4 sm:py-8"
      style={{ background: "rgba(3,6,12,.55)", backdropFilter: "blur(6px)" }}
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        className="jp-card flex max-h-[calc(100vh-3rem)] w-full max-w-2xl flex-col overflow-hidden p-5 shadow-lift animate-rise sm:p-6"
      >
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <h2
              id={titleId}
              className="font-display text-lg font-bold tracking-tight text-fg"
            >
              {job.title}
            </h2>
            <p className="mt-1 text-sm text-muted">
              {job.company}
              {job.city ? ` · ${job.city}` : ""}
            </p>
            {subtitle ? (
              <p className="mt-1 text-sm text-muted">{subtitle}</p>
            ) : null}
          </div>
          <button
            type="button"
            aria-label="关闭岗位详情"
            onClick={onClose}
            className="grid h-8 w-8 shrink-0 place-items-center rounded-lg text-muted transition hover:bg-fg/10 hover:text-fg"
          >
            <Icon name="close" size={16} />
          </button>
        </div>

        {job.tags.length > 0 ? (
          <ul className="mt-3 flex flex-wrap gap-1.5">
            {job.tags.map((tag, index) => (
              <li key={`${job.id}-detail-tag-${index}`} className="jp-chip">
                {tag}
              </li>
            ))}
          </ul>
        ) : null}

        <div className="mt-4 min-h-0 flex-1 space-y-5 overflow-y-auto pr-1">
          {!hasExtra ? (
            <p data-testid="job-detail-empty" className="text-sm text-muted">
              暂无更多详情
            </p>
          ) : (
            <>
              {jd ? <TextSection title="岗位描述" body={jd} /> : null}
              {companyInfo ? <TextSection title="公司介绍" body={companyInfo} /> : null}
              {rows.length > 0 ? (
                <section>
                  <h3 className="jp-section-title text-base">补充信息</h3>
                  <dl className="mt-2 space-y-1.5 text-sm">
                    {rows.map((row) => (
                      <div key={row.label} className="flex gap-3">
                        <dt className="w-14 shrink-0 text-muted">{row.label}</dt>
                        <dd className="min-w-0 whitespace-pre-wrap break-words text-fg">
                          {row.value}
                        </dd>
                      </div>
                    ))}
                  </dl>
                </section>
              ) : null}
            </>
          )}
        </div>

        <div className="mt-4 flex items-center justify-end border-t border-hairline pt-3">
          {url ? (
            <a
              data-testid="job-detail-open"
              href={url}
              target="_blank"
              rel="noopener noreferrer"
              className="jp-btn jp-btn-ghost jp-btn-sm"
            >
              <Icon name="external" size={14} />
              打开原岗位
            </a>
          ) : (
            <span
              data-testid="job-detail-open"
              aria-disabled="true"
              className="jp-btn jp-btn-ghost jp-btn-sm cursor-not-allowed opacity-50"
            >
              <Icon name="external" size={14} />
              打开原岗位
            </span>
          )}
        </div>
      </div>
    </div>
  );
}
