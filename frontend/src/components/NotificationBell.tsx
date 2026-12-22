/**
 * Notification center bell for the island header.
 *
 * Aggregates *actionable* signals from the existing read APIs — site sessions
 * that need (re)authentication, terminal crawl tasks, and due follow-up
 * reminders — into a small, self-contained dropdown. It owns no backend state:
 * every item is derived from `listSiteSessions` / `listCrawlTasks` /
 * `listApplications`, re-read on mount and every 60s.
 *
 * Read/unread is purely local: the keys the user has acknowledged are persisted
 * as a JSON array under `jobpilot.notifications.seen`, and anything absent from
 * that set counts as unread. Opening the panel marks nothing; only the footer
 * "全部标记为已读" action acknowledges the current keys. Each source fails
 * independently and silently — a broken endpoint simply contributes no items.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";

import { listApplications, type Application } from "../api/applications";
import {
  listCrawlTasks,
  listSiteSessions,
  SUPPORTED_SITES,
  type CrawlTask,
  type SessionStatus,
  type SiteSession,
} from "../api/crawler";
import Icon, { type IconName } from "../ui/Icon";
import {
  isQuietHours,
  isTypeEnabled,
  readNotificationPrefs,
  type NotificationPrefs,
  type NotificationType,
} from "../notifications/prefs";

/** localStorage key holding the JSON array of already-seen notification keys. */
export const SEEN_STORAGE_KEY = "jobpilot.notifications.seen";

/** How often the bell re-aggregates actionable notifications. */
const REFRESH_INTERVAL_MS = 60_000;

/** Site statuses that require the user to (re)authenticate. */
const ACTIONABLE_SESSION_STATUSES: ReadonlySet<SessionStatus> =
  new Set<SessionStatus>(["needs_login", "expired", "error"]);

/** One actionable notification row rendered in the dropdown. */
interface NotificationItem {
  /** Stable identity used for read/unread persistence. */
  key: string;
  /** Category used to honour the user's per-type preferences. */
  type: NotificationType;
  title: string;
  hint: string;
  /** In-app destination opened when the row is activated. */
  link: string;
  icon: IconName;
}

/** Read the persisted seen-key set, tolerating missing/corrupt storage. */
function readSeenKeys(): Set<string> {
  try {
    if (typeof localStorage === "undefined") return new Set();
    const raw = localStorage.getItem(SEEN_STORAGE_KEY);
    if (!raw) return new Set();
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return new Set();
    return new Set(parsed.filter((value): value is string => typeof value === "string"));
  } catch {
    return new Set();
  }
}

/** Persist the seen-key set as a JSON array; never throws. */
function persistSeenKeys(seen: Set<string>): void {
  try {
    if (typeof localStorage === "undefined") return;
    localStorage.setItem(SEEN_STORAGE_KEY, JSON.stringify([...seen]));
  } catch {
    // Storage may be unavailable (private mode, quota); ignore.
  }
}

/** Human label for a crawl-site id, falling back to the raw id. */
function siteLabel(site: string): string {
  return SUPPORTED_SITES.find((option) => option.id === site)?.label ?? site;
}

/**
 * Resolve one source to a value, swallowing both async rejections and
 * synchronous errors (e.g. a source that throws before returning a promise).
 * A broken endpoint therefore contributes nothing instead of crashing.
 */
async function safeLoad<T>(loader: () => Promise<T>, fallback: T): Promise<T> {
  try {
    return await loader();
  } catch {
    return fallback;
  }
}

/** Coerce an untrusted numeric field (e.g. `stats.jobs_saved`) to a number. */
function toNumber(value: unknown): number {
  if (typeof value === "number" && Number.isFinite(value)) return value;
  if (typeof value === "string") {
    const parsed = Number(value);
    if (Number.isFinite(parsed)) return parsed;
  }
  return 0;
}

/** Short status hint for a session that needs attention. */
function sessionHint(status: SessionStatus): string {
  if (status === "expired") return "登录已过期，请重新登录";
  if (status === "error") return "会话异常，请重新登录";
  return "前往岗位池登录站点";
}

