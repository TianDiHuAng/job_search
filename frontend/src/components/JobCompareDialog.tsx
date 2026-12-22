/**
 * Job comparison dialog: a modal that lays out 2–4 selected jobs side by side
 * and highlights the best value in the salary and match-score rows.
 *
 * Every value is rendered as a plain React text node (never raw HTML). The
 * dialog is a focus-trapped modal labelled by its heading; Escape, the close
 * button, or a backdrop press closes it, and focus is restored to the control
 * that opened it via `useFocusTrap`.
 */

import { Fragment, useEffect, useId, useRef, type ReactNode } from "react";

import { SUPPORTED_SITES, type Job } from "../api/crawler";
import type { MatchReport } from "../api/matching";
import Icon from "../ui/Icon";
import { useFocusTrap } from "../ui/useFocusTrap";

export interface JobCompareDialogProps {
  /** The 2–4 jobs to compare, in display order. */
  jobs: Job[];
  /** Latest match report per job id, or a resolver for the same. */
  reports:
    | Record<number, MatchReport | undefined>
    | ((jobId: number) => MatchReport | undefined);
  /** Request to close the dialog. */
  onClose: () => void;
}

/** Human label for a crawl-site id, falling back to the raw id as text. */
function siteLabel(site: string): string {
  return SUPPORTED_SITES.find((option) => option.id === site)?.label ?? site;
}

/**
 * Salary as display text: the crawled label when present, otherwise the numeric
 * range/endpoint with its unit, or an em dash when no salary signal exists.
 */
function salaryText(job: Job): string {
  if (job.salary_text && job.salary_text.trim()) return job.salary_text;
  const unit = job.salary_unit ?? "";
  if (job.salary_min != null && job.salary_max != null) {
    return `${job.salary_min}-${job.salary_max}${unit}`;
  }
  if (job.salary_max != null) return `${job.salary_max}${unit}`;
  if (job.salary_min != null) return `${job.salary_min}${unit}`;
  return "—";
}

/** Effective numeric salary used for the "best" comparison. */
function salaryRank(job: Job): number | null {
  return job.salary_max ?? job.salary_min ?? null;
}

/** The maximum non-null value, or null when every value is missing. */
function maxOrNull(values: (number | null)[]): number | null {
  return values.reduce<number | null>(
    (max, value) => (value != null && (max == null || value > max) ? value : max),
    null,
  );
}

/** Ids of the jobs whose rank equals the maximum (ties included). */
function bestIds(jobs: Job[], ranks: (number | null)[]): Set<number> {
  const max = maxOrNull(ranks);
  const result = new Set<number>();
  if (max == null) return result;
  jobs.forEach((job, index) => {
    if (ranks[index] === max) result.add(job.id);
  });
  return result;
}

export default function JobCompareDialog({
  jobs,
  reports,
  onClose,
}: JobCompareDialogProps) {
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

  const reportFor = (jobId: number): MatchReport | undefined =>
    typeof reports === "function" ? reports(jobId) : reports[jobId];

  const salaryRankings = jobs.map(salaryRank);
  const scoreRankings = jobs.map((job) => reportFor(job.id)?.score ?? null);
  const bestSalaryIds = bestIds(jobs, salaryRankings);
  const bestScoreIds = bestIds(jobs, scoreRankings);

  /** One grid value cell, success-tinted when it holds a best value. */
  function valueCell(
    rowKey: string,
    jobId: number,
    content: ReactNode,
    best: boolean,
  ) {
    return (
      <div
        key={`${rowKey}-${jobId}`}
        data-row={rowKey}
        data-best={best ? "true" : undefined}
        className={`min-w-0 rounded-lg px-2 py-1 text-sm ${
          best
            ? "bg-success/10 font-semibold text-success ring-1 ring-inset ring-success/30"
            : "text-fg"
        }`}
      >
        {content}
      </div>
    );
  }

  function skillsCell(job: Job) {
    const tags = job.tags ?? [];
    const content =
      tags.length > 0 ? (
        <ul className="flex flex-wrap gap-1.5">
          {tags.map((tag, index) => (
            <li key={`${job.id}-skill-${index}`} className="jp-chip">
              {tag}
            </li>
          ))}
        </ul>
      ) : (
        "—"
      );
    return valueCell("skills", job.id, content, false);
  }

  return (
    <div
      className="fixed inset-0 z-[75] flex items-center justify-center px-4 py-8"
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
        className="jp-card max-h-full w-full max-w-4xl overflow-hidden p-5 shadow-lift animate-rise"
      >
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <h2 id={titleId} className="font-display text-lg font-bold text-fg">
              岗位对比
            </h2>
            <p className="mt-1 text-sm text-muted">并排比较所选岗位的关键信息。</p>
          </div>
          <button
            type="button"
            aria-label="关闭对比"
            onClick={onClose}
            className="grid h-8 w-8 shrink-0 place-items-center rounded-lg text-muted transition hover:bg-fg/10 hover:text-fg"
          >
            <Icon name="close" size={16} />
          </button>
        </div>

        <div className="mt-4 max-h-[70vh] overflow-x-auto overflow-y-auto">
          <div
            className="grid gap-x-4 gap-y-2"
            style={{
              gridTemplateColumns: `minmax(80px, max-content) repeat(${jobs.length}, minmax(220px, 1fr))`,
            }}
          >
            <div aria-hidden />
            {jobs.map((job) => (
              <div
                key={job.id}
                className="min-w-0 border-b border-hairline pb-2"
              >
                <div className="flex items-start justify-between gap-2">
                  <h3 className="min-w-0 font-semibold text-fg">{job.title}</h3>
                  <span className="jp-chip shrink-0">{siteLabel(job.site)}</span>
                </div>
                <p className="mt-1 truncate text-xs text-muted">{job.company}</p>
              </div>
            ))}

            {[
              {
                key: "salary",
                label: "薪资",
                cell: (job: Job) =>
                  valueCell(
                    "salary",
                    job.id,
                    salaryText(job),
                    bestSalaryIds.has(job.id),
                  ),
              },
              {
                key: "city",
                label: "城市",
                cell: (job: Job) =>
                  valueCell("city", job.id, job.city?.trim() || "—", false),
              },
              {
                key: "experience",
                label: "经验",
                cell: (job: Job) =>
                  valueCell(
                    "experience",
                    job.id,
                    job.experience_text?.trim() || "—",
                    false,
                  ),
              },
              {
                key: "education",
                label: "学历",
                cell: (job: Job) =>
                  valueCell(
                    "education",
                    job.id,
                    job.degree_text?.trim() || "—",
                    false,
                  ),
              },
              {
                key: "match",
                label: "匹配度",
                cell: (job: Job) => {
                  const report = reportFor(job.id);
                  return valueCell(
                    "match",
                    job.id,
                    report ? String(report.score) : "—",
                    bestScoreIds.has(job.id),
                  );
                },
              },
              {
                key: "skills",
                label: "技能标签",
                cell: (job: Job) => skillsCell(job),
              },
            ].map((row) => (
              <Fragment key={row.key}>
                <div className="pt-1 text-[11px] font-semibold uppercase tracking-[.12em] text-muted">
                  {row.label}
                </div>
                {jobs.map((job) => row.cell(job))}
              </Fragment>
            ))}
          </div>
        </div>

        <p className="mt-4 text-xs text-muted">最多对比 4 个岗位</p>
      </div>
    </div>
  );
}
