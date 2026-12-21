/**
 * Home-page workspace overview strip.
 *
 * A compact, at-a-glance dashboard for the resume library landing page: four
 * stat tiles (简历 / 岗位 / 匹配 / 投递) plus a single "建议下一步" callout that
 * points at the most useful next action.
 *
 * Counts are read from the existing paginated API clients and their response
 * `total` (the applications call uses `limit=100` so it can also count due
 * follow-ups). Every call degrades independently: a failure collapses that one
 * tile to "—" instead of erroring or blocking the rest of the page.
 */

import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { listApplications, type Application } from "../api/applications";
import { listJobs, listSiteSessions } from "../api/crawler";
import { listMatches } from "../api/matching";
import Icon, { type IconName } from "../ui/Icon";
import Skeleton from "../ui/Skeleton";

interface WorkspaceOverviewProps {
  /** Resume count owned by the parent list; `null` while unknown/loading. */
  resumeCount: number | null;
  /** Optional fast-path to create a resume when the user has none yet. */
  onCreateResume?: () => void;
}

interface OverviewCounts {
  jobs: number | null;
  matches: number | null;
  applications: number | null;
  hasReadySession: boolean | null;
}

const EMPTY_COUNTS: OverviewCounts = {
  jobs: null,
  matches: null,
  applications: null,
  hasReadySession: null,
};

/** Render a count, or an em dash while unknown/loading/failed. */
function displayCount(value: number | null): string {
  return value === null ? "—" : String(value);
}

/**
 * Count applications whose follow-up reminder is due today or earlier (local
 * time). Invalid/missing timestamps and failed fetches simply contribute zero.
 */
function countDueFollowUps(items: Application[]): number {
  const endOfToday = new Date();
  endOfToday.setHours(23, 59, 59, 999);
  const limit = endOfToday.getTime();
  return items.filter((item) => {
    if (!item.next_follow_up_at) return false;
    const when = new Date(item.next_follow_up_at).getTime();
    return !Number.isNaN(when) && when <= limit;
  }).length;
}

interface Tile {
  key: "resume" | "jobs" | "matches" | "applications";
  label: string;
  href: string;
  icon: IconName;
  value: number | null;
}

type StepKey =
  | "create-resume"
  | "login-site"
  | "crawl-jobs"
  | "batch-match"
  | "prepare-first"
  | "keep-going";

interface NextStep {
  key: StepKey;
  text: string;
  href: string;
  cta: string;
}

/**
 * First matching suggestion wins. Unknown (`null`) counts are skipped so a
 * failed fetch never fabricates guidance; `resumeCount === 0` is authoritative
 * because it comes from the already-loaded parent list.
 */
function suggestNextStep(
  resumeCount: number | null,
  counts: OverviewCounts,
): NextStep {
  if (resumeCount === 0) {
    return { key: "create-resume", text: "创建第一份简历", href: "/", cta: "创建简历" };
  }
  if (counts.hasReadySession === false) {
    return { key: "login-site", text: "登录站点并抓取岗位", href: "/jobs", cta: "去登录站点" };
  }
  if (counts.jobs === 0) {
    return { key: "crawl-jobs", text: "开始抓取岗位", href: "/jobs", cta: "去抓取岗位" };
  }
  if (counts.matches === 0) {
    return { key: "batch-match", text: "去岗位池批量匹配", href: "/jobs", cta: "去岗位池" };
  }
  if (counts.applications === 0) {
    return { key: "prepare-first", text: "准备投递第一份申请", href: "/jobs", cta: "去岗位池" };
  }
  return { key: "keep-going", text: "继续保持跟进", href: "/applications", cta: "查看投递看板" };
}

