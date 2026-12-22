import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import api from "../api/client";
import { useAuth } from "../auth/AuthContext";
import { Brand } from "../components/Brand";
import NotificationBell from "../components/NotificationBell";
import WorkspaceOverview from "../components/WorkspaceOverview";
import Marquee from "../fx/Marquee";
import Reveal from "../fx/Reveal";
import Icon from "../ui/Icon";
import Skeleton from "../ui/Skeleton";
import type { Resume, ResumeData, ResumeListItem, ResumeParseResult } from "../types/resume";

function formatUpdatedAt(value: string): string {
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) {
    return "未知时间";
  }
  return parsed.toLocaleString("zh-CN", { hour12: false });
}

/** Friendly labels for the template ids returned by the API. */
const TEMPLATE_LABELS: Record<string, string> = {
  "ats-single": "ATS 单栏",
  "modern-two": "现代双栏",
};

function templateLabel(id: string): string {
  return TEMPLATE_LABELS[id] ?? id;
}

/** Real capability labels reused as a thin editorial marquee rail. */
const CAPABILITY_RAIL = ["简历解析", "岗位抓取", "智能匹配", "定制素材", "投递看板"];

/** One completeness dimension of a parsed resume, weighted evenly. */
interface QualityField {
  key: string;
  label: string;
  isPresent: (data: ResumeData) => boolean;
}

const QUALITY_FIELDS: QualityField[] = [
  { key: "name", label: "姓名", isPresent: (d) => Boolean(d.basics?.name?.trim()) },
  { key: "headline", label: "求职意向", isPresent: (d) => Boolean(d.basics?.headline?.trim()) },
  { key: "email", label: "邮箱", isPresent: (d) => Boolean(d.basics?.email?.trim()) },
  { key: "phone", label: "电话", isPresent: (d) => Boolean(d.basics?.phone?.trim()) },
  { key: "location", label: "所在地", isPresent: (d) => Boolean(d.basics?.location?.trim()) },
  { key: "summary", label: "个人简介", isPresent: (d) => Boolean(d.summary?.trim()) },
  { key: "work", label: "工作经历", isPresent: (d) => (d.work?.length ?? 0) > 0 },
  { key: "education", label: "教育经历", isPresent: (d) => (d.education?.length ?? 0) > 0 },
  { key: "skills", label: "技能", isPresent: (d) => (d.skills?.length ?? 0) > 0 },
];

interface QualityResult {
  score: number;
  missing: QualityField[];
}

/** 0–100 completeness score across the evenly weighted fields above. */
export function computeParseQuality(data: ResumeData): QualityResult {
  const missing = QUALITY_FIELDS.filter((field) => !field.isPresent(data));
  const present = QUALITY_FIELDS.length - missing.length;
  const score = Math.round((present / QUALITY_FIELDS.length) * 100);
  return { score, missing };
}

type QualityTone = "success" | "warning" | "danger";

function qualityTone(score: number): QualityTone {
  if (score >= 80) return "success";
  if (score >= 50) return "warning";
  return "danger";
}

const QUALITY_TONE_STYLES: Record<QualityTone, { text: string; bar: string }> = {
  success: { text: "text-success", bar: "bg-success" },
  warning: { text: "text-warning", bar: "bg-warning" },
  danger: { text: "text-danger", bar: "bg-danger" },
};

/** Parse quality badge: score, semantic progress bar, and missing-field chips. */
function ParseQualityPanel({ data }: { data: ResumeData }) {
  const { score, missing } = computeParseQuality(data);
  const tone = QUALITY_TONE_STYLES[qualityTone(score)];
  return (
    <div className="rounded-2xl border border-hairline jp-inset p-4" data-testid="parse-quality">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-xs font-semibold uppercase tracking-[.12em] text-muted">解析质量</span>
        <span className={`text-sm font-bold ${tone.text}`}>
          <span data-testid="parse-quality-score">{score}</span> 分
        </span>
      </div>
      <div
        className="mt-2 h-2 w-full overflow-hidden rounded-full bg-hairline"
        role="progressbar"
        aria-label="解析质量"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={score}
      >
        <div
          data-testid="parse-quality-fill"
          className={`h-full rounded-full transition-all ${tone.bar}`}
          style={{ width: `${score}%` }}
        />
      </div>
      {missing.length > 0 ? (
        <div className="mt-3 flex flex-wrap items-center gap-1.5" data-testid="parse-quality-missing">
          <span className="text-xs text-muted">缺失字段：</span>
          {missing.map((field) => (
            <span key={field.key} className="jp-chip text-xs">{field.label}</span>
          ))}
        </div>
      ) : null}
    </div>
  );
}