/**
 * Build the ordered notification list from the three already-fetched sources.
 * Items that are not actionable are dropped entirely.
 */
function buildNotifications(
  sessions: SiteSession[],
  tasks: CrawlTask[],
  applications: Application[],
  now: number,
): NotificationItem[] {
  const items: NotificationItem[] = [];

  for (const session of sessions) {
    if (!ACTIONABLE_SESSION_STATUSES.has(session.status)) continue;
    items.push({
      key: `session:${session.site}`,
      type: "session",
      title: `${siteLabel(session.site)}需要登录`,
      hint: sessionHint(session.status),
      link: "/jobs",
      icon: "alert",
    });
  }

  for (const task of tasks) {
    if (task.status === "failed") {
      const detail =
        typeof task.error_message === "string" && task.error_message.trim()
          ? task.error_message.trim()
          : `${siteLabel(task.site)} · 任务 #${task.id}`;
      items.push({
        key: `task:${task.id}:failed`,
        type: "task",
        title: "爬取任务失败",
        hint: detail,
        link: "/jobs",
        icon: "alert",
      });
    } else if (task.status === "completed") {
      const saved = toNumber(task.stats?.jobs_saved);
      items.push({
        key: `task:${task.id}:completed`,
        type: "task",
        title: `爬取任务已完成（保存 ${saved} 个岗位）`,
        hint: `${siteLabel(task.site)} · 任务 #${task.id}`,
        link: "/jobs",
        icon: "check",
      });
    }
  }

  for (const application of applications) {
    if (!application.next_follow_up_at) continue;
    const when = new Date(application.next_follow_up_at).getTime();
    if (Number.isNaN(when) || when > now) continue;
    const title = application.job?.title ?? "投递";
    const company = application.job?.company;
    items.push({
      key: `followup:${application.id}`,
      type: "followup",
      title: `${title}需要跟进`,
      hint: company ? `${company} · 跟进时间已到` : "跟进时间已到",
      link: "/applications",
      icon: "clipboard",
    });
  }

  return items;
}

