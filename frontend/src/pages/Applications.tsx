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

import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";

import {
  listApplications,
  prepareApplication,
  updateApplication,
  type Application,
  type ApplicationPrepareResult,
} from "../api/applications";
import { Brand } from "../components/Brand";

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

export default function Applications() {
  const [items, setItems] = useState<Application[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<number | null>(null);
  const [notesDraft, setNotesDraft] = useState<Record<number, string>>({});
  const [prepareResults, setPrepareResults] = useState<
    Record<number, ApplicationPrepareResult>
  >({});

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
      await load();
    } catch {
      setActionError(STATUS_ERROR);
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
      setNotesDraft((prev) => {
        const next = { ...prev };
        delete next[application.id];
        return next;
      });
      await load();
    } catch {
      setActionError(NOTES_ERROR);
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
      await load();
    } catch {
      setActionError(PREPARE_ERROR);
    } finally {
      setBusyId(null);
    }
  }

  const board = items ?? [];
  const total = board.length;
  const isEmpty = !loading && items !== null && total === 0;

  return (
    <div className="jp-page">
      <header className="jp-topbar">
        <div className="jp-shell jp-topbar-inner max-w-7xl">
          <div className="flex min-w-0 items-center gap-3">
            <Link to="/" className="shrink-0">
              <Brand />
            </Link>
            <span className="hidden text-slate-300 sm:inline">|</span>
            <span className="hidden truncate font-display text-lg font-bold tracking-tight text-white sm:inline">
              投递看板
            </span>
          </div>
          <div className="flex items-center gap-2">
            <Link to="/jobs" className="jp-navlink">
              岗位池
            </Link>
          </div>
        </div>
      </header>

      <main className="jp-shell max-w-7xl space-y-4 py-8 sm:py-10">
        {loadError ? (
          <p
            role="alert"
            className="rounded-2xl border border-rose/30 bg-rose/10 p-3.5 text-sm font-medium text-rose"
          >
            {loadError}
          </p>
        ) : null}
        {actionError ? (
          <p
            role="alert"
            className="rounded-2xl border border-rose/30 bg-rose/10 p-3.5 text-sm font-medium text-rose"
          >
            {actionError}
          </p>
        ) : null}

        {loading && items === null ? (
          <p className="text-sm text-slate-400">加载中…</p>
        ) : isEmpty ? (
          <div className="jp-empty">
            还没有投递记录，去岗位池点击“准备投递”即可加入看板。
          </div>
        ) : (
          <div className="flex snap-x animate-rise gap-4 overflow-x-auto pb-4">
            {STATUS_COLUMNS.map((column) => {
              const columnItems = board.filter(
                (application) => application.status === column.status,
              );
              return (
                <section
                  key={column.status}
                  data-testid={`column-${column.status}`}
                  className="flex w-72 shrink-0 snap-start flex-col rounded-2xl border border-white/10 bg-white/5 shadow-[0_24px_70px_-34px_rgba(0,0,0,0.95)] backdrop-blur-xl"
                >
                  <h2 className="flex items-center justify-between gap-2 border-b border-white/10 px-4 py-3 font-display text-sm font-bold tracking-tight text-white">
                    <span>{column.label}</span>
                    <span className="jp-badge jp-badge-weak">{columnItems.length}</span>
                  </h2>
                  <div className="flex-1 space-y-3 p-3">
                    {columnItems.length === 0 ? (
                      <p className="rounded-xl border border-dashed border-white/10 px-3 py-8 text-center text-xs text-slate-400">
                        暂无
                      </p>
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
                        return (
                          <article
                            key={application.id}
                            data-testid={`card-${application.id}`}
                            className="jp-card jp-card-hover space-y-2.5 p-3.5 text-sm text-slate-200"
                          >
                            <div>
                              <p className="font-display font-bold leading-snug text-white">
                                {application.job.title}
                              </p>
                              <p className="mt-0.5 text-xs text-slate-400">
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

                            <div className="flex flex-wrap items-center gap-2">
                              <button
                                type="button"
                                data-testid={`save-notes-${application.id}`}
                                onClick={() => void handleSaveNotes(application)}
                                disabled={busy}
                                className="jp-btn jp-btn-ghost jp-btn-sm"
                              >
                                保存备注
                              </button>
                              <button
                                type="button"
                                data-testid={`prepare-${application.id}`}
                                onClick={() => void handlePrepare(application)}
                                disabled={busy}
                                className="jp-btn jp-btn-primary jp-btn-sm"
                              >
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
                                  打开岗位
                                </a>
                              ) : (
                                <span
                                  data-testid={`open-job-${application.id}`}
                                  aria-disabled="true"
                                  className="jp-btn jp-btn-ghost jp-btn-sm cursor-not-allowed opacity-50"
                                >
                                  打开岗位
                                </span>
                              )}
                            </div>

                            {prepareResult ? (
                              <div
                                data-testid={`prepare-result-${application.id}`}
                                className="space-y-1 rounded-xl border border-emerald-400/30 bg-emerald-400/10 p-2.5 text-xs text-emerald-200"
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

                            <p className="text-xs text-slate-400">
                              当前状态：{statusLabel(application.status)}
                            </p>
                          </article>
                        );
                      })
                    )}
                  </div>
                </section>
              );
            })}
          </div>
        )}
      </main>
    </div>
  );
}
