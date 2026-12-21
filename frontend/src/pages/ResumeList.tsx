import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import api from "../api/client";
import { useAuth } from "../auth/AuthContext";
import { Brand } from "../components/Brand";
import type { Resume, ResumeListItem, ResumeParseResult } from "../types/resume";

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

  useEffect(() => {
    let cancelled = false;
    api
      .get<ResumeListItem[]>("/resumes")
      .then(({ data }) => {
        if (!cancelled) {
          setItems(data);
          setLoading(false);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setError("简历列表加载失败，请刷新重试。");
          setLoading(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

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

  return (
    <div className="jp-page">
      <header className="jp-topbar">
        <div className="jp-shell jp-topbar-inner flex-wrap">
          <Link to="/" className="flex items-center">
            <Brand />
          </Link>
          <div className="flex flex-wrap items-center justify-end gap-1.5">
            <span className="jp-chip mr-1 hidden sm:inline-flex">{user?.email}</span>
            <Link to="/jobs" className="jp-navlink">
              岗位池
            </Link>
            <Link to="/applications" className="jp-navlink">
              投递看板
            </Link>
            <Link to="/settings" className="jp-navlink">
              LLM 设置
            </Link>
            <button type="button" onClick={logout} className="jp-btn jp-btn-ghost jp-btn-sm ml-1">
              退出登录
            </button>
          </div>
        </div>
      </header>

      <main className="jp-shell py-10 sm:py-12">
        <div className="flex animate-rise flex-wrap items-end justify-between gap-4">
          <div>
            <p className="jp-eyebrow">RESUME LIBRARY</p>
            <h1 className="mt-2 font-display text-3xl font-bold tracking-tight text-white sm:text-4xl">
              我的简历
            </h1>
            <p className="mt-2 text-sm text-slate-400">管理并编辑你的简历文档。</p>
          </div>
          <button
            type="button"
            onClick={handleCreate}
            disabled={creating}
            className="jp-btn jp-btn-primary"
          >
            {creating ? "新建中…" : "新建简历"}
          </button>
        </div>

        <section className="jp-card mt-8 animate-rise p-5 sm:p-6">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div>
              <h2 className="font-display text-lg font-bold tracking-tight text-white">
                上传简历解析
              </h2>
              <p className="mt-1 text-sm text-slate-400">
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
                  className="block max-w-full cursor-pointer text-sm text-slate-300 file:mr-3 file:rounded-xl file:border-0 file:bg-white/10 file:px-3.5 file:py-2 file:text-sm file:font-semibold file:text-cyan-200 hover:file:bg-white/[0.15]"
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
                <label
                  htmlFor="import-resume-name"
                  className="block text-sm font-medium text-slate-200"
                >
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
              <div className="rounded-2xl border border-white/10 bg-white/5 p-4 text-sm text-slate-200">
                <h3 className="font-display text-sm font-bold text-white">识别结果预览</h3>
                <dl className="mt-2 grid gap-x-6 gap-y-1 sm:grid-cols-2">
                  <div><dt className="inline text-slate-400">姓名：</dt><dd className="inline">{preview.data.basics.name || "未识别"}</dd></div>
                  <div><dt className="inline text-slate-400">求职意向：</dt><dd className="inline">{preview.data.basics.headline || "未识别"}</dd></div>
                  <div><dt className="inline text-slate-400">邮箱：</dt><dd className="inline">{preview.data.basics.email || "未识别"}</dd></div>
                  <div><dt className="inline text-slate-400">电话：</dt><dd className="inline">{preview.data.basics.phone || "未识别"}</dd></div>
                  <div><dt className="inline text-slate-400">所在地：</dt><dd className="inline">{preview.data.basics.location || "未识别"}</dd></div>
                </dl>
                <p className="mt-3 text-slate-300">{preview.data.summary || "未识别个人简介"}</p>
                <ul className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-slate-300">
                  <li>工作经历：{preview.data.work.length}</li>
                  <li>教育经历：{preview.data.education.length}</li>
                  <li>项目：{preview.data.projects.length}</li>
                  <li>技能：{preview.data.skills.length}</li>
                  <li>奖项：{preview.data.awards.length}</li>
                  <li>语言：{preview.data.languages.length}</li>
                </ul>
              </div>
              {preview.warnings.length > 0 ? (
                <div className="rounded-2xl border border-amber-400/30 bg-amber-400/10 p-3 text-sm text-amber-200">
                  <p className="font-medium">解析提示（不影响创建）</p>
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

        {error ? (
          <p role="alert" className="mt-4 text-sm font-medium text-rose">
            {error}
          </p>
        ) : null}

        {loading ? (
          <p className="mt-6 text-sm text-slate-400">加载中…</p>
        ) : items === null ? null : items.length === 0 ? (
          <div className="jp-empty mt-6">
            还没有简历，点击“新建简历”开始创建。
          </div>
        ) : (
          <ul className="mt-6 grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
            {items.map((item) => (
              <li key={item.id} className="animate-rise">
                <Link
                  to={`/resumes/${item.id}`}
                  className="jp-card jp-card-hover group flex h-full flex-col justify-between gap-5 p-5"
                >
                  <div className="flex items-start justify-between gap-3">
                    <p className="min-w-0 truncate font-display text-base font-bold tracking-tight text-white">
                      {item.name}
                    </p>
                    <span className="jp-chip shrink-0">{templateLabel(item.template_id)}</span>
                  </div>
                  <div className="flex items-center justify-between gap-3">
                    <span className="text-xs text-slate-400">
                      最近更新：{formatUpdatedAt(item.updated_at)}
                    </span>
                    <span className="grid h-8 w-8 place-items-center rounded-full border border-white/10 text-slate-400 transition group-hover:border-cyan-400/40 group-hover:text-cyan-300">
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
                  </div>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </main>
    </div>
  );
}