export default function NotificationBell() {
  const [items, setItems] = useState<NotificationItem[]>([]);
  const [seen, setSeen] = useState<Set<string>>(() => readSeenKeys());
  const [prefs, setPrefs] = useState<NotificationPrefs>(() => readNotificationPrefs());
  const [open, setOpen] = useState(false);

  const wrapperRef = useRef<HTMLDivElement | null>(null);
  const buttonRef = useRef<HTMLButtonElement | null>(null);
  const mountedRef = useRef(true);

  const refresh = useCallback(async () => {
    // Re-read each poll so changes made on the Settings page (or another tab)
    // take effect without a reload.
    const currentPrefs = readNotificationPrefs();
    if (mountedRef.current) setPrefs(currentPrefs);
    const [sessions, tasks, applications] = await Promise.all([
      safeLoad<SiteSession[]>(() => listSiteSessions(), []),
      safeLoad<CrawlTask[]>(() => listCrawlTasks(), []),
      safeLoad<Application[]>(
        async () => (await listApplications({ limit: 100 })).items,
        [],
      ),
    ]);
    if (!mountedRef.current) return;
    setItems(
      buildNotifications(
        Array.isArray(sessions) ? sessions : [],
        Array.isArray(tasks) ? tasks : [],
        Array.isArray(applications) ? applications : [],
        Date.now(),
      ),
    );
  }, []);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  useEffect(() => {
    void refresh();
    const timer = setInterval(() => void refresh(), REFRESH_INTERVAL_MS);
    return () => clearInterval(timer);
  }, [refresh]);

  // Close on outside click / Escape while the panel is open.
  useEffect(() => {
    if (!open) return;
    function handlePointer(event: MouseEvent) {
      if (wrapperRef.current && !wrapperRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    }
    function handleKey(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setOpen(false);
        buttonRef.current?.focus();
      }
    }
    document.addEventListener("mousedown", handlePointer);
    document.addEventListener("keydown", handleKey);
    return () => {
      document.removeEventListener("mousedown", handlePointer);
      document.removeEventListener("keydown", handleKey);
    };
  }, [open]);

  // Honour per-type preferences: disabled categories never count or list.
  const visibleItems = items.filter((item) => isTypeEnabled(prefs, item.type));
  // Quiet hours silence the badge but keep the list available when opened.
  const quiet = isQuietHours(prefs);
  const unreadCount = visibleItems.reduce(
    (count, item) => (seen.has(item.key) ? count : count + 1),
    0,
  );
  const badgeText = unreadCount > 99 ? "99+" : String(unreadCount);
  const showBadge = unreadCount > 0 && !quiet;

  /** Acknowledge every currently-known key, which clears the badge. */
  function markAllRead() {
    setSeen((previous) => {
      const next = new Set(previous);
      for (const item of visibleItems) next.add(item.key);
      persistSeenKeys(next);
      return next;
    });
  }

  return (
    <div ref={wrapperRef} className="relative">
      <button
        ref={buttonRef}
        type="button"
        data-testid="notification-bell"
        aria-label={quiet ? "通知" : `通知（${unreadCount}）`}
        aria-expanded={open}
        aria-haspopup="menu"
        onClick={() => setOpen((value) => !value)}
        className="jp-btn jp-btn-ghost jp-btn-sm relative"
      >
        <Icon name="bell" size={16} />
        {showBadge ? (
          <span
            data-testid="notification-badge"
            className="absolute -right-1 -top-1 grid h-4 min-w-[1rem] place-items-center rounded-full px-1 text-[10px] font-bold leading-none"
            style={{ background: "rgb(var(--c-danger))", color: "#fff" }}
          >
            {badgeText}
          </span>
        ) : null}
      </button>

      {open ? (
        <div
          role="menu"
          aria-label="通知"
          className="jp-card absolute right-0 z-50 mt-2 w-[320px] max-w-[92vw] overflow-hidden p-2"
        >
          <div className="flex items-center justify-between px-2 py-1.5">
            <span className="flex items-center gap-2">
              <span className="font-display text-sm font-bold tracking-tight text-fg">通知</span>
              {quiet ? (
                <span
                  data-testid="quiet-hours-hint"
                  className="rounded-full px-1.5 py-0.5 text-[10px] font-semibold"
                  style={{ background: "var(--chip-bg)", color: "rgb(var(--c-muted))" }}
                >
                  免打扰中
                </span>
              ) : null}
            </span>
            <span className="text-xs text-muted">{visibleItems.length} 条</span>
          </div>

          {visibleItems.length === 0 ? (
            <p className="px-2 py-6 text-center text-sm text-muted">暂无通知</p>
          ) : (
            <ul role="none" className="max-h-80 space-y-1 overflow-y-auto">
              {visibleItems.map((item) => (
                <li key={item.key} role="none">
                  <Link
                    to={item.link}
                    role="menuitem"
                    onClick={() => setOpen(false)}
                    className="flex items-start gap-2.5 rounded-lg px-2 py-2 text-left transition hover:bg-[var(--chip-bg)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/40"
                  >
                    <span className="mt-0.5 shrink-0 text-muted">
                      <Icon name={item.icon} size={16} />
                    </span>
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-sm font-semibold text-fg">
                        {item.title}
                      </span>
                      {item.hint ? (
                        <span className="mt-0.5 block truncate text-xs text-muted">
                          {item.hint}
                        </span>
                      ) : null}
                    </span>
                    {seen.has(item.key) ? null : (
                      <span
                        className="mt-1 h-1.5 w-1.5 shrink-0 rounded-full"
                        style={{ background: "rgb(var(--c-primary))" }}
                        aria-hidden
                      />
                    )}
                  </Link>
                </li>
              ))}
            </ul>
          )}

          <div className="mt-1 border-t border-hairline pt-1">
            <button
              type="button"
              onClick={markAllRead}
              disabled={visibleItems.length === 0 || unreadCount === 0}
              className="jp-btn jp-btn-ghost jp-btn-sm w-full"
            >
              全部标记为已读
            </button>
          </div>
        </div>
      ) : null}
    </div>
  );
}
