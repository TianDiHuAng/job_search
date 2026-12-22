/**
 * Minimal job-pool page for the M3 crawler.
 *
 * Shows a site selector (boss/liepin/shixiseng), the selected site's session
 * status, a search/preference form, live crawl-task
 * progress consumed over an authenticated fetch-SSE stream (with a polling
 * fallback), pause/resume/cancel controls limited to legal transitions, and a
 * paginated, filterable job list. All backend text is rendered as plain React
 * text nodes — never raw HTML — and no session credentials are displayed.
 */

import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";

import { prepareApplication } from "../api/applications";
import { downloadMatchReport } from "../api/client";
import ExportControls from "../components/ExportControls";
import JobCompareDialog from "../components/JobCompareDialog";
import JobDetailDialog from "../components/JobDetailDialog";
import NotificationBell from "../components/NotificationBell";
import Marquee from "../fx/Marquee";
import Reveal from "../fx/Reveal";
import Icon from "../ui/Icon";
import Skeleton from "../ui/Skeleton";
import { useToast } from "../ui/Toast";

import {
  beginSiteLogin,
  cancelCrawlTask,
  createCrawlTask,
  DEFAULT_SITE,
  getSiteLogin,
  getPreferences,
  listCrawlTasks,
  listJobs,
  listSiteSessions,
  pauseCrawlTask,
  putPreferences,
  resumeCrawlTask,
  streamCrawlTaskEvents,
  SUPPORTED_SITES,
  type CrawlTask,
  type CrawlTaskEvent,
  type Job,
  type JobPage,
  type JobPreference,
  type JobPreferencePayload,
  type LoginFlow,
  type SiteSession,
  type TaskStatus,
} from "../api/crawler";
import {
  batchMatch,
  listMatches,
  matchJob,
  type MatchReport,
} from "../api/matching";
import {
  createMaterial,
  type Material,
  type MaterialKind,
} from "../api/materials";

const PAGE_SIZE = 10;
const MATERIAL_ERROR_FALLBACK = "生成失败，请稍后重试。";
const PREPARE_ERROR_FALLBACK = "准备投递失败，请稍后重试。";
const JOBS_LOAD_ERROR = "岗位列表加载失败，请刷新重试。";

/** localStorage key remembering the last crawl site the user selected. */
const SITE_STORAGE_KEY = "jobpilot.site";

/** True only for a value that is one of the supported crawl-site ids. */
function isSupportedSite(value: string | null): value is string {
  return value !== null && SUPPORTED_SITES.some((option) => option.id === value);
}

/**
 * Read the persisted crawl site, falling back to DEFAULT_SITE. Tolerates a
 * missing localStorage (SSR / tests) and any stored value that is not a known
 * site id.
 */
function readStoredSite(): string {
  try {
    if (typeof localStorage === "undefined") return DEFAULT_SITE;
    const stored = localStorage.getItem(SITE_STORAGE_KEY);
    return isSupportedSite(stored) ? stored : DEFAULT_SITE;
  } catch {
    return DEFAULT_SITE;
  }
}

/** Best-effort persist of the selected crawl site; never throws. */
function persistSite(site: string): void {
  try {
    if (typeof localStorage === "undefined") return;
    localStorage.setItem(SITE_STORAGE_KEY, site);
  } catch {
    // Storage may be unavailable (private mode, quota); ignore.
  }
}

/** localStorage key holding the JSON array of saved job filter views. */
const JOB_VIEWS_STORAGE_KEY = "jobpilot.jobViews";

/** Maximum length of a saved view name. */
const JOB_VIEW_NAME_MAX = 40;

/** One persisted set of job-list filter values. */
interface JobView {
  id: string;
  name: string;
  site: string;
  title: string;
  company: string;
  location: string;
}

/** True only for a value shaped like a persisted job view. */
function isJobView(value: unknown): value is JobView {
  if (typeof value !== "object" || value === null) return false;
  const record = value as Record<string, unknown>;
  return (
    typeof record.id === "string" &&
    typeof record.name === "string" &&
    typeof record.site === "string" &&
    typeof record.title === "string" &&
    typeof record.company === "string" &&
    typeof record.location === "string"
  );
}

/**
 * Read the persisted job views, tolerating a missing localStorage, invalid JSON
 * or any array entries that do not match the expected shape.
 */
function readStoredViews(): JobView[] {
  try {
    if (typeof localStorage === "undefined") return [];
    const raw = localStorage.getItem(JOB_VIEWS_STORAGE_KEY);
    if (!raw) return [];
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(isJobView);
  } catch {
    return [];
  }
}

/** Best-effort persist of the saved views; never throws. */
function persistViews(views: JobView[]): void {
  try {
    if (typeof localStorage === "undefined") return;
    localStorage.setItem(JOB_VIEWS_STORAGE_KEY, JSON.stringify(views));
  } catch {
    // Storage may be unavailable (private mode, quota); ignore.
  }
}

/**
 * Generate a stable-enough unique id for a saved view, preferring the platform
 * `crypto.randomUUID` and falling back to a timestamp + random suffix.
 */
function makeViewId(): string {
  try {
    if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
      return crypto.randomUUID();
    }
  } catch {
    // Fall through to the manual id.
  }
  return `view-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
}

/**
 * Parse the `offset` query param into a non-negative integer page offset.
 * Anything that is not a plain non-negative integer falls back to 0.
 */
function parseOffsetParam(value: string | null): number {
  if (value === null) return 0;
  const trimmed = value.trim();
  if (!/^\d+$/.test(trimmed)) return 0;
  const parsed = Number(trimmed);
  return Number.isSafeInteger(parsed) ? parsed : 0;
}

/** Real capability labels reused as a thin editorial marquee rail. */
const CAPABILITY_RAIL = ["简历解析", "岗位抓取", "智能匹配", "定制素材", "投递看板"];

/** Desk-side section rail: mono index + anchor for each key section. */
const SECTION_RAIL: { id: string; index: string; label: string }[] = [
  { id: "preferences", index: "01", label: "偏好" },
  { id: "progress", index: "02", label: "进度" },
  { id: "jobs", index: "03", label: "岗位" },
];

/** Sticky desk-side rail (xl+) anchoring to the page's key sections. */
function SectionRail() {
  const [active, setActive] = useState<string>("");

  useEffect(() => {
    if (typeof IntersectionObserver === "undefined") return;
    const nodes = SECTION_RAIL.map((item) => document.getElementById(item.id)).filter(
      (node): node is HTMLElement => node !== null,
    );
    if (nodes.length === 0) return;
    const observer = new IntersectionObserver(
      (entries) => {
        const visible = entries
          .filter((entry) => entry.isIntersecting)
          .sort((a, b) => b.intersectionRatio - a.intersectionRatio)[0];
        if (visible) setActive(visible.target.id);
      },
      { rootMargin: "-18% 0px -62% 0px", threshold: [0.05, 0.35, 0.7] },
    );
    nodes.forEach((node) => observer.observe(node));
    return () => observer.disconnect();
  }, []);

  return (
    <nav className="jp-rail hidden self-start xl:block" aria-label="页面章节">
      <ul className="space-y-1">
        {SECTION_RAIL.map((item) => (
          <li key={item.id}>
            <a
              href={`#${item.id}`}
              className="jp-rail-link"
              data-active={active === item.id ? "true" : undefined}
            >
              <span className="jp-rail-index" aria-hidden>
                {item.index}
              </span>
              <span>{item.label}</span>
            </a>
          </li>
        ))}
      </ul>
    </nav>
  );
}

const SESSION_STATUS_LABELS: Record<string, string> = {
  needs_login: "需要登录",
  ready: "已就绪",
  expired: "已过期",
  error: "异常",
};

type StepState = "done" | "current" | "pending";

/** Pill tint for one onboarding step state. */
function stepPillClass(state: StepState): string {
  if (state === "done") {
    return "bg-success/10 text-success ring-success/30";
  }
  if (state === "current") {
    return "bg-primary/10 text-primary ring-primary/30";
  }
  return "text-muted ring-hairline";
}

/**
 * Compact 3-step onboarding stepper for the site/session card: pick a site,
 * log in, then start crawling. It only reflects state — it never replaces the
 * existing status text or login button below it.
 */