export default function WorkspaceOverview({
  resumeCount,
  onCreateResume,
}: WorkspaceOverviewProps) {
  const [counts, setCounts] = useState<OverviewCounts>(EMPTY_COUNTS);
  const [loading, setLoading] = useState(true);
  // Number of applications due for follow-up today or earlier; 0 hides the row.
  const [followUps, setFollowUps] = useState(0);

  useEffect(() => {
    let cancelled = false;
    Promise.all([
      listJobs({ limit: 1 })
        .then((page) => page.total)
        .catch(() => null),
      listMatches({ limit: 1 })
        .then((page) => page.total)
        .catch(() => null),
      listApplications({ limit: 100 })
        .then((page) => ({
          total: page.total,
          due: countDueFollowUps(page.items),
        }))
        .catch(() => null),
      listSiteSessions()
        .then((sessions) => sessions.some((session) => session.status === "ready"))
        .catch(() => null),
    ]).then(([jobs, matches, applicationsPage, hasReadySession]) => {
      if (cancelled) return;
      setCounts({
        jobs,
        matches,
        applications: applicationsPage?.total ?? null,
        hasReadySession,
      });
      setFollowUps(applicationsPage?.due ?? 0);
      setLoading(false);
    });
    return () => {
      cancelled = true;
    };
  }, []);

  if (loading) {
    return (
      <section aria-label="工作区概览" className="space-y-3">
        <div
          className="grid grid-cols-2 gap-3 sm:gap-4 lg:grid-cols-4"
          aria-busy="true"
          aria-label="工作区概览加载中"
        >
          {[0, 1, 2, 3].map((key) => (
            <Skeleton key={key} className="h-[5.25rem] w-full" />
          ))}
        </div>
        <Skeleton className="h-[5rem] w-full" />
      </section>
    );
  }

  const tiles: Tile[] = [
    { key: "resume", label: "简历", href: "/", icon: "resume", value: resumeCount },
    { key: "jobs", label: "岗位", href: "/jobs", icon: "jobs", value: counts.jobs },
    { key: "matches", label: "匹配", href: "/jobs", icon: "sparkles", value: counts.matches },
    {
      key: "applications",
      label: "投递",
      href: "/applications",
      icon: "send",
      value: counts.applications,
    },
  ];

  const step = suggestNextStep(resumeCount, counts);

  return (
    <section aria-label="工作区概览" className="space-y-3">
      <div className="grid grid-cols-2 gap-3 sm:gap-4 lg:grid-cols-4">
        {tiles.map((tile) => {
          const value = displayCount(tile.value);
          const valueLabel = tile.value === null ? "暂无数据" : String(tile.value);
          return (
            <Link
              key={tile.key}
              to={tile.href}
              data-testid={`stat-${tile.key}`}
              aria-label={`${tile.label}：${valueLabel}`}
              className="jp-card jp-card-hover group flex flex-col gap-3 p-4 transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/40 sm:p-5"
            >
              <span className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wide text-muted">
                <span
                  className="grid h-8 w-8 place-items-center rounded-lg"
                  style={{ background: "var(--chip-bg)", color: "rgb(var(--c-primary))" }}
                >
                  <Icon name={tile.icon} size={16} />
                </span>
                {tile.label}
              </span>
              <span
                data-testid={`stat-${tile.key}-value`}
                className="font-display text-2xl font-bold leading-none tracking-tight tabular-nums text-fg sm:text-3xl"
              >
                {value}
              </span>
            </Link>
          );
        })}
      </div>

      {followUps > 0 ? (
        <div
          data-testid="follow-up-reminder"
          className="jp-card flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:justify-between sm:p-5"
        >
          <p className="flex min-w-0 items-center gap-2 text-sm font-semibold text-fg">
            <span
              className="h-2 w-2 shrink-0 rounded-full"
              style={{ background: "rgb(var(--c-danger))" }}
              aria-hidden
            />
            <span data-testid="follow-up-reminder-text">
              有 {followUps} 个投递需要跟进
            </span>
          </p>
          <Link
            to="/applications"
            data-testid="follow-up-reminder-cta"
            className="jp-btn jp-btn-ghost jp-btn-sm shrink-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/40"
          >
            查看投递看板
            <Icon name="arrowRight" size={15} />
          </Link>
        </div>
      ) : null}

      <div className="jp-card flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:justify-between sm:p-5">
        <div className="min-w-0">
          <p className="jp-eyebrow">建议下一步</p>
          <p
            data-testid="next-step"
            className="mt-1.5 font-display text-base font-bold tracking-tight text-fg sm:text-lg"
          >
            {step.text}
          </p>
        </div>
        {step.key === "create-resume" && onCreateResume ? (
          <button
            type="button"
            onClick={onCreateResume}
            className="jp-btn jp-btn-primary jp-btn-sm shrink-0"
          >
            <Icon name="plus" size={15} />
            {step.cta}
          </button>
        ) : (
          <Link
            to={step.href}
            data-testid="next-step-cta"
            className="jp-btn jp-btn-primary jp-btn-sm shrink-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/40"
          >
            {step.cta}
            <Icon name="arrowRight" size={15} />
          </Link>
        )}
      </div>
    </section>
  );
}
