/**
 * Applications kanban board (M6).
 *
 * Groups the caller's tracked applications into one column per workflow status
 * (`saved → preparing → applied → interviewing → offer`, with `rejected` and
 * `archived` as terminal-ish branches). Each card shows the compact job summary
 * and optional match score, lets the user move the status (PATCH), edit notes
 * (PATCH), "准备投递" (POST prepare → shows the returned materials), and open the
 * job page in a new tab. Nothing here submits a form or navigates to a site on
 * its own: the only navigation is the explicit, user-clicked "打开岗位" link.
 *
 * Every value from the backend is rendered as a React text node — never
 * `dangerouslySetInnerHTML` — and no token is ever placed in a URL.
 */

import { type DragEvent, useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";

import {
  listApplications,
  prepareApplication,
  updateApplication,
  type Application,
  type ApplicationPrepareResult,
} from "../api/applications";
import { Brand } from "../components/Brand";
import ExportControls from "../components/ExportControls";
import NotificationBell from "../components/NotificationBell";
import Reveal from "../fx/Reveal";
import TiltCard from "../fx/TiltCard";
import Icon from "../ui/Icon";
import Skeleton from "../ui/Skeleton";
import { useToast } from "../ui/Toast";

/** Board columns in workflow order, with their Chinese display labels. */
const STATUS_COLUMNS: { status: string; label: string }[] = [
  { status: "saved", label: "已收藏" },
  { status: "preparing", label: "准备中" },
  { status: "applied", label: "已投递" },
  { status: "interviewing", label: "面试中" },
  { status: "offer", label: "Offer" },
  { status: "rejected", label: "已拒绝" },
  { status: "archived", label: "已归档" },
];

const STATUS_LABELS: Record<string, string> = Object.fromEntries(
  STATUS_COLUMNS.map((column) => [column.status, column.label]),
);

// Fixed, safe messages: never echo raw error bodies or untrusted text.
const LOAD_ERROR = "投递看板加载失败，请刷新重试。";
const STATUS_ERROR = "状态更新失败，请稍后重试。";
const NOTES_ERROR = "备注保存失败，请稍后重试。";
const FOLLOW_UP_ERROR = "跟进日期保存失败，请稍后重试。";
const PREPARE_ERROR = "准备投递失败，请稍后重试。";

/** Read a material's greeting text: flattened `text`, else `content.text`. */
function greetingText(result: ApplicationPrepareResult): string {
  const greeting = result.materials?.greeting;
  if (!greeting) return "";
  if (typeof greeting.text === "string" && greeting.text.trim()) {
    return greeting.text;
  }
  const raw = greeting.content?.text;
  return typeof raw === "string" ? raw : "";
}

/** Read a tailored resume's summary from its JSON-Resume content. */
function tailoredSummary(result: ApplicationPrepareResult): string {
  const summary = result.materials?.tailored_resume?.content?.summary;
  return typeof summary === "string" ? summary : "";
}

function statusLabel(status: string): string {
  return STATUS_LABELS[status] ?? status;
}

/**
 * Only allow absolute http(s) job URLs in the "打开岗位" anchor, so a hostile
 * `javascript:`/`data:` URL from untrusted job data can never be navigated to.
 * Returns `null` for anything unparseable or of another scheme.
 */
function safeJobUrl(raw: string): string | null {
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

/** Local-timezone `YYYY-MM-DD` date part of an ISO datetime, or "" if unset. */
function followUpDatePart(iso: string | null | undefined): string {
  if (!iso) return "";
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return "";
  const year = parsed.getFullYear();
  const month = String(parsed.getMonth() + 1).padStart(2, "0");
  const day = String(parsed.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

/**
 * Turn a `YYYY-MM-DD` date-input value into an ISO datetime at 09:00 local time
 * for that day (empty -> `null`), so overdue comparisons stay stable.
 */
function followUpIso(datePart: string): string | null {
  if (!datePart) return null;
  const [year, month, day] = datePart.split("-").map(Number);
  if (!year || !month || !day) return null;
  const local = new Date(year, month - 1, day, 9, 0, 0, 0);
  if (Number.isNaN(local.getTime())) return null;
  return local.toISOString();
}

/** True when the reminder falls strictly before today's local date. */
function isFollowUpOverdue(iso: string | null | undefined): boolean {
  const datePart = followUpDatePart(iso);
  if (!datePart) return false;
  const now = new Date();
  const today = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(
    2,
    "0",
  )}-${String(now.getDate()).padStart(2, "0")}`;
  return datePart < today;
}

export default function Applications() {
  const [items, setItems] = useState<Application[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<number | null>(null);
  // The application currently being dragged (HTML5 DnD), and the column it is
  // hovering over so we can highlight it as a valid drop target.
  const [draggedId, setDraggedId] = useState<number | null>(null);
  const [dragOverStatus, setDragOverStatus] = useState<string | null>(null);
  const [notesDraft, setNotesDraft] = useState<Record<number, string>>({});
  const [followUpDraft, setFollowUpDraft] = useState<Record<number, string>>(
    {},
  );
  const [prepareResults, setPrepareResults] = useState<
    Record<number, ApplicationPrepareResult>
  >({});
  const { push } = useToast();

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const page = await listApplications({ limit: 100 });
      setItems(page.items);
      setLoadError(null);
    } catch {
      setLoadError(LOAD_ERROR);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function handleStatusChange(application: Application, next: string) {
    if (next === application.status) return;
    setBusyId(application.id);
    setActionError(null);
    try {
      await updateApplication(application.id, { status: next });
      push("状态已更新", "success");
      await load();
    } catch {
      setActionError(STATUS_ERROR);
      push(STATUS_ERROR, "error");
    } finally {
      setBusyId(null);
    }
  }

  function handleDragStart(
    application: Application,
    event: DragEvent<HTMLElement>,
  ) {
    setDraggedId(application.id);
    setDragOverStatus(null);
    const dt = event.dataTransfer;
    if (dt) {
      dt.setData("text/plain", String(application.id));
      dt.effectAllowed = "move";
    }
  }

  function handleDragEnd() {
    setDraggedId(null);
    setDragOverStatus(null);
  }

  function handleDragOver(status: string, event: DragEvent<HTMLElement>) {
    event.preventDefault();
    if (event.dataTransfer) event.dataTransfer.dropEffect = "move";
    setDragOverStatus(status);
  }

  function handleDragLeave(event: DragEvent<HTMLElement>) {
    // Ignore dragleave bubbling from child nodes so the highlight stays stable.
    const next = event.relatedTarget as Node | null;
    if (next && event.currentTarget.contains(next)) return;
    setDragOverStatus(null);
  }

  function handleDropOnColumn(status: string, event: DragEvent<HTMLElement>) {
    event.preventDefault();
    // Prefer the id tracked in state; fall back to the transfer payload (which
    // also covers synthetic drops that don't go through dragStart state).
    const rawId = event.dataTransfer?.getData("text/plain") ?? "";
    const fallbackId = rawId ? Number(rawId) : NaN;
    const id = draggedId ?? (Number.isNaN(fallbackId) ? null : fallbackId);
    setDraggedId(null);
    setDragOverStatus(null);
    if (id == null) return;
    const application = board.find((item) => item.id === id);
    if (!application) return;
    void handleDrop(application, status);
  }

  /**
   * Drop handler for a card onto a column. Optimistically moves the card so the
   * board reacts immediately (no refetch/flash), then PATCHes the status. On
   * failure it reverts the optimistic move and surfaces the existing
   * `STATUS_ERROR`; the select-based `handleStatusChange` remains the
   * accessible/touch fallback and still refreshes via `load`.
   */
  async function handleDrop(application: Application, nextStatus: string) {
    if (nextStatus === application.status) return;
    const previousStatus = application.status;
    setBusyId(application.id);
    setActionError(null);
    setItems((prev) =>
      prev
        ? prev.map((item) =>
            item.id === application.id
              ? { ...item, status: nextStatus }
              : item,
          )
        : prev,
    );
    try {
      await updateApplication(application.id, { status: nextStatus });
      push("状态已更新", "success");
    } catch {
      setItems((prev) =>
        prev
          ? prev.map((item) =>
              item.id === application.id
                ? { ...item, status: previousStatus }
                : item,
            )
          : prev,
      );
      setActionError(STATUS_ERROR);
      push(STATUS_ERROR, "error");
    } finally {
      setBusyId(null);
    }
  }

  async function handleSaveNotes(application: Application) {
    const notes = notesDraft[application.id] ?? application.notes;
    setBusyId(application.id);
    setActionError(null);
    try {
      await updateApplication(application.id, { notes });
      push("备注已保存", "success");
      setNotesDraft((prev) => {
        const next = { ...prev };
        delete next[application.id];
        return next;
      });
      await load();
    } catch {
      setActionError(NOTES_ERROR);
      push(NOTES_ERROR, "error");
    } finally {
      setBusyId(null);
    }
  }

  async function handlePrepare(application: Application) {
    setBusyId(application.id);
    setActionError(null);
    try {
      const payload: { job_id: number; resume_id?: number } = {
        job_id: application.job_id,
      };
      if (application.resume_id != null) {
        payload.resume_id = application.resume_id;
      }
      const result = await prepareApplication(payload);
      setPrepareResults((prev) => ({ ...prev, [application.id]: result }));
      push("投递材料已准备", "success");
      await load();
    } catch {
      setActionError(PREPARE_ERROR);
      push(PREPARE_ERROR, "error");
    } finally {
      setBusyId(null);
    }
  }

  /**
   * Persist the follow-up reminder for one card. An empty date clears the
   * reminder (explicit `null`); otherwise the date becomes an ISO datetime at
   * 09:00 local time. The board is updated in place so the card does not flash.
   */
  async function handleSaveFollowUp(application: Application) {
    const raw =
      followUpDraft[application.id] ??
      followUpDatePart(application.next_follow_up_at);
    const nextValue = followUpIso(raw);
    setBusyId(application.id);
    setActionError(null);
    try {
      await updateApplication(application.id, {
        next_follow_up_at: nextValue,
      });
      push("跟进日期已保存", "success");
      setItems((prev) =>
        prev
          ? prev.map((item) =>
              item.id === application.id
                ? { ...item, next_follow_up_at: nextValue }
                : item,
            )
          : prev,
      );
      setFollowUpDraft((prev) => {
        const next = { ...prev };
        delete next[application.id];
        return next;
      });
    } catch {
      setActionError(FOLLOW_UP_ERROR);
      push(FOLLOW_UP_ERROR, "error");
    } finally {
      setBusyId(null);
    }
  }

  const board = items ?? [];
  const total = board.length;
  const isEmpty = !loading && items !== null && total === 0;

  return (
    <div className="jp-page">
      <header className="sticky top-3 z-40 mx-auto w-full max-w-7xl px-4 sm:px-6 lg:px-8">
        <div className="jp-card jp-island flex flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-5">
          <div className="flex min-w-0 items-center gap-3">
            <Link to="/" className="shrink-0">
              <Brand />
            </Link>
            <span className="hidden text-muted sm:inline">|</span>
            <span className="hidden truncate font-display text-lg font-bold tracking-tight text-fg sm:inline">
              投递看板
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <ExportControls kind="applications" label="导出投递" />
            <NotificationBell />
            <Link to="/jobs" className="jp-navlink">
              <Icon name="jobs" size={15} className="mr-1.5" />
              岗位池
            </Link>
          </div>
        </div>
      </header>

      <main id="main-content" tabIndex={-1} className="jp-shell max-w-7xl space-y-6 py-10 sm:space-y-8 sm:py-14">
        <section className="relative overflow-hidden">
          <span className="jp-bg-word" aria-hidden>
            BOARD
          </span>
          <Reveal>
            <div className="relative z-10">
              <p className="jp-eyebrow">APPLICATION BOARD</p>
              <h1 className="mt-3 font-display text-3xl font-bold tracking-tight text-fg sm:text-4xl lg:text-5xl">
                投递看板
              </h1>
              <p className="mt-3 max-w-xl text-sm text-muted sm:text-base">
                按状态查看并管理你的投递进度。
              </p>
              <p className="mt-2 text-xs text-muted sm:text-sm">
                拖动卡片可改状态
              </p>
            </div>
          </Reveal>
        </section>

        {loadError ? (
          <div
            role="alert"
            className="flex flex-wrap items-center gap-3 rounded-2xl border border-danger/30 bg-danger/10 p-3.5 text-sm font-medium text-danger"
          >
            <span>{loadError}</span>
            <button
              type="button"
              onClick={() => void load()}
              className="jp-btn jp-btn-ghost jp-btn-sm"
            >
              重试
            </button>
          </div>
        ) : null}
        {actionError ? (
          <p
            role="alert"
            className="rounded-2xl border border-danger/30 bg-danger/10 p-3.5 text-sm font-medium text-danger"
          >
            {actionError}
          </p>
        ) : null}

        {loading && items === null ? (
          <div className="flex gap-4" aria-busy="true" aria-label="投递记录加载中">
            {[0, 1, 2].map((key) => (
              <Skeleton key={key} className="h-56 w-72 shrink-0" />
            ))}
          </div>
        ) : isEmpty ? (
          <div className="jp-empty">
            <p>还没有投递记录，去岗位池点击“准备投递”即可加入看板。</p>
            <Link to="/jobs" className="jp-btn jp-btn-ghost jp-btn-sm mt-3 inline-flex">
              去岗位池
            </Link>
          </div>
        ) : (
          <Reveal delay={120}>
          <div className="flex snap-x gap-4 overflow-x-auto pb-4">
            {STATUS_COLUMNS.map((column, columnIndex) => {
              const columnItems = board.filter(
                (application) => application.status === column.status,
              );
              return (
                <Reveal
                  key={column.status}
                  delay={Math.min(columnIndex * 40, 240)}
                  className="w-72 shrink-0 snap-start"
                >
                <section
                  data-testid={`column-${column.status}`}
                  aria-label={`${column.label}列`}
                  onDragOver={(event) => handleDragOver(column.status, event)}
                  onDragLeave={handleDragLeave}
                  onDrop={(event) => handleDropOnColumn(column.status, event)}
                  className={`flex h-full w-full flex-col overflow-hidden rounded-2xl border shadow-card backdrop-blur-xl transition-shadow jp-inset ${
                    dragOverStatus === column.status
                      ? "border-primary ring-2 ring-primary/50"
                      : "border-hairline"
                  }`}
                >
                  <div className="jp-col-rule" aria-hidden />
                  <h2 className="border-b border-hairline px-4 py-3">
                    <span className="flex items-center justify-between gap-2">
                      <span className="font-display text-sm font-bold tracking-tight text-fg">
                        {column.label}
                      </span>
                      <span className="jp-badge jp-badge-weak">{columnItems.length}</span>
                    </span>
                    <span
                      className="mt-0.5 block font-mono text-[.6rem] font-semibold uppercase tracking-[.2em] text-faint"
                      aria-hidden
                    >
                      {String(columnIndex + 1).padStart(2, "0")} {column.status.toUpperCase()}
                    </span>
                  </h2>
                  <div className="flex-1 space-y-3 p-3">
                    {columnItems.length === 0 ? (
                      <div
                        className="jp-col-ghost"
                        data-ghost={`${String(columnIndex + 1).padStart(2, "0")} ${column.status.toUpperCase()}`}
                      >
                        暂无
                      </div>
                    ) : (
                      columnItems.map((application) => {
                        const busy = busyId === application.id;
                        const prepareResult = prepareResults[application.id];
                        const greeting = prepareResult
                          ? greetingText(prepareResult)
                          : "";
                        const summary = prepareResult
                          ? tailoredSummary(prepareResult)
                          : "";
                        const jobUrl = safeJobUrl(application.job.url);
                        const followUpDate = followUpDatePart(
                          application.next_follow_up_at,
                        );
                        const followUpOverdue = isFollowUpOverdue(
                          application.next_follow_up_at,
                        );
                        return (
                          <TiltCard key={application.id} max={3}>
                          <article
                            data-testid={`card-${application.id}`}
                            draggable
                            onDragStart={(event) =>
                              handleDragStart(application, event)
                            }
                            onDragEnd={handleDragEnd}
                            className={`jp-card jp-card-hover space-y-2.5 p-3.5 text-sm text-fg ${
                              draggedId === application.id
                                ? "cursor-grabbing opacity-60 outline outline-2 outline-dashed outline-primary/60"
                                : "cursor-grab"
                            }`}
                          >
                            <div>
                              <p className="font-display font-bold leading-snug text-fg">
                                {application.job.title}
                              </p>
                              <p className="mt-0.5 text-xs text-muted">
                                {application.job.company}
                                {application.job.city
                                  ? ` · ${application.job.city}`
                                  : ""}
                              </p>
                            </div>

                            <span className="jp-badge jp-badge-good">
                              {application.score != null
                                ? `匹配度 ${application.score}`
                                : "暂无匹配分"}
                            </span>

                            <label className="block">
                              <span className="jp-label">状态</span>
                              <select
                                data-testid={`status-select-${application.id}`}
                                aria-label={`状态：${application.job.title}`}
                                value={application.status}
                                disabled={busy}
                                onChange={(event) =>
                                  void handleStatusChange(
                                    application,
                                    event.target.value,
                                  )
                                }
                                className="jp-input py-1.5 text-xs"
                              >
                                {STATUS_COLUMNS.map((option) => (
                                  <option key={option.status} value={option.status}>
                                    {option.label}
                                  </option>
                                ))}
                              </select>
                            </label>

                            <label className="block">
                              <span className="jp-label">备注</span>
                              <textarea
                                data-testid={`notes-${application.id}`}
                                aria-label={`备注：${application.job.title}`}
                                value={
                                  notesDraft[application.id] ?? application.notes
                                }
                                disabled={busy}
                                rows={2}
                                onChange={(event) =>
                                  setNotesDraft((prev) => ({
                                    ...prev,
                                    [application.id]: event.target.value,
                                  }))
                                }
                                className="jp-textarea py-1.5 text-xs"
                              />
                            </label>

                            <div className="rounded-xl border border-hairline p-2.5">
                              <label className="block">
                                <span className="jp-label">下次跟进</span>
                                <input
                                  type="date"
                                  data-testid={`follow-up-${application.id}`}
                                  aria-label={`下次跟进：${application.job.title}`}
                                  value={
                                    followUpDraft[application.id] ?? followUpDate
                                  }
                                  disabled={busy}
                                  onChange={(event) =>
                                    setFollowUpDraft((prev) => ({
                                      ...prev,
                                      [application.id]: event.target.value,
                                    }))
                                  }
                                  className="jp-input py-1.5 text-xs"
                                />
                              </label>
                              <div className="mt-2 flex flex-wrap items-center gap-2">
                                <button
                                  type="button"
                                  data-testid={`save-follow-up-${application.id}`}
                                  onClick={() => void handleSaveFollowUp(application)}
                                  disabled={busy}
                                  className="jp-btn jp-btn-ghost jp-btn-sm"
                                >
                                  <Icon name="clipboard" size={14} />
                                  保存跟进
                                </button>
                                {followUpOverdue ? (
                                  <span
                                    data-testid={`follow-up-overdue-${application.id}`}
                                    className="text-xs font-semibold text-danger"
                                  >
                                    已到跟进时间
                                  </span>
                                ) : followUpDate ? (
                                  <span
                                    data-testid={`follow-up-upcoming-${application.id}`}
                                    className="text-xs text-muted"
                                  >
                                    跟进：{followUpDate}
                                  </span>
                                ) : null}
                              </div>
                            </div>

                            <div className="flex flex-wrap items-center gap-2">
                              <button
                                type="button"
                                data-testid={`save-notes-${application.id}`}
                                onClick={() => void handleSaveNotes(application)}
                                disabled={busy}
                                className="jp-btn jp-btn-ghost jp-btn-sm"
                              >
                                <Icon name="clipboard" size={14} />
                                保存备注
                              </button>
                              <button
                                type="button"
                                data-testid={`prepare-${application.id}`}
                                onClick={() => void handlePrepare(application)}
                                disabled={busy}
                                className="jp-btn jp-btn-primary jp-btn-sm"
                              >
                                <Icon name="send" size={14} />
                                {busy ? "准备中…" : "准备投递"}
                              </button>
                              {jobUrl ? (
                                <a
                                  data-testid={`open-job-${application.id}`}
                                  href={jobUrl}
                                  target="_blank"
                                  rel="noopener noreferrer"
                                  className="jp-btn jp-btn-ghost jp-btn-sm"
                                >
                                  <Icon name="external" size={14} />
                                  打开岗位
                                </a>
                              ) : (
                                <span
                                  data-testid={`open-job-${application.id}`}
                                  aria-disabled="true"
                                  className="jp-btn jp-btn-ghost jp-btn-sm cursor-not-allowed opacity-50"
                                >
                                  <Icon name="external" size={14} />
                                  打开岗位
                                </span>
                              )}
                            </div>

                            {prepareResult ? (
                              <div
                                data-testid={`prepare-result-${application.id}`}
                                className="space-y-1 rounded-xl border border-success/30 bg-success/10 p-2.5 text-xs text-success"
                              >
                                <p className="font-semibold">已准备投递材料。</p>
                                {greeting ? (
                                  <p className="whitespace-pre-wrap">
                                    招呼语：{greeting}
                                  </p>
                                ) : null}
                                {summary ? (
                                  <p className="whitespace-pre-wrap">
                                    定制简历：{summary}
                                  </p>
                                ) : null}
                              </div>
                            ) : null}

                            <p className="text-xs text-muted">
                              当前状态：{statusLabel(application.status)}
                            </p>
                          </article>
                          </TiltCard>
                        );
                      })
                    )}
                  </div>
                </section>
                </Reveal>
              );
            })}
          </div>
          </Reveal>
        )}
      </main>
    </div>
  );
}