function SessionStepper({ siteLabel, ready }: { siteLabel: string; ready: boolean }) {
  const steps: { key: number; label: string; state: StepState; detail?: string }[] = [
    { key: 1, label: "选择站点", state: "done", detail: siteLabel },
    { key: 2, label: "登录站点", state: ready ? "done" : "current" },
    { key: 3, label: "开始抓取", state: ready ? "current" : "pending" },
  ];
  return (
    <div className="mt-4">
      <ol className="flex flex-wrap items-center gap-2" aria-label="上手步骤">
        {steps.map((step) => (
          <li key={step.key} className="min-w-0">
            <span
              data-testid={`session-step-${step.key}`}
              data-state={step.state}
              className={`inline-flex max-w-full items-center gap-1.5 rounded-full px-2.5 py-1 text-[11px] font-medium ring-1 ring-inset ${stepPillClass(
                step.state,
              )}`}
            >
              {step.state === "done" ? (
                <Icon name="check" size={12} />
              ) : (
                <span
                  aria-hidden
                  className={`grid h-4 w-4 shrink-0 place-items-center rounded-full border text-[10px] font-semibold ${
                    step.state === "current"
                      ? "border-primary/30 bg-primary/15 text-primary"
                      : "border-hairline text-muted"
                  }`}
                >
                  {step.key}
                </span>
              )}
              <span className="truncate">{step.label}</span>
              {step.detail ? (
                <span className="truncate opacity-75">· {step.detail}</span>
              ) : null}
            </span>
          </li>
        ))}
      </ol>
      {!ready ? (
        <p className="mt-2 text-xs text-muted">
          登录会在有头浏览器中完成，由你本人操作；不会代填、也不会绕过验证码。
        </p>
      ) : null}
    </div>
  );
}

const TASK_STATUS_LABELS: Record<TaskStatus, string> = {
  queued: "排队中",
  running: "进行中",
  paused: "已暂停",
  completed: "已完成",
  failed: "失败",
  cancelled: "已取消",
};

const VERDICT_LABELS: Record<string, string> = {
  strong: "强匹配",
  good: "较匹配",
  fair: "一般匹配",
  weak: "匹配较弱",
};

const DIMENSION_LABELS: Record<string, string> = {
  skills: "技能",
  experience: "经验",
  education: "学历",
  salary: "薪资",
  location: "地点",
  remote: "远程",
};

const TERMINAL: ReadonlySet<TaskStatus> = new Set<TaskStatus>([
  "completed",
  "failed",
  "cancelled",
]);

function splitList(value: string): string[] {
  return value
    .split(/[,，、\s]+/)
    .map((item) => item.trim())
    .filter(Boolean);
}

function parseNumber(value: string): number | null {
  const trimmed = value.trim();
  if (!trimmed) return null;
  const parsed = Number(trimmed);
  return Number.isFinite(parsed) ? parsed : null;
}

function errorMessage(reason: unknown, fallback: string): string {
  if (
    typeof reason === "object" &&
    reason !== null &&
    "response" in reason &&
    typeof (reason as { response?: unknown }).response === "object" &&
    (reason as { response?: { data?: unknown } }).response !== null
  ) {
    const data = (reason as { response: { data?: unknown } }).response.data;
    if (typeof data === "object" && data !== null && "detail" in data) {
      const detail = (data as { detail?: unknown }).detail;
      if (typeof detail === "string" && detail.trim()) {
        return detail;
      }
    }
  }
  return fallback;
}

/** Bounded set of display labels for a JSON-Resume `skills` array. */
function skillLabels(skills: unknown): string[] {
  if (!Array.isArray(skills)) {
    return [];
  }
  const labels: string[] = [];
  const push = (value: unknown) => {
    if (typeof value === "string" && value.trim()) {
      labels.push(value.trim());
    }
  };
  for (const entry of skills) {
    if (typeof entry === "string") {
      push(entry);
    } else if (typeof entry === "object" && entry !== null) {
      const record = entry as { name?: unknown; keywords?: unknown };
      push(record.name);
      if (Array.isArray(record.keywords)) {
        record.keywords.forEach(push);
      }
    }
  }
  // De-duplicate while preserving order.
  return Array.from(new Set(labels));
}

/** Greeting text: the flattened `text` field, falling back to `content.text`. */
function materialGreetingText(material: Material): string {
  if (material.text && material.text.trim()) {
    return material.text;
  }
  const raw = material.content?.text;
  return typeof raw === "string" ? raw : "";
}

/**
 * Copy text to the clipboard with a graceful degradation path: prefer the async
 * Clipboard API and fall back to a hidden textarea + `document.execCommand`.
 * Resolves to whether the copy succeeded; never throws.
 */
async function copyTextToClipboard(text: string): Promise<boolean> {
  try {
    if (
      typeof navigator !== "undefined" &&
      navigator.clipboard &&
      typeof navigator.clipboard.writeText === "function"
    ) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // Fall through to the legacy path below.
  }
  try {
    if (
      typeof document !== "undefined" &&
      typeof document.execCommand === "function"
    ) {
      const area = document.createElement("textarea");
      area.value = text;
      area.setAttribute("readonly", "");
      area.style.position = "fixed";
      area.style.opacity = "0";
      document.body.appendChild(area);
      area.select();
      const ok = document.execCommand("copy");
      document.body.removeChild(area);
      return ok;
    }
  } catch {
    // Ignore and report failure.
  }
  return false;
}

function numberFrom(value: unknown): number {
  if (typeof value === "number" && Number.isFinite(value)) return value;
  if (typeof value === "string") {
    const parsed = Number(value);
    if (Number.isFinite(parsed)) return parsed;
  }
  return 0;
}

function jobSalary(job: Job): string {
  if (job.salary_text) return job.salary_text;
  if (job.salary_min != null || job.salary_max != null) {
    const min = job.salary_min ?? "?";
    const max = job.salary_max ?? "?";
    const unit = job.salary_unit ?? "";
    return `${min}-${max}${unit}`;
  }
  return "面议";
}

/** Safely read one dimension value without trusting its shape. */
function asDimension(value: unknown): { score: number | null; detail: string } {
  if (typeof value === "object" && value !== null) {
    const record = value as { score?: unknown; detail?: unknown };
    const score =
      typeof record.score === "number" && Number.isFinite(record.score)
        ? record.score
        : null;
    const detail = typeof record.detail === "string" ? record.detail : "";
    return { score, detail };
  }
  return { score: null, detail: "" };
}

function verdictLabel(verdict: string): string {
  return VERDICT_LABELS[verdict] ?? verdict;
}

function verdictClass(verdict: string): string {
  switch (verdict) {
    case "strong":
      return "jp-badge-strong";
    case "good":
      return "jp-badge-good";
    case "fair":
      return "jp-badge-fair";
    case "weak":
      return "jp-badge-weak";
    default:
      return "jp-badge-weak";
  }
}

/** Ring stroke color keyed to the match verdict, resolved from theme tokens. */
function scoreRingColor(verdict: string): string {
  switch (verdict) {
    case "strong":
      return "rgb(var(--c-success))";
    case "good":
      return "rgb(var(--c-primary))";
    case "fair":
      return "rgb(var(--c-warning))";
    default:
      return "rgb(var(--c-faint))";
  }
}

/**
 * Compact circular match-score gauge (0–100). Purely decorative: it exposes no
 * text, so the surrounding badge's text stays exactly `匹配度 {score} · {label}`.
 * The stroke animates on mount via a CSS transition on `stroke-dashoffset`.
 */
function ScoreRing({
  score,
  verdict,
  className = "h-6 w-6",
}: {
  score: number;
  verdict: string;
  className?: string;
}) {
  const value = Number.isFinite(score) ? Math.max(0, Math.min(100, score)) : 0;
  const radius = 15.5;
  const circumference = 2 * Math.PI * radius;
  const color = scoreRingColor(verdict);
  const [shown, setShown] = useState(0);

  useEffect(() => {
    const frame = requestAnimationFrame(() => setShown(value));
    return () => cancelAnimationFrame(frame);
  }, [value]);

  const offset = circumference - (shown / 100) * circumference;

  return (
    <span className={`grid shrink-0 place-items-center ${className}`} aria-hidden="true">
      <svg viewBox="0 0 36 36" className="h-full w-full -rotate-90">
        <circle
          cx="18"
          cy="18"
          r={radius}
          fill="none"
          style={{ stroke: "rgb(var(--c-hairline))" }}
          strokeWidth="3.5"
        />
        <circle
          cx="18"
          cy="18"
          r={radius}
          fill="none"
          style={{
            stroke: color,
            transition: "stroke-dashoffset .9s cubic-bezier(.22,1,.36,1)",
          }}
          strokeWidth="3.5"
          strokeLinecap="round"
          strokeDasharray={circumference}
          strokeDashoffset={offset}
        />
        <circle cx="18" cy="18" r="2.2" style={{ fill: color, opacity: 0.55 }} />
      </svg>
    </span>
  );
}

/** Keep the newest report when a job has reports for more than one resume. */
function isNewerReport(candidate: MatchReport, current: MatchReport): boolean {
  if (candidate.updated_at && current.updated_at) {
    if (candidate.updated_at !== current.updated_at) {
      return candidate.updated_at > current.updated_at;
    }
  }
  return candidate.id > current.id;
}

