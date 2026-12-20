import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import api from "../api/client";
import { useAuth } from "../auth/AuthContext";
import type { Resume, ResumeListItem, ResumeParseResult } from "../types/resume";

function formatUpdatedAt(value: string): string {
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) {
    return "未知时间";
  }
  return parsed.toLocaleString("zh-CN", { hour12: false });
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
    <div className="min-h-screen bg-slate-100">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-5xl items-center justify-between px-6 py-4">
          <span className="text-lg font-semibold text-slate-900">JobPilot</span>
          <div className="flex items-center gap-4 text-sm text-slate-600">
            <span>{user?.email}</span>
            <Link
              to="/jobs"
              className="rounded-md border border-slate-300 px-3 py-1.5 text-slate-700 hover:bg-slate-50"
            >
              岗位池
            </Link>
            <Link
              to="/applications"
              className="rounded-md border border-slate-300 px-3 py-1.5 text-slate-700 hover:bg-slate-50"
            >
              投递看板
            </Link>
            <Link
              to="/settings"
              className="rounded-md border border-slate-300 px-3 py-1.5 text-slate-700 hover:bg-slate-50"
            >
              LLM 设置
            </Link>
            <button
              type="button"
              onClick={logout}
              className="rounded-md border border-slate-300 px-3 py-1.5 text-slate-700 hover:bg-slate-50"
            >
              退出登录
            </button>
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-5xl px-6 py-10">
        <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-xl font-semibold text-slate-900">我的简历</h1>
            <p className="mt-1 text-sm text-slate-500">管理并编辑你的简历文档。</p>
          </div>
          <button
            type="button"
            onClick={handleCreate}
            disabled={creating}
            className="rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-700 disabled:opacity-60"
          >
            {creating ? "新建中…" : "新建简历"}
          </button>
        </div>

        <section className="mb-6 rounded-xl border border-slate-200 bg-white p-5">
          <h2 className="font-medium text-slate-900">上传简历解析</h2>
          <p className="mt-1 text-sm text-slate-500">
            支持 PDF、DOCX、MD、TXT，文件最大 10 MiB。
          </p>
          {!preview ? (
            <div className="mt-4 flex flex-wrap items-center gap-3">
              <input
                aria-label="选择简历文件"
                type="file"
                accept=".pdf,.docx,.md,.txt"
                disabled={parsing}
                onChange={(event) => {
                  setSelectedFile(event.target.files?.[0] ?? null);
                  setError(null);
                }}
                className="block max-w-full text-sm text-slate-600 file:mr-3 file:rounded-md file:border-0 file:bg-slate-100 file:px-3 file:py-2 file:text-sm file:font-medium file:text-slate-700 hover:file:bg-slate-200"
              />
              <button
                type="button"
                onClick={handleParse}
                disabled={!selectedFile || parsing}
                className="rounded-md bg-indigo-700 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-600 disabled:opacity-60"
              >
                {parsing ? "解析中…" : "开始解析"}
              </button>
            </div>
          ) : (
            <div className="mt-4 space-y-4">
              <div>
                <label htmlFor="import-resume-name" className="block text-sm font-medium text-slate-700">
                  建议简历名称
                </label>
                <input
                  id="import-resume-name"
                  aria-label="简历名称"
                  placeholder="简历名称"
                  value={proposedName}
                  onChange={(event) => setProposedName(event.target.value)}
                  className="mt-1 w-full max-w-md rounded-md border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
              <div className="rounded-lg bg-slate-50 p-4 text-sm text-slate-700">
                <h3 className="font-medium text-slate-900">识别结果预览</h3>
                <dl className="mt-2 grid gap-x-6 gap-y-1 sm:grid-cols-2">
                  <div><dt className="inline text-slate-500">姓名：</dt><dd className="inline">{preview.data.basics.name || "未识别"}</dd></div>
                  <div><dt className="inline text-slate-500">求职意向：</dt><dd className="inline">{preview.data.basics.headline || "未识别"}</dd></div>
                  <div><dt className="inline text-slate-500">邮箱：</dt><dd className="inline">{preview.data.basics.email || "未识别"}</dd></div>
                  <div><dt className="inline text-slate-500">电话：</dt><dd className="inline">{preview.data.basics.phone || "未识别"}</dd></div>
                  <div><dt className="inline text-slate-500">所在地：</dt><dd className="inline">{preview.data.basics.location || "未识别"}</dd></div>
                </dl>
                <p className="mt-3 text-slate-600">{preview.data.summary || "未识别个人简介"}</p>
                <ul className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-slate-600">
                  <li>工作经历：{preview.data.work.length}</li>
                  <li>教育经历：{preview.data.education.length}</li>
                  <li>项目：{preview.data.projects.length}</li>
                  <li>技能：{preview.data.skills.length}</li>
                  <li>奖项：{preview.data.awards.length}</li>
                  <li>语言：{preview.data.languages.length}</li>
                </ul>
              </div>
              {preview.warnings.length > 0 ? (
                <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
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
                  className="rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-700 disabled:opacity-60"
                >
                  {creating ? "创建中…" : "确认创建"}
                </button>
                <button
                  type="button"
                  onClick={handleCancelImport}
                  disabled={creating}
                  className="rounded-md border border-slate-300 px-4 py-2 text-sm text-slate-700 hover:bg-slate-50 disabled:opacity-60"
                >
                  取消
                </button>
              </div>
            </div>
          )}
        </section>

        {error ? (
          <p role="alert" className="mb-4 text-sm text-red-600">
            {error}
          </p>
        ) : null}

        {loading ? (
          <p className="text-sm text-slate-500">加载中…</p>
        ) : items === null ? null : items.length === 0 ? (
          <div className="rounded-xl border border-dashed border-slate-300 bg-white p-10 text-center text-sm text-slate-500">
            还没有简历，点击“新建简历”开始创建。
          </div>
        ) : (
          <ul className="space-y-3">
            {items.map((item) => (
              <li key={item.id}>
                <Link
                  to={`/resumes/${item.id}`}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white px-5 py-4 hover:border-slate-400"
                >
                  <span className="font-medium text-slate-900">{item.name}</span>
                  <span className="text-xs text-slate-500">
                    最近更新：{formatUpdatedAt(item.updated_at)}
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </main>
    </div>
  );
}