export default function ResumeList() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();

  const [items, setItems] = useState<ResumeListItem[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [parsing, setParsing] = useState(false);
  const [preview, setPreview] = useState<ResumeParseResult | null>(null);
  const [proposedName, setProposedName] = useState("");

  function getRequestErrorMessage(reason: unknown, fallback: string): string {
    if (
      typeof reason === "object" &&
      reason !== null &&
      "response" in reason &&
      typeof reason.response === "object" &&
      reason.response !== null &&
      "data" in reason.response &&
      typeof reason.response.data === "object" &&
      reason.response.data !== null &&
      "detail" in reason.response.data &&
      typeof reason.response.data.detail === "string"
    ) {
      return reason.response.data.detail;
    }
    return fallback;
  }

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const { data } = await api.get<ResumeListItem[]>("/resumes");
      setItems(data);
      setError(null);
    } catch {
      setError("简历列表加载失败，请刷新重试。");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function handleCreate() {
    setCreating(true);
    setError(null);
    try {
      const { data } = await api.post<Resume>("/resumes", {});
      navigate(`/resumes/${data.id}`);
    } catch {
      setError("新建简历失败，请重试。");
      setCreating(false);
    }
  }

  async function handleParse() {
    if (!selectedFile) return;
    setParsing(true);
    setError(null);
    const formData = new FormData();
    formData.append("file", selectedFile);
    try {
      const { data } = await api.post<ResumeParseResult>(
        "/resume-parser/parse",
        formData,
        { headers: { "Content-Type": "multipart/form-data" } },
      );
      setPreview(data);
      setProposedName(data.name);
    } catch (reason) {
      setError(getRequestErrorMessage(reason, "简历解析失败，请检查文件后重试。"));
    } finally {
      setParsing(false);
    }
  }

  async function handleConfirmImport() {
    if (!preview || !proposedName.trim()) return;
    setCreating(true);
    setError(null);
    try {
      const { data } = await api.post<Resume>("/resumes", {
        name: proposedName.trim(),
        data: preview.data,
      });
      navigate(`/resumes/${data.id}`);
    } catch {
      setError("创建简历失败，请重试。");
      setCreating(false);
    }
  }

  function handleCancelImport() {
    setPreview(null);
    setSelectedFile(null);
    setProposedName("");
    setError(null);
  }

  /** Keep the preview data as the source of truth so the import sends edits. */
  function updateBasics(field: keyof ResumeData["basics"], value: string) {
    setPreview((prev) =>
      prev
        ? { ...prev, data: { ...prev.data, basics: { ...prev.data.basics, [field]: value } } }
        : prev,
    );
  }

  function updateSummary(value: string) {
    setPreview((prev) => (prev ? { ...prev, data: { ...prev.data, summary: value } } : prev));
  }

  return (
    <div className="jp-page">
      <header className="sticky top-3 z-40 mx-auto w-full max-w-6xl px-4 sm:px-6 lg:px-8">
        <div className="jp-card jp-island flex flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-5">
          <Link to="/" className="flex items-center">
            <Brand />
          </Link>
          <div className="flex flex-wrap items-center justify-end gap-1.5">
            <span className="jp-chip mr-1 hidden sm:inline-flex">{user?.email}</span>
            <NotificationBell />
            <Link to="/jobs" className="jp-navlink">
              <Icon name="jobs" size={15} className="mr-1.5" />
              岗位池
            </Link>
            <Link to="/applications" className="jp-navlink">
              <Icon name="board" size={15} className="mr-1.5" />
              投递看板
            </Link>
            <Link to="/settings" className="jp-navlink">
              <Icon name="settings" size={15} className="mr-1.5" />
              LLM 设置
            </Link>
            <button type="button" onClick={logout} className="jp-btn jp-btn-ghost jp-btn-sm ml-1">
              <Icon name="logout" size={14} />
              退出登录
            </button>
          </div>
        </div>
      </header>

      <main id="main-content" tabIndex={-1} className="jp-shell space-y-6 py-10 sm:space-y-8 sm:py-14">
        <section className="relative overflow-hidden">
          <span className="jp-bg-word" aria-hidden>
            RESUMES
          </span>
          <Reveal>
            <div className="relative z-10 flex flex-wrap items-end justify-between gap-4">
              <div>
                <p className="jp-eyebrow">RESUME LIBRARY</p>
                <h1 className="mt-3 font-display text-3xl font-bold tracking-tight text-fg sm:text-4xl lg:text-5xl">
                  我的简历
                </h1>
                <p className="mt-3 max-w-xl text-sm text-muted sm:text-base">
                  管理并编辑你的简历文档。
                </p>
              </div>
              <button
                type="button"
                onClick={handleCreate}
                disabled={creating}
                className="jp-btn jp-btn-primary"
              >
                <Icon name="plus" size={16} />
                {creating ? "新建中…" : "新建简历"}
              </button>
            </div>
          </Reveal>
        </section>

        <Reveal delay={80}>
          <div className="relative z-10 border-y py-3" style={{ borderColor: "var(--border)" }}>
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

        <Reveal delay={110}>
          <WorkspaceOverview
            resumeCount={items?.length ?? null}
            onCreateResume={handleCreate}
          />
        </Reveal>

        <Reveal delay={140}>
          <section className="jp-card p-5 sm:p-6">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div>
                <h2 className="jp-section-title">
                  上传简历解析
                </h2>
                <p className="mt-1 text-sm text-muted">
                  支持 PDF、DOCX、MD、TXT，文件最大 10 MiB。
                </p>
              </div>
              <span className="jp-chip">自动结构化</span>
            </div>

            {!preview ? (
              <div className="mt-4 jp-dropzone">
                <div className="flex flex-wrap items-center gap-3">
                  <input
                    aria-label="选择简历文件"
                    type="file"
                    accept=".pdf,.docx,.md,.txt"
                    disabled={parsing}
                    onChange={(event) => {
                      setSelectedFile(event.target.files?.[0] ?? null);
                      setError(null);
                    }}
                    className="block max-w-full cursor-pointer text-sm text-muted file:mr-3 file:rounded-xl file:border-0 file:bg-surface file:px-3.5 file:py-2 file:text-sm file:font-semibold file:text-primary hover:file:opacity-80"
                  />
                  <button
                    type="button"
                    onClick={handleParse}
                    disabled={!selectedFile || parsing}
                    className="jp-btn jp-btn-primary jp-btn-sm"
                  >
                    {parsing ? "解析中…" : "开始解析"}
                  </button>
                </div>
              </div>
            ) : (
              <div className="mt-4 space-y-4">
                <div>
                  <label htmlFor="import-resume-name" className="jp-label">
                    建议简历名称
                  </label>
                  <input
                    id="import-resume-name"
                    aria-label="简历名称"
                    placeholder="简历名称"
                    value={proposedName}
                    onChange={(event) => setProposedName(event.target.value)}
                    className="jp-input mt-1 max-w-md"
                  />
                </div>
                <ParseQualityPanel data={preview.data} />
                <div className="rounded-2xl border border-hairline jp-inset p-4 text-sm text-fg">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h3 className="font-display text-sm font-bold text-fg">识别结果预览</h3>
                    <span className="text-xs text-muted">导入前可直接修改关键字段</span>
                  </div>
                  <div className="mt-3 grid gap-3 sm:grid-cols-2">
                    <div>
                      <label htmlFor="import-basics-name" className="jp-label">姓名</label>
                      <input
                        id="import-basics-name"
                        placeholder="姓名"
                        className="jp-input"
                        value={preview.data.basics?.name ?? ""}
                        onChange={(event) => updateBasics("name", event.target.value)}
                      />
                    </div>
                    <div>
                      <label htmlFor="import-basics-headline" className="jp-label">求职意向</label>
                      <input
                        id="import-basics-headline"
                        placeholder="求职意向"
                        className="jp-input"
                        value={preview.data.basics?.headline ?? ""}
                        onChange={(event) => updateBasics("headline", event.target.value)}
                      />
                    </div>
                    <div>
                      <label htmlFor="import-basics-email" className="jp-label">邮箱</label>
                      <input
                        id="import-basics-email"
                        placeholder="邮箱"
                        className="jp-input"
                        value={preview.data.basics?.email ?? ""}
                        onChange={(event) => updateBasics("email", event.target.value)}
                      />
                    </div>
                    <div>
                      <label htmlFor="import-basics-phone" className="jp-label">电话</label>
                      <input
                        id="import-basics-phone"
                        placeholder="电话"
                        className="jp-input"
                        value={preview.data.basics?.phone ?? ""}
                        onChange={(event) => updateBasics("phone", event.target.value)}
                      />
                    </div>
                    <div>
                      <label htmlFor="import-basics-location" className="jp-label">所在地</label>
                      <input
                        id="import-basics-location"
                        placeholder="所在地"
                        className="jp-input"
                        value={preview.data.basics?.location ?? ""}
                        onChange={(event) => updateBasics("location", event.target.value)}
                      />
                    </div>
                    <div className="sm:col-span-2">
                      <label htmlFor="import-basics-summary" className="jp-label">个人简介</label>
                      <textarea
                        id="import-basics-summary"
                        placeholder="个人简介"
                        rows={3}
                        className="jp-textarea"
                        value={preview.data.summary ?? ""}
                        onChange={(event) => updateSummary(event.target.value)}
                      />
                    </div>
                  </div>
                  <ul className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-muted">
                    <li>工作经历：{preview.data.work.length}</li>
                    <li>教育经历：{preview.data.education.length}</li>
                    <li>项目：{preview.data.projects.length}</li>
                    <li>技能：{preview.data.skills.length}</li>
                    <li>奖项：{preview.data.awards.length}</li>
                    <li>语言：{preview.data.languages.length}</li>
                  </ul>
                </div>
                {preview.warnings.length > 0 ? (
                  <div className="rounded-2xl border border-warning/30 bg-warning/10 p-3 text-sm text-warning">
                    <p className="font-medium">解析提示（{preview.warnings.length} 条提示，不影响创建）</p>
                    <ul className="mt-1 list-disc pl-5">
                      {preview.warnings.map((warning, index) => <li key={`${warning}-${index}`}>{warning}</li>)}
                    </ul>
                  </div>
                ) : null}
                <div className="flex gap-3">
                  <button
                    type="button"
                    onClick={handleConfirmImport}
                    disabled={creating || !proposedName.trim()}
                    className="jp-btn jp-btn-primary"
                  >
                    {creating ? "创建中…" : "确认创建"}
                  </button>
                  <button
                    type="button"
                    onClick={handleCancelImport}
                    disabled={creating}
                    className="jp-btn jp-btn-ghost"
                  >
                    取消
                  </button>
                </div>
              </div>
            )}
          </section>
        </Reveal>

        {error ? (
          <div
            role="alert"
            className="flex flex-wrap items-center gap-3 text-sm font-medium text-danger"
          >
            <span>{error}</span>
            {items === null ? (
              <button
                type="button"
                onClick={() => void load()}
                className="jp-btn jp-btn-ghost jp-btn-sm"
              >
                重试
              </button>
            ) : null}
          </div>
        ) : null}

        {loading ? (
          <div className="space-y-2" aria-busy="true" aria-label="简历加载中">
            {[0, 1].map((key) => (
              <Skeleton key={key} className="h-20 w-full" />
            ))}
          </div>
        ) : items === null ? null : items.length === 0 ? (
          <div className="jp-empty">
            还没有简历，点击“新建简历”开始创建。
          </div>
        ) : (
          <ul>
            {items.map((item, index) => (
              <li key={item.id} className="border-t border-hairline first:border-t-0">
                <Reveal delay={Math.min(index * 40, 240)}>
                  <Link
                    to={`/resumes/${item.id}`}
                    className="jp-dir-row group flex items-center gap-3 px-1 py-4 sm:gap-6 sm:px-2"
                  >
                    <span className="jp-index hidden shrink-0 sm:block" aria-hidden>
                      {String(index + 1).padStart(2, "0")}
                    </span>
                    <div className="min-w-0 flex-1">
                      <p className="min-w-0 truncate font-display text-base font-bold tracking-tight text-fg">
                        {item.name}
                      </p>
                      <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted sm:hidden">
                        <span className="jp-chip">{templateLabel(item.template_id)}</span>
                        <span>最近更新：{formatUpdatedAt(item.updated_at)}</span>
                      </div>
                    </div>
                    <span className="jp-chip hidden shrink-0 sm:inline-flex">
                      {templateLabel(item.template_id)}
                    </span>
                    <span className="hidden shrink-0 text-xs text-muted sm:block">
                      最近更新：{formatUpdatedAt(item.updated_at)}
                    </span>
                    <span className="ml-auto grid h-9 w-9 shrink-0 place-items-center rounded-full border border-hairline text-muted transition group-hover:border-primary/40 group-hover:text-primary">
                      <svg
                        viewBox="0 0 24 24"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth={1.9}
                        strokeLinecap="round"
                        strokeLinejoin="round"
                        className="h-4 w-4"
                        aria-hidden="true"
                      >
                        <path d="M5 12h14M13 6l6 6-6 6" />
                      </svg>
                    </span>
                  </Link>
                </Reveal>
              </li>
            ))}
          </ul>
        )}
      </main>
    </div>
  );
}