/** Read-only match detail panel; every value is rendered as escaped text. */
function MatchDetailPanel({ report }: { report: MatchReport }) {
  const dimensionEntries = Object.entries(report.dimensions ?? {});
  const sections: { label: string; items: string[] }[] = [
    { label: "匹配技能", items: report.matched_skills ?? [] },
    { label: "缺失技能", items: report.missing_skills ?? [] },
    { label: "推荐理由", items: report.reasons ?? [] },
    { label: "待补齐差距", items: report.gaps ?? [] },
  ];
  return (
    <div
      data-testid="match-detail"
      className="mt-3 space-y-3 rounded-2xl border border-hairline jp-inset p-4 text-sm text-fg"
    >
      <p className="font-medium text-fg">
        综合匹配度：{report.score}（{verdictLabel(report.verdict)}）· 引擎：
        {report.engine}
      </p>
      {dimensionEntries.length > 0 ? (
        <div>
          <h3 className="text-xs font-semibold uppercase tracking-wide text-muted">维度</h3>
          <ul className="mt-1 space-y-0.5">
            {dimensionEntries.map(([key, raw]) => {
              const dim = asDimension(raw);
              return (
                <li key={key}>
                  {DIMENSION_LABELS[key] ?? key}：
                  {dim.score == null ? "未评估" : `${dim.score}`}
                  {dim.detail ? ` — ${dim.detail}` : ""}
                </li>
              );
            })}
          </ul>
        </div>
      ) : null}
      {sections.map((section) =>
        section.items.length > 0 ? (
          <div key={section.label}>
            <h3 className="text-xs font-semibold uppercase tracking-wide text-muted">{section.label}</h3>
            <ul className="mt-1 list-disc pl-5">
              {section.items.map((item, index) => (
                <li key={`${section.label}-${index}`}>{item}</li>
              ))}
            </ul>
          </div>
        ) : null,
      )}
    </div>
  );
}

/** Best-effort warning string from a material's content (never raw HTML). */
function materialWarning(material: Material | null): string {
  const warning = material?.content?.warning;
  return typeof warning === "string" ? warning : "";
}

/**
 * Per-job materials generation: the "生成招呼语" / "生成定制简历" actions and
 * their read-only results. The greeting is shown as text with a copy button;
 * the tailored resume is shown as a summary + skills preview. Every value is a
 * React text node (never raw HTML) and no token ever appears in a URL.
 */
function MaterialsPanel({ jobId, useLlm }: { jobId: number; useLlm: boolean }) {
  const { push } = useToast();
  const [greeting, setGreeting] = useState<Material | null>(null);
  const [tailored, setTailored] = useState<Material | null>(null);
  const [busyKind, setBusyKind] = useState<MaterialKind | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [copyState, setCopyState] = useState<"idle" | "copied" | "failed">("idle");

  async function handleGenerate(kind: MaterialKind) {
    setBusyKind(kind);
    setError(null);
    setCopyState("idle");
    try {
      const material = await createMaterial(jobId, { kind, use_llm: useLlm });
      if (kind === "greeting") {
        setGreeting(material);
      } else if (kind === "tailored_resume") {
        setTailored(material);
      }
    } catch (reason) {
      setError(errorMessage(reason, MATERIAL_ERROR_FALLBACK));
    } finally {
      setBusyKind(null);
    }
  }

  async function handleCopy(text: string) {
    const ok = await copyTextToClipboard(text);
    setCopyState(ok ? "copied" : "failed");
    push(ok ? "已复制到剪贴板" : "复制失败，请手动选择文本", ok ? "success" : "error");
  }

  const greetingText = greeting ? materialGreetingText(greeting) : "";
  const summary =
    tailored && typeof tailored.content?.summary === "string"
      ? tailored.content.summary
      : "";
  const skills = tailored ? skillLabels(tailored.content?.skills) : [];
  const warning = materialWarning(greeting) || materialWarning(tailored);

  return (
    <div
      data-testid={`materials-panel-${jobId}`}
      className="mt-3 space-y-3 rounded-2xl border border-hairline jp-inset p-4 text-sm text-fg"
    >
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-xs font-semibold uppercase tracking-wide text-muted">求职素材</span>
        <button
          type="button"
          onClick={() => void handleGenerate("greeting")}
          disabled={busyKind !== null}
          className="jp-btn jp-btn-ghost jp-btn-sm"
        >
          {busyKind === "greeting" ? "生成中…" : "生成招呼语"}
        </button>
        <button
          type="button"
          onClick={() => void handleGenerate("tailored_resume")}
          disabled={busyKind !== null}
          className="jp-btn jp-btn-subtle jp-btn-sm"
        >
          {busyKind === "tailored_resume" ? "生成中…" : "生成定制简历"}
        </button>
      </div>
      {error ? (
        <p role="alert" className="text-xs font-medium text-danger">
          {error}
        </p>
      ) : null}
      {greeting ? (
        <div data-testid="greeting-result" className="space-y-1.5 rounded-xl jp-inset p-3 ring-1 ring-inset ring-hairline">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <h3 className="font-semibold text-fg">招呼语</h3>
            <button
              type="button"
              onClick={() => void handleCopy(greetingText)}
              className="jp-btn jp-btn-ghost jp-btn-sm"
            >
              复制
            </button>
          </div>
          <p data-testid="greeting-text" className="whitespace-pre-wrap text-muted">
            {greetingText}
          </p>
          {copyState === "copied" ? (
            <p className="text-xs font-medium text-success">已复制</p>
          ) : copyState === "failed" ? (
            <p className="text-xs font-medium text-warning">复制失败，请手动选择文本复制。</p>
          ) : null}
        </div>
      ) : null}
      {tailored ? (
        <div data-testid="tailored-resume-preview" className="space-y-1.5 rounded-xl jp-inset p-3 ring-1 ring-inset ring-hairline">
          <h3 className="font-semibold text-fg">定制简历预览</h3>
          {summary ? (
            <p className="whitespace-pre-wrap text-muted">{summary}</p>
          ) : (
            <p className="text-xs text-muted">暂无摘要</p>
          )}
          {skills.length > 0 ? (
            <div>
              <span className="text-xs text-muted">技能</span>
              <ul className="mt-1 flex flex-wrap gap-2">
                {skills.map((label, index) => (
                  <li key={`${label}-${index}`} className="jp-chip">
                    {label}
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </div>
      ) : null}
      {warning ? <p className="text-xs font-medium text-warning">{warning}</p> : null}
    </div>
  );
}

export default function JobPool() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const { push } = useToast();

  // One-shot initial filter state read from the URL. Only the first render's
  // values feed the useState initializers below; later URL changes (e.g. the
  // browser back/forward buttons) are intentionally NOT copied back into form
  // state, so typed-but-unsubmitted input is never clobbered and a URL write
  // can never trigger an extra fetch. All writes go through `syncFiltersToUrl`,
  // which uses `setSearchParams(..., { replace: true })` to keep the address
  // bar in sync without adding history entries or reload loops.
  const urlSiteParam = searchParams.get("site");
  const urlSite = isSupportedSite(urlSiteParam) ? urlSiteParam : null;
  const urlOffset = parseOffsetParam(searchParams.get("offset"));

  const [site, setSite] = useState<string>(() => urlSite ?? readStoredSite());
  const [sessions, setSessions] = useState<SiteSession[] | null>(null);
  const [prefsLoaded, setPrefsLoaded] = useState(false);
  const [loginFlow, setLoginFlow] = useState<LoginFlow | null>(null);
  const [sessionBusy, setSessionBusy] = useState(false);

  const [targetRoles, setTargetRoles] = useState("");
  const [cities, setCities] = useState("");
  const [salaryMin, setSalaryMin] = useState("");
  const [salaryMax, setSalaryMax] = useState("");
  const [jobType, setJobType] = useState("");
  const [experienceLevel, setExperienceLevel] = useState("");
  const [degree, setDegree] = useState("");
  const [remoteOk, setRemoteOk] = useState(false);
  const [maxPages, setMaxPages] = useState("1");
  const [savingPrefs, setSavingPrefs] = useState(false);
  const [creating, setCreating] = useState(false);

  const [task, setTask] = useState<CrawlTask | null>(null);
  const [streaming, setStreaming] = useState(false);
  const [actionBusy, setActionBusy] = useState(false);

  const [jobsPage, setJobsPage] = useState<JobPage | null>(null);
  const [jobsLoading, setJobsLoading] = useState(true);
  const [offset, setOffset] = useState(urlOffset);
  const [filterSite, setFilterSite] = useState(urlSite ?? "");
  const [filterTitle, setFilterTitle] = useState(() => searchParams.get("title") ?? "");
  const [filterCompany, setFilterCompany] = useState(() => searchParams.get("company") ?? "");
  const [filterLocation, setFilterLocation] = useState(() => searchParams.get("location") ?? "");

  // Saved filter views: persisted locally, rendered as chips by the filters.
  const [views, setViews] = useState<JobView[]>(() => readStoredViews());
  const [saveViewOpen, setSaveViewOpen] = useState(false);
  const [viewName, setViewName] = useState("");
  const viewPopoverRef = useRef<HTMLDivElement | null>(null);
  const viewToggleRef = useRef<HTMLButtonElement | null>(null);
  const selectAllRef = useRef<HTMLInputElement | null>(null);

  // M4 matching: latest report per job id, per-job busy flags, and UI state.
  const [matches, setMatches] = useState<Record<number, MatchReport>>({});
  const [matchBusy, setMatchBusy] = useState<Record<number, boolean>>({});
  const [prepareBusy, setPrepareBusy] = useState<Record<number, boolean>>({});
  const [batchBusy, setBatchBusy] = useState(false);
  const [batchSelectedBusy, setBatchSelectedBusy] = useState(false);
  // Jobs checked for a "match only selected" batch run. Cleared whenever the
  // visible job list is replaced (new filter/page/site) so a stale selection can
  // never match jobs that are no longer on screen.
  const [selectedIds, setSelectedIds] = useState<Set<number>>(() => new Set());
  const [useLlm, setUseLlm] = useState(false);
  const [detailJobId, setDetailJobId] = useState<number | null>(null);
  // Full job-detail drawer target; null when the dialog is closed.
  const [detailJob, setDetailJob] = useState<Job | null>(null);
  // Side-by-side comparison of 2–4 selected jobs; closing keeps the selection.
  const [compareOpen, setCompareOpen] = useState(false);
  // Standalone HTML match-report download in flight.
  const [reportExportBusy, setReportExportBusy] = useState(false);

  const [error, setError] = useState<string | null>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);

  const streamAbort = useRef<AbortController | null>(null);
  /** Intent already handled for the current navigation (reset on new intent). */
  const handledIntentRef = useRef<string | null>(null);

  const refreshMatches = useCallback(async () => {
    try {
      const page = await listMatches({ limit: 100 });
      const next: Record<number, MatchReport> = {};
      for (const report of page.items) {
        const existing = next[report.job_id];
        if (!existing || isNewerReport(report, existing)) {
          next[report.job_id] = report;
        }
      }
      setMatches(next);
    } catch {
      // Badge refresh is non-fatal; keep any previously loaded badges.
    }
  }, []);

  const loadJobs = useCallback(
    async (
      nextOffset: number,
      override?: { site?: string; title?: string; company?: string; location?: string },
    ) => {
      setJobsLoading(true);
      try {
        const siteFilter =
          override?.site !== undefined ? override.site : filterSite;
        const titleFilter =
          override?.title !== undefined ? override.title : filterTitle;
        const companyFilter =
          override?.company !== undefined ? override.company : filterCompany;
        const locationFilter =
          override?.location !== undefined ? override.location : filterLocation;
        const page = await listJobs({
          site: siteFilter.trim() || undefined,
          title: titleFilter.trim() || undefined,
          company: companyFilter.trim() || undefined,
          location: locationFilter.trim() || undefined,
          limit: PAGE_SIZE,
          offset: nextOffset,
        });
        setJobsPage(page);
        setOffset(nextOffset);
        // A freshly loaded page replaces the visible set: drop any selection so
        // it cannot leak across filters, pages, or sites.
        setSelectedIds(new Set());
        setError((prev) => (prev === JOBS_LOAD_ERROR ? null : prev));
        void refreshMatches();
      } catch {
        setError(JOBS_LOAD_ERROR);
      } finally {
        setJobsLoading(false);
      }
    },
    [filterSite, filterTitle, filterCompany, filterLocation, refreshMatches],
  );

  const applyPreference = useCallback((pref: JobPreference) => {
    setTargetRoles(pref.target_roles.join(", "));
    setCities(pref.cities.join(", "));
    setSalaryMin(pref.salary_min != null ? String(pref.salary_min) : "");
    setSalaryMax(pref.salary_max != null ? String(pref.salary_max) : "");
    setJobType(pref.job_type ?? "");
    setExperienceLevel(pref.experience_level ?? "");
    setDegree(pref.degree ?? "");
    setRemoteOk(Boolean(pref.remote_ok));
  }, []);

  useEffect(() => {
    let cancelled = false;
    Promise.all([listSiteSessions(), getPreferences(), listCrawlTasks()])
      .then(([loadedSessions, pref, tasks]) => {
        if (cancelled) return;
        setSessions(loadedSessions);
        applyPreference(pref);
        setPrefsLoaded(true);
        // Only adopt a task belonging to the default (initially selected) site,
        // so the panel never acts on another site's task.
        const siteTasks = tasks.filter((item) => item.site === DEFAULT_SITE);
        const active = siteTasks.find((item) => !TERMINAL.has(item.status));
        setTask(active ?? siteTasks[0] ?? null);
      })
      .catch(() => {
        if (!cancelled) {
          setError("初始化数据加载失败，请刷新重试。");
        }
      });
    // Seed the list from the URL (site/title/company/location/offset) once.
    void loadJobs(urlOffset);
    return () => {
      cancelled = true;
    };
    // Filters are applied explicitly; initial load only runs once.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(
    () => () => {
      streamAbort.current?.abort();
    },
    [],
  );

  // Close the save-view popover on Escape or an outside pointer press.
  useEffect(() => {
    if (!saveViewOpen) return;
    function handleKey(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setSaveViewOpen(false);
        viewToggleRef.current?.focus();
      }
    }
    function handlePointer(event: MouseEvent) {
      if (
        viewPopoverRef.current &&
        !viewPopoverRef.current.contains(event.target as Node)
      ) {
        setSaveViewOpen(false);
      }
    }
    document.addEventListener("keydown", handleKey);
    document.addEventListener("mousedown", handlePointer);
    return () => {
      document.removeEventListener("keydown", handleKey);
      document.removeEventListener("mousedown", handlePointer);
    };
  }, [saveViewOpen]);

  const selectedSession = sessions?.find((item) => item.site === site) ?? null;
  const siteLabel =
    SUPPORTED_SITES.find((option) => option.id === site)?.label ?? site;

  const subscribeToTask = useCallback((taskId: number) => {
    streamAbort.current?.abort();
    const controller = new AbortController();
    streamAbort.current = controller;
    setStreaming(true);
    void streamCrawlTaskEvents(
      taskId,
      {
        onEvent: (event: CrawlTaskEvent) => {
          if (event.kind === "progress" && event.payload) {
            const progress = event.payload.progress;
            const stats = event.payload.stats;
            setTask((prev) =>
              prev && prev.id === taskId
                ? {
                    ...prev,
                    status: "running",
                    progress:
                      progress && typeof progress === "object"
                        ? (progress as Record<string, unknown>)
                        : prev.progress,
                    stats:
                      stats && typeof stats === "object"
                        ? (stats as Record<string, unknown>)
                        : prev.stats,
                  }
                : prev,
            );
          }
        },
        onTask: (snapshot: CrawlTask) => {
          setTask((prev) => (prev && prev.id === snapshot.id ? snapshot : prev));
        },
        onTerminal: (status: TaskStatus) => {
          setStreaming(false);
          setTask((prev) => (prev ? { ...prev, status } : prev));
          void loadJobs(offset);
        },
        onError: () => {
          setStatusMessage("实时进度连接中断，已切换为轮询。");
        },
      },
      { signal: controller.signal },
    ).finally(() => {
      if (!controller.signal.aborted) {
        setStreaming(false);
      }
    });
  }, [loadJobs, offset]);

  async function handleSavePreferences(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSavingPrefs(true);
    setError(null);
    setStatusMessage(null);
    const payload: JobPreferencePayload = {
      target_roles: splitList(targetRoles),
      cities: splitList(cities),
      salary_min: parseNumber(salaryMin),
      salary_max: parseNumber(salaryMax),
      job_type: jobType.trim() || null,
      experience_level: experienceLevel.trim() || null,
      degree: degree.trim() || null,
      remote_ok: remoteOk,
    };
    try {
      const saved = await putPreferences(payload);
      applyPreference(saved);
      setStatusMessage("求职偏好已保存。");
    } catch (reason) {
      setError(errorMessage(reason, "求职偏好保存失败，请重试。"));
    } finally {
      setSavingPrefs(false);
    }
  }

  async function handleCreateTask() {
    setCreating(true);
    setError(null);
    setStatusMessage(null);
    try {
      const created = await createCrawlTask({
        site,
        params: {
          keywords: splitList(targetRoles),
          cities: splitList(cities),
          max_pages: Math.max(1, Math.min(100, Number(maxPages) || 1)),
          filters: {
            salary_min: parseNumber(salaryMin),
            salary_max: parseNumber(salaryMax),
            job_type: jobType.trim() || null,
            experience_level: experienceLevel.trim() || null,
            degree: degree.trim() || null,
            remote_ok: remoteOk,
          },
        },
      });
      setTask(created);
      setStatusMessage("爬取任务已创建。");
      subscribeToTask(created.id);
      void loadJobs(offset);
    } catch (reason) {
      setError(errorMessage(reason, "爬取任务创建失败，请确认会话已就绪后重试。"));
    } finally {
      setCreating(false);
    }
  }

  async function handleMatch(job: Job) {
    setMatchBusy((prev) => ({ ...prev, [job.id]: true }));
    setError(null);
    setStatusMessage(null);
    try {
      const report = await matchJob(job.id, { use_llm: useLlm });
      setMatches((prev) => ({ ...prev, [job.id]: report }));
      setDetailJobId(job.id);
      setStatusMessage("匹配完成。");
    } catch (reason) {
      setError(errorMessage(reason, "匹配失败，请稍后重试。"));
    } finally {
      setMatchBusy((prev) => ({ ...prev, [job.id]: false }));
    }
  }

  /**
   * "准备投递": prepare materials + record a `preparing` application for this
   * job, then open the kanban board. Semi-automatic only — nothing is submitted
   * or navigated to a recruitment site; the user opens the job page themself.
   */
  async function handlePrepareApplication(job: Job) {
    setPrepareBusy((prev) => ({ ...prev, [job.id]: true }));
    setError(null);
    setStatusMessage(null);
    try {
      await prepareApplication({ job_id: job.id });
      setStatusMessage("已准备投递材料，正在打开投递看板…");
      navigate("/applications");
    } catch {
      setError(PREPARE_ERROR_FALLBACK);
    } finally {
      setPrepareBusy((prev) => ({ ...prev, [job.id]: false }));
    }
  }

  function toggleDetail(jobId: number) {
    setDetailJobId((prev) => (prev === jobId ? null : jobId));
  }

  async function handleBatchMatch() {
    const jobs = jobsPage?.items ?? [];
    if (jobs.length === 0) return;
    setBatchBusy(true);
    setError(null);
    setStatusMessage(null);
    try {
      const result = await batchMatch({
        job_ids: jobs.slice(0, 50).map((job) => job.id),
        use_llm: useLlm,
      });
      await refreshMatches();
      setStatusMessage(
        `批量匹配完成：匹配 ${result.matched} 个，跳过 ${result.skipped} 个。`,
      );
    } catch (reason) {
      setError(errorMessage(reason, "批量匹配失败，请稍后重试。"));
    } finally {
      setBatchBusy(false);
    }
  }

  /** Download the standalone HTML match report through the blob helper. */
  async function handleExportMatchReport() {
    setReportExportBusy(true);
    try {
      const filename = await downloadMatchReport();
      push(`已导出 ${filename}`, "success");
    } catch {
      push("导出失败，请稍后重试。", "error");
    } finally {
      setReportExportBusy(false);
    }
  }

  /** Toggle one job's selection state. */
  function toggleSelect(jobId: number, checked: boolean) {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (checked) next.add(jobId);
      else next.delete(jobId);
      return next;
    });
  }

  /** Select or clear every job id on the current page. */
  function toggleSelectAll(checked: boolean) {
    const pageIds = (jobsPage?.items ?? []).map((job) => job.id);
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (checked) {
        for (const id of pageIds) next.add(id);
      } else {
        for (const id of pageIds) next.delete(id);
      }
      return next;
    });
  }

  /**
   * "匹配所选（N）": batch-match only the checked jobs. Sends just the explicit
   * ids (no filters/limit), then clears the selection and refreshes badges.
   */
  async function handleBatchMatchSelected() {
    const ids = Array.from(selectedIds);
    if (ids.length === 0) return;
    setBatchSelectedBusy(true);
    setError(null);
    setStatusMessage(null);
    try {
      await batchMatch({ job_ids: ids, use_llm: useLlm });
      await refreshMatches();
      push(`已匹配 ${ids.length} 个岗位`, "success");
      setSelectedIds(new Set());
    } catch (reason) {
      const message = errorMessage(reason, "批量匹配失败，请稍后重试。");
      setError(message);
      push(message, "error");
    } finally {
      setBatchSelectedBusy(false);
    }
  }

  /**
   * Open the side-by-side comparison for the current 2–4 selected jobs. The
   * selection is left intact, so closing the dialog restores the same view.
   */
  function handleOpenCompare() {
    if (selectedCount < 2 || selectedCount > 4) return;
    setCompareOpen(true);
  }

  async function handleTaskAction(action: "pause" | "resume" | "cancel") {
    if (!task) return;
    setActionBusy(true);
    setError(null);
    try {
      if (action === "pause") {
        streamAbort.current?.abort();
        setStreaming(false);
        setTask(await pauseCrawlTask(task.id));
      } else if (action === "resume") {
        const resumed = await resumeCrawlTask(task.id);
        setTask(resumed);
        subscribeToTask(resumed.id);
      } else {
        streamAbort.current?.abort();
        setStreaming(false);
        setTask(await cancelCrawlTask(task.id));
        void loadJobs(offset);
      }
    } catch (reason) {
      setError(errorMessage(reason, "任务操作失败，请重试。"));
    } finally {
      setActionBusy(false);
    }
  }

  async function refreshSessions(nextSite?: string) {
    try {
      const refreshed = await listSiteSessions(nextSite);
      setSessions(refreshed);
    } catch (reason) {
      setError(errorMessage(reason, "站点会话状态加载失败，请刷新重试。"));
    }
  }

  /**
   * Mirror the current filter state into the URL query with `replace: true`,
   * preserving unrelated params (e.g. a pending `intent`) and omitting empty
   * values (and a zero offset). A pure write: it never triggers a fetch, so it
   * cannot create a reload loop.
   */
  function syncFiltersToUrl(next: {
    site?: string;
    title?: string;
    company?: string;
    location?: string;
    offset?: number;
  }): void {
    const params = new URLSearchParams(searchParams);
    const assign = (key: string, value: string) => {
      const trimmed = value.trim();
      if (trimmed) params.set(key, trimmed);
      else params.delete(key);
    };
    if (next.site !== undefined) assign("site", next.site);
    if (next.title !== undefined) assign("title", next.title);
    if (next.company !== undefined) assign("company", next.company);
    if (next.location !== undefined) assign("location", next.location);
    if (next.offset !== undefined) {
      if (next.offset > 0) params.set("offset", String(next.offset));
      else params.delete("offset");
    }
    setSearchParams(params, { replace: true });
  }

  /** Reload one page and mirror the new offset into the URL. */
  function goToOffset(nextOffset: number): void {
    void loadJobs(nextOffset);
    syncFiltersToUrl({
      site: filterSite,
      title: filterTitle,
      company: filterCompany,
      location: filterLocation,
      offset: nextOffset,
    });
  }

  function handleSelectSite(nextSite: string) {
    if (nextSite === site) return;
    streamAbort.current?.abort();
    setStreaming(false);
    // Keep the job list scoped to the crawl site: switching site also updates
    // the manual 岗位站点 filter and reloads /jobs for that site.
    setFilterSite(nextSite);
    setSite(nextSite);
    persistSite(nextSite);
    setLoginFlow(null);
    setError(null);
    setStatusMessage(null);
    // Drop the current task immediately so pause/cancel can never act on a
    // task belonging to a different site.
    setTask(null);
    void refreshSessions(nextSite);
    void loadJobs(0, { site: nextSite });
    syncFiltersToUrl({
      site: nextSite,
      title: filterTitle,
      company: filterCompany,
      location: filterLocation,
      offset: 0,
    });
  }

  async function handleBeginLogin() {
    setSessionBusy(true);
    setError(null);
    try {
      const flow = await beginSiteLogin(site);
      setLoginFlow(flow);
      const refreshed = await listSiteSessions(site);
      setSessions(refreshed);
    } catch (reason) {
      setError(errorMessage(reason, "登录流程启动失败，请重试。"));
    } finally {
      setSessionBusy(false);
    }
  }

  async function handleRefreshLogin() {
    if (!loginFlow) return;
    setSessionBusy(true);
    setError(null);
    try {
      const flow = await getSiteLogin(site, loginFlow.flow_id);
      setLoginFlow(flow);
      const refreshed = await listSiteSessions(site);
      setSessions(refreshed);
    } catch (reason) {
      setError(errorMessage(reason, "登录状态读取失败，请重试。"));
    } finally {
      setSessionBusy(false);
    }
  }

  function handleFilterSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void loadJobs(0);
    syncFiltersToUrl({
      site: filterSite,
      title: filterTitle,
      company: filterCompany,
      location: filterLocation,
      offset: 0,
    });
  }

  /** Toggle the inline save-view popover. */
  function toggleSaveView() {
    setSaveViewOpen((prev) => !prev);
  }

  /**
   * Persist the current filter values as a named view. The name is trimmed and
   * must be non-empty (duplicates are allowed); on success the popover closes.
   */
  function handleSaveView(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const name = viewName.trim();
    if (!name) return;
    const next: JobView[] = [
      ...views,
      {
        id: makeViewId(),
        name,
        site: filterSite,
        title: filterTitle,
        company: filterCompany,
        location: filterLocation,
      },
    ];
    setViews(next);
    persistViews(next);
    setViewName("");
    setSaveViewOpen(false);
  }

  /** Remove one saved view from storage and the UI. */
  function deleteView(id: string) {
    const next = views.filter((view) => view.id !== id);
    setViews(next);
    persistViews(next);
  }

  /**
   * Apply a saved view: mirror its filters into the form state, fetch through
   * the same path as the filter submit, sync the URL, and close the popover.
   */
  function applyView(view: JobView) {
    setFilterSite(view.site);
    setFilterTitle(view.title);
    setFilterCompany(view.company);
    setFilterLocation(view.location);
    void loadJobs(0, {
      site: view.site,
      title: view.title,
      company: view.company,
      location: view.location,
    });
    syncFiltersToUrl({
      site: view.site,
      title: view.title,
      company: view.company,
      location: view.location,
      offset: 0,
    });
    setSaveViewOpen(false);
  }

  const pagesCompleted = task ? numberFrom(task.progress?.pages_completed) : 0;
  const jobsSaved = task ? numberFrom(task.stats?.jobs_saved) : 0;
  const canPause = task ? task.status === "queued" || task.status === "running" : false;
  const canResume = task ? task.status === "paused" : false;
  const canCancel = task ? !TERMINAL.has(task.status) : false;

  const total = jobsPage?.total ?? 0;
  const currentPage = Math.floor(offset / PAGE_SIZE) + 1;
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const sessionStatusLabel =
    SESSION_STATUS_LABELS[selectedSession?.status ?? "needs_login"] ?? "未知";
  const sessionReady = selectedSession?.status === "ready";

  // Selection-derived state for the current page's select-all control.
  const pageItems = jobsPage?.items ?? [];
  const pageIds = pageItems.map((job) => job.id);
  const selectedOnPageCount = pageIds.filter((id) => selectedIds.has(id)).length;
  const allSelectedOnPage =
    pageIds.length > 0 && selectedOnPageCount === pageIds.length;
  const someSelectedOnPage =
    selectedOnPageCount > 0 && !allSelectedOnPage;
  const selectedCount = selectedIds.size;
  // Selected jobs on the current page, in list order, for the compare dialog.
  const selectedJobs = pageItems.filter((job) => selectedIds.has(job.id));

  // Reflect a partial page selection as the native tri-state on the checkbox.
  useEffect(() => {
    if (selectAllRef.current) {
      selectAllRef.current.indeterminate = someSelectedOnPage;
    }
  }, [someSelectedOnPage, allSelectedOnPage, pageIds.length]);

  /**
   * Consume a one-shot `intent` query param set by the command palette. Each
   * intent runs at most once per navigation, only after the data it depends on
   * has loaded, and never while a create/batch operation is already in flight.
   */
  useEffect(() => {
    const intent = searchParams.get("intent");
    if (!intent) return;
    if (handledIntentRef.current === intent) return;
    if (creating || batchBusy) return;

    const removeIntent = () => {
      const next = new URLSearchParams(searchParams);
      next.delete("intent");
      setSearchParams(next, { replace: true });
    };

    if (intent === "crawl") {
      // Wait for the site sessions and preferences to finish loading.
      if (!prefsLoaded || sessions === null) return;
      handledIntentRef.current = intent;
      if (sessionReady) {
        void handleCreateTask();
      } else {
        push("请先登录站点再开始爬取", "error");
        window.location.hash = "site-session";
        const card = document.getElementById("site-session");
        card?.scrollIntoView?.({ behavior: "smooth", block: "start" });
        card?.focus?.();
      }
      removeIntent();
    } else if (intent === "match") {
      // Wait for the job list to finish loading.
      if (!prefsLoaded || jobsLoading) return;
      handledIntentRef.current = intent;
      if ((jobsPage?.items.length ?? 0) > 0) {
        void handleBatchMatch();
      } else {
        push("暂无岗位可匹配", "info");
      }
      removeIntent();
    }
    // Handlers are read from this render's closure on purpose; the
    // handledIntentRef guard keeps the intent a one-shot action.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    searchParams,
    prefsLoaded,
    sessions,
    sessionReady,
    jobsLoading,
    jobsPage,
    creating,
    batchBusy,
  ]);

  /** One job entry: a desktop directory row that stacks into a compact card. */
  function renderJobEntry(job: Job, index: number, featured: boolean) {
    const report = matches[job.id];
    const indexLabel = String(index + 1).padStart(2, "0");
    const jdExcerpt =
      featured && job.jd ? job.jd.replace(/\s+/g, " ").trim() : "";
    return (
      <li key={job.id} className={featured ? "" : "border-t border-hairline"}>
        <Reveal delay={Math.min(index * 40, 240)}>
          <article
            className={`jp-dir-row group relative ${
              featured
                ? "jp-card jp-gradient-border jp-glow overflow-hidden p-5 sm:p-6"
                : "px-1 py-5 sm:px-2"
            }`}
          >
            <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:gap-8">
              <label className="flex shrink-0 items-center self-start lg:self-center">
                <input
                  type="checkbox"
                  aria-label={`选择岗位:${job.title}`}
                  data-testid={`select-job-${job.id}`}
                  checked={selectedIds.has(job.id)}
                  onChange={(event) => toggleSelect(job.id, event.target.checked)}
                  className="h-4 w-4 rounded border-hairline accent-primary"
                />
              </label>
              <div className="jp-index hidden shrink-0 lg:block" aria-hidden>
                {indexLabel}
              </div>
              <div className="min-w-0 flex-1">
                {featured ? (
                  <span className="jp-feature-chip mb-2">FEATURED / 精选</span>
                ) : null}
                <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
                  <h3 className="min-w-0 font-display text-base font-bold tracking-tight text-fg lg:text-lg">
                    {job.title}
                  </h3>
                  <span className="inline-flex shrink-0 items-center rounded-lg bg-success/10 px-2.5 py-1 text-sm font-semibold text-success ring-1 ring-inset ring-success/30">
                    {jobSalary(job)}
                  </span>
                </div>
                <p className="mt-1 text-sm text-muted">
                  {job.company}
                  {job.city ? ` · ${job.city}` : ""}
                  {job.experience_text ? ` · ${job.experience_text}` : ""}
                  {job.degree_text ? ` · ${job.degree_text}` : ""}
                </p>
                {job.tags.length > 0 ? (
                  <p className="mt-2.5 flex flex-wrap gap-1.5">
                    {job.tags.map((tag, tagIndex) => (
                      <span key={`${job.id}-tag-${tagIndex}`} className="jp-chip">
                        {tag}
                      </span>
                    ))}
                  </p>
                ) : null}
                {jdExcerpt ? (
                  <p className="jp-jd-excerpt mt-2 text-sm text-muted">{jdExcerpt}</p>
                ) : null}
              </div>
              <div className="flex flex-col gap-3 lg:w-auto lg:items-end lg:gap-4">
                {report ? (
                  <div className="flex items-center gap-3 lg:flex-col lg:items-end lg:gap-2">
                    <ScoreRing
                      score={report.score}
                      verdict={report.verdict}
                      className={
                        featured
                          ? "h-12 w-12 lg:h-[4.5rem] lg:w-[4.5rem]"
                          : "h-12 w-12 lg:h-16 lg:w-16"
                      }
                    />
                    <span
                      data-testid={`match-badge-${job.id}`}
                      className={`jp-badge ${verdictClass(report.verdict)}`}
                    >
                      <span>
                        匹配度 {report.score} · {verdictLabel(report.verdict)}
                      </span>
                    </span>
                  </div>
                ) : null}
                <div className="flex flex-wrap items-center gap-2 lg:justify-end">
                  <button
                    type="button"
                    onClick={() => setDetailJob(job)}
                    data-testid={`job-detail-${job.id}`}
                    className="jp-btn jp-btn-ghost jp-btn-sm"
                  >
                    资料
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleMatch(job)}
                    disabled={Boolean(matchBusy[job.id])}
                    className="jp-btn jp-btn-ghost jp-btn-sm"
                  >
                    {matchBusy[job.id] ? "匹配中…" : "匹配"}
                  </button>
                  <button
                    type="button"
                    onClick={() => void handlePrepareApplication(job)}
                    disabled={Boolean(prepareBusy[job.id])}
                    className="jp-btn jp-btn-primary jp-btn-sm"
                  >
                    {prepareBusy[job.id] ? "准备中…" : "准备投递"}
                  </button>
                  {report ? (
                    <button
                      type="button"
                      onClick={() => toggleDetail(job.id)}
                      className="jp-btn jp-btn-subtle jp-btn-sm"
                    >
                      详情
                    </button>
                  ) : null}
                </div>
              </div>
            </div>
            <MaterialsPanel jobId={job.id} useLlm={useLlm} />
            {report && detailJobId === job.id ? (
              <MatchDetailPanel report={report} />
            ) : null}
          </article>
        </Reveal>
      </li>
    );
  }

  return (
    <div className="jp-page">
      <header className="sticky top-3 z-40 mx-auto w-full max-w-6xl px-4 sm:px-6 lg:px-8">
        <div className="jp-card jp-island flex flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-5">
          <div className="flex min-w-0 items-center gap-2.5">
            <Link
              to="/"
              className="shrink-0 text-sm font-medium text-muted transition hover:text-primary"
            >
              ← 返回列表
            </Link>
            <span className="text-muted">|</span>
            <span className="truncate font-display text-lg font-bold tracking-tight text-fg">
              岗位池
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <NotificationBell />
            <Link to="/applications" className="jp-navlink">
              投递看板
            </Link>
            {sessions ? (
              <span className="jp-chip shrink-0">
                {siteLabel}：{sessionStatusLabel}
              </span>
            ) : null}
          </div>
        </div>
      </header>

      <main id="main-content" tabIndex={-1} className="jp-shell space-y-6 py-10 sm:space-y-8 sm:py-14">
        <section className="relative overflow-hidden">
          <span className="jp-bg-word" aria-hidden>
            JOBS
          </span>
          <Reveal>
            <div className="relative z-10">
              <p className="jp-eyebrow">JOB POOL</p>
              <h1 className="mt-3 font-display text-3xl font-bold tracking-tight text-fg sm:text-4xl lg:text-5xl">
                岗位池
              </h1>
              <p className="mt-3 max-w-xl text-sm text-muted sm:text-base">
                抓取岗位、设置偏好并查看匹配结果。
              </p>
            </div>
          </Reveal>
        </section>

        <Reveal delay={70}>
          <div className="border-y py-3" style={{ borderColor: "var(--border)" }}>
            <Marquee duration={34}>
              {CAPABILITY_RAIL.map((item) => (
                <span key={item} className="flex items-center gap-8">
                  <span className="font-display text-xs font-semibold uppercase tracking-[.2em] text-muted">
                    {item}
                  </span>
                  <span className="h-1 w-1 rounded-full" style={{ background: "rgb(var(--c-primary))" }} />
                </span>
              ))}
            </Marquee>
          </div>
        </Reveal>

        <div className="xl:grid xl:grid-cols-[minmax(0,10rem)_minmax(0,1fr)] xl:items-start xl:gap-10">
          <SectionRail />
          <div className="min-w-0 space-y-6 sm:space-y-8">
        {error ? (
          <div
            role="alert"
            className="flex flex-wrap items-center gap-3 rounded-2xl border border-danger/30 bg-danger/10 p-3.5 text-sm font-medium text-danger"
          >
            <span>{error}</span>
            {error === JOBS_LOAD_ERROR ? (
              <button
                type="button"
                onClick={() => void loadJobs(offset)}
                className="jp-btn jp-btn-ghost jp-btn-sm"
              >
                重试
              </button>
            ) : null}
          </div>
        ) : null}
        {statusMessage ? (
          <p role="status" className="text-sm font-medium text-success">
            {statusMessage}
          </p>
        ) : null}

        <Reveal delay={120}>
          <section id="site-session" className="jp-card scroll-mt-24 p-5 sm:p-6">
            <div>
              <span className="jp-label">爬取站点</span>
            <div role="group" aria-label="爬取站点" className="jp-seg">
              {SUPPORTED_SITES.map((option) => {
                const active = option.id === site;
                return (
                  <button
                    key={option.id}
                    type="button"
                    aria-pressed={active}
                    onClick={() => handleSelectSite(option.id)}
                    className={
                      active ? "jp-seg-item jp-seg-item-active" : "jp-seg-item"
                    }
                  >
                    {option.label}
                  </button>
                );
              })}
            </div>
          </div>

          <SessionStepper siteLabel={siteLabel} ready={sessionReady} />

          <div className="jp-divider" />

          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="jp-section-title">站点会话</h2>
              <p className="mt-1 text-sm text-muted">
                {siteLabel}：{sessionStatusLabel}
                {selectedSession?.last_error ? `（${selectedSession.last_error}）` : ""}
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => void handleBeginLogin()}
                disabled={sessionBusy}
                className="jp-btn jp-btn-primary jp-btn-sm"
              >
                {sessionBusy ? "处理中…" : `登录 ${siteLabel}`}
              </button>
              {loginFlow ? (
                <button
                  type="button"
                  onClick={() => void handleRefreshLogin()}
                  disabled={sessionBusy}
                  className="jp-btn jp-btn-ghost jp-btn-sm"
                >
                  刷新登录状态
                </button>
              ) : null}
            </div>
          </div>
          {loginFlow ? (
            <p className="mt-3 text-sm text-muted">
              登录流程状态：{loginFlow.state}
              {loginFlow.message ? `（${loginFlow.message}）` : ""}
            </p>
          ) : null}
          </section>
        </Reveal>

        <Reveal delay={160}>
          <section id="preferences" className="jp-card scroll-mt-24 p-5 sm:p-6">
          <h2 className="jp-section-title">搜索与偏好</h2>
          <form className="mt-5 grid gap-4 sm:grid-cols-2" onSubmit={handleSavePreferences}>
            <label className="block">
              <span className="jp-label">目标职位（逗号分隔）</span>
              <input
                aria-label="目标职位"
                type="text"
                value={targetRoles}
                onChange={(event) => setTargetRoles(event.target.value)}
                className="jp-input"
                placeholder="前端工程师, 后端工程师"
              />
            </label>
            <label className="block">
              <span className="jp-label">目标城市（逗号分隔）</span>
              <input
                aria-label="目标城市"
                type="text"
                value={cities}
                onChange={(event) => setCities(event.target.value)}
                className="jp-input"
                placeholder="上海, 北京"
              />
            </label>
            <label className="block">
              <span className="jp-label">最低薪资</span>
              <input
                aria-label="最低薪资"
                type="number"
                value={salaryMin}
                onChange={(event) => setSalaryMin(event.target.value)}
                className="jp-input"
              />
            </label>
            <label className="block">
              <span className="jp-label">最高薪资</span>
              <input
                aria-label="最高薪资"
                type="number"
                value={salaryMax}
                onChange={(event) => setSalaryMax(event.target.value)}
                className="jp-input"
              />
            </label>
            <label className="block">
              <span className="jp-label">职位类型</span>
              <input
                aria-label="职位类型"
                type="text"
                value={jobType}
                onChange={(event) => setJobType(event.target.value)}
                className="jp-input"
                placeholder="全职"
              />
            </label>
            <label className="block">
              <span className="jp-label">经验要求</span>
              <input
                aria-label="经验要求"
                type="text"
                value={experienceLevel}
                onChange={(event) => setExperienceLevel(event.target.value)}
                className="jp-input"
                placeholder="3-5年"
              />
            </label>
            <label className="block">
              <span className="jp-label">学历要求</span>
              <input
                aria-label="学历要求"
                type="text"
                value={degree}
                onChange={(event) => setDegree(event.target.value)}
                className="jp-input"
                placeholder="本科"
              />
            </label>
            <label className="block">
              <span className="jp-label">最大页数</span>
              <input
                aria-label="最大页数"
                type="number"
                min={1}
                max={100}
                value={maxPages}
                onChange={(event) => setMaxPages(event.target.value)}
                className="jp-input"
              />
            </label>
            <label className="flex items-center gap-2.5 rounded-xl border border-hairline jp-inset px-3.5 py-2.5 text-sm text-fg">
              <input
                aria-label="远程优先"
                type="checkbox"
                checked={remoteOk}
                onChange={(event) => setRemoteOk(event.target.checked)}
                className="h-4 w-4 rounded border-hairline accent-primary"
              />
              优先远程职位
            </label>
            <div className="flex flex-wrap items-end gap-3 sm:col-span-2">
              <button
                type="submit"
                disabled={savingPrefs}
                className="jp-btn jp-btn-ghost"
              >
                {savingPrefs ? "保存中…" : "保存偏好"}
              </button>
              <button
                type="button"
                onClick={() => void handleCreateTask()}
                disabled={creating}
                className="jp-btn jp-btn-primary"
              >
                <Icon name="play" size={16} />
                {creating ? "创建中…" : "开始爬取"}
              </button>
            </div>
          </form>
          </section>
        </Reveal>

        {task ? (
          <Reveal delay={200}>
          <section id="progress" className="jp-card scroll-mt-24 p-5 sm:p-6" data-testid="task-panel">
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div>
                <h2 className="jp-section-title">任务进度</h2>
                <p className="mt-1 text-sm text-muted">
                  状态：{TASK_STATUS_LABELS[task.status]}
                  {streaming ? " · 实时更新中" : ""}
                </p>
                <div className="mt-4 grid grid-cols-2 gap-3 sm:max-w-xs">
                  <div className="jp-kpi">
                    <p className="text-xs font-semibold uppercase tracking-wide text-muted">已完成页数</p>
                    <p className="jp-kpi-value mt-1.5 tabular-nums">{pagesCompleted}</p>
                  </div>
                  <div className="jp-kpi">
                    <p className="text-xs font-semibold uppercase tracking-wide text-muted">已保存岗位</p>
                    <p className="jp-kpi-value mt-1.5 tabular-nums">{jobsSaved}</p>
                  </div>
                </div>
                <p className="mt-3 text-sm text-muted">
                  已完成 {pagesCompleted} 页，已保存 {jobsSaved} 个岗位
                </p>
                {task.error_message ? (
                  <p className="mt-1 text-sm font-medium text-danger">{task.error_message}</p>
                ) : null}
              </div>
              <div className="flex flex-wrap gap-2">
                {canPause ? (
                  <button
                    type="button"
                    onClick={() => void handleTaskAction("pause")}
                    disabled={actionBusy}
                    className="jp-btn jp-btn-ghost"
                  >
                    暂停
                  </button>
                ) : null}
                {canResume ? (
                  <button
                    type="button"
                    onClick={() => void handleTaskAction("resume")}
                    disabled={actionBusy}
                    className="jp-btn jp-btn-ghost"
                  >
                    继续
                  </button>
                ) : null}
                {canCancel ? (
                  <button
                    type="button"
                    onClick={() => void handleTaskAction("cancel")}
                    disabled={actionBusy}
                    className="jp-btn jp-btn-danger"
                  >
                    取消任务
                  </button>
                ) : null}
              </div>
            </div>
          </section>
          </Reveal>
        ) : null}

        <Reveal delay={240}>
        <section id="jobs" className="scroll-mt-24">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="jp-section-title">岗位列表</h2>
            <div className="flex flex-wrap items-center gap-3">
              <label className="flex items-center gap-2 rounded-xl border border-hairline jp-inset px-3 py-2 text-sm text-fg">
                <input
                  aria-label="使用 LLM 增强"
                  type="checkbox"
                  checked={useLlm}
                  onChange={(event) => setUseLlm(event.target.checked)}
                  className="h-4 w-4 rounded border-hairline accent-primary"
                />
                使用 LLM 增强
              </label>
              <label className="flex items-center gap-2 rounded-xl border border-hairline jp-inset px-3 py-2 text-sm text-fg">
                <input
                  ref={selectAllRef}
                  aria-label="全选当前页"
                  type="checkbox"
                  checked={allSelectedOnPage}
                  onChange={(event) => toggleSelectAll(event.target.checked)}
                  disabled={pageItems.length === 0}
                  className="h-4 w-4 rounded border-hairline accent-primary"
                />
                全选当前页
              </label>
              <button
                type="button"
                onClick={() => void handleBatchMatch()}
                disabled={batchBusy || !jobsPage || jobsPage.items.length === 0}
                className="jp-btn jp-btn-ghost jp-btn-sm"
              >
                <Icon name="sparkles" size={15} />
                {batchBusy ? "批量匹配中…" : "批量匹配"}
              </button>
              {selectedCount > 0 ? (
                <button
                  type="button"
                  onClick={() => void handleBatchMatchSelected()}
                  disabled={batchSelectedBusy}
                  className="jp-btn jp-btn-ghost jp-btn-sm"
                >
                  {batchSelectedBusy ? "匹配中…" : `匹配所选（${selectedCount}）`}
                </button>
              ) : null}
              {selectedCount > 0 ? (
                <button
                  type="button"
                  onClick={handleOpenCompare}
                  disabled={selectedCount < 2 || selectedCount > 4}
                  title={
                    selectedCount < 2
                      ? "至少选择 2 个岗位"
                      : selectedCount > 4
                        ? "最多对比 4 个岗位"
                        : undefined
                  }
                  className="jp-btn jp-btn-subtle jp-btn-sm"
                >
                  对比所选（{selectedCount}）
                </button>
              ) : null}
              {selectedCount > 0 ? (
                <span
                  data-testid="selected-count"
                  className="text-sm font-medium text-primary"
                >
                  已选 {selectedCount} 个
                </span>
              ) : null}
              <span className="text-sm font-medium text-muted">共 {total} 个岗位</span>
              <ExportControls kind="jobs" label="导出岗位" />
              <ExportControls kind="matches" label="导出匹配" />
              <button
                type="button"
                data-testid="export-match-report"
                onClick={() => void handleExportMatchReport()}
                disabled={reportExportBusy}
                className="jp-btn jp-btn-ghost jp-btn-sm"
              >
                {reportExportBusy ? "导出中…" : "导出匹配报告"}
              </button>
            </div>
          </div>

          <form className="mt-4 grid gap-4 sm:grid-cols-5" onSubmit={handleFilterSubmit}>
            <select
              aria-label="岗位站点"
              value={filterSite}
              onChange={(event) => {
                const nextSite = event.target.value;
                setFilterSite(nextSite);
                syncFiltersToUrl({
                  site: nextSite,
                  title: filterTitle,
                  company: filterCompany,
                  location: filterLocation,
                  offset,
                });
              }}
              className="jp-input"
            >
              <option value="">全部站点</option>
              {SUPPORTED_SITES.map((option) => (
                <option key={option.id} value={option.id}>
                  {option.label}
                </option>
              ))}
            </select>
            <input
              aria-label="岗位关键词"
              type="text"
              value={filterTitle}
              onChange={(event) => setFilterTitle(event.target.value)}
              className="jp-input"
              placeholder="职位"
            />
            <input
              aria-label="公司"
              type="text"
              value={filterCompany}
              onChange={(event) => setFilterCompany(event.target.value)}
              className="jp-input"
              placeholder="公司"
            />
            <input
              aria-label="城市"
              type="text"
              value={filterLocation}
              onChange={(event) => setFilterLocation(event.target.value)}
              className="jp-input"
              placeholder="城市"
            />
            <button type="submit" className="jp-btn jp-btn-ghost">
              筛选
            </button>
          </form>

          <div className="mt-3 flex flex-wrap items-center gap-2">
            <span className="text-xs font-semibold uppercase tracking-wide text-muted">
              保存视图
            </span>
            <div ref={viewPopoverRef} className="relative">
              <button
                ref={viewToggleRef}
                type="button"
                aria-expanded={saveViewOpen}
                aria-haspopup="dialog"
                onClick={toggleSaveView}
                className="jp-btn jp-btn-ghost jp-btn-sm"
              >
                保存当前视图
              </button>
              {saveViewOpen ? (
                <form
                  role="dialog"
                  aria-label="保存视图"
                  onSubmit={handleSaveView}
                  className="jp-card absolute left-0 z-50 mt-2 w-72 max-w-[calc(100vw-2rem)] space-y-3 p-3"
                >
                  <label className="block">
                    <span className="jp-label">视图名称</span>
                    <input
                      aria-label="视图名称"
                      type="text"
                      maxLength={JOB_VIEW_NAME_MAX}
                      required
                      value={viewName}
                      onChange={(event) => setViewName(event.target.value)}
                      className="jp-input"
                      placeholder="例如：上海前端"
                    />
                  </label>
                  <div className="flex justify-end gap-2">
                    <button type="submit" className="jp-btn jp-btn-primary jp-btn-sm">
                      保存
                    </button>
                    <button
                      type="button"
                      onClick={() => setSaveViewOpen(false)}
                      className="jp-btn jp-btn-ghost jp-btn-sm"
                    >
                      取消
                    </button>
                  </div>
                </form>
              ) : null}
            </div>
            {views.length > 0 ? (
              <ul
                className="flex min-w-0 flex-wrap items-center gap-2"
                aria-label="已保存视图"
              >
                {views.map((view) => (
                  <li key={view.id} className="jp-chip max-w-full">
                    <button
                      type="button"
                      onClick={() => applyView(view)}
                      className="max-w-[10rem] truncate text-left"
                      title={view.name}
                    >
                      {view.name}
                    </button>
                    <button
                      type="button"
                      aria-label={`删除视图:${view.name}`}
                      onClick={() => deleteView(view.id)}
                      className="ml-1 shrink-0 text-muted transition hover:text-danger"
                    >
                      ×
                    </button>
                  </li>
                ))}
              </ul>
            ) : null}
          </div>

          {jobsLoading ? (
            <div className="mt-6 space-y-3" aria-busy="true" aria-label="岗位加载中">
              {[0, 1, 2].map((key) => (
                <Skeleton key={key} className="h-24 w-full" />
              ))}
            </div>
          ) : !jobsPage || jobsPage.items.length === 0 ? (
            <div className="jp-empty mt-5">
              <p>还没有岗位，创建爬取任务后即可在此查看。</p>
              <button
                type="button"
                onClick={() => {
                  window.location.hash = "site-session";
                }}
                className="jp-btn jp-btn-ghost jp-btn-sm mt-3"
              >
                去登录站点
              </button>
            </div>
          ) : (
            <ul className="mt-6">
              {jobsPage.items.map((job, index) =>
                renderJobEntry(job, index, index === 0),
              )}
            </ul>
          )}

          <div className="mt-5 flex items-center justify-between text-sm text-muted">
            <button
              type="button"
              onClick={() => goToOffset(Math.max(0, offset - PAGE_SIZE))}
              disabled={offset <= 0}
              className="jp-btn jp-btn-ghost jp-btn-sm"
            >
              上一页
            </button>
            <span className="font-medium">
              第 {currentPage} / {totalPages} 页
            </span>
            <button
              type="button"
              onClick={() => goToOffset(offset + PAGE_SIZE)}
              disabled={offset + PAGE_SIZE >= total}
              className="jp-btn jp-btn-ghost jp-btn-sm"
            >
              下一页
            </button>
          </div>
        </section>
        </Reveal>
          </div>
        </div>
      </main>

      {compareOpen && selectedJobs.length >= 2 ? (
        <JobCompareDialog
          jobs={selectedJobs}
          reports={matches}
          onClose={() => setCompareOpen(false)}
        />
      ) : null}

      {detailJob ? (
        <JobDetailDialog job={detailJob} onClose={() => setDetailJob(null)} />
      ) : null}
    </div>
  );
}
