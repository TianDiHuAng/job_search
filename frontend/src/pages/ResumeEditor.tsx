import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";

import api, { downloadResume, type ResumeExportFormat } from "../api/client";
import { Brand } from "../components/Brand";
import NotificationBell from "../components/NotificationBell";
import Reveal from "../fx/Reveal";
import ResumeForm from "../editor/ResumeForm";
import {
  useDebouncedAutosave,
  type AutosaveStatus,
} from "../editor/useDebouncedAutosave";
import { renderTemplate } from "../templates";
import type { Resume, ResumeData } from "../types/resume";

const STATUS_LABEL: Record<AutosaveStatus, string> = {
  idle: "已同步",
  pending: "编辑中…",
  saving: "保存中…",
  saved: "已保存",
  error: "保存失败，编辑后将重试",
  conflict: "内容已更新，请刷新",
};

function statusClassName(status: AutosaveStatus): string {
  if (status === "conflict" || status === "error") {
    return "text-warning";
  }
  if (status === "saved") {
    return "text-success";
  }
  return "text-muted";
}

/** Selectable templates, mirroring `GET /api/templates`. */
const TEMPLATE_OPTIONS = [
  { id: "ats-single", label: "ATS 单栏" },
  { id: "modern-two", label: "现代双栏" },
] as const;

/** Export formats offered in the header, backed by the authenticated API. */
const EXPORT_OPTIONS: { format: ResumeExportFormat; label: string }[] = [
  { format: "pdf", label: "导出 PDF" },
  { format: "docx", label: "导出 DOCX" },
  { format: "md", label: "导出 Markdown" },
  { format: "json", label: "导出 JSON" },
];

/** A4 at ~96dpi: the templates are authored at fixed 210mm width. */
const PREVIEW_PAGE_WIDTH = 794;
const PREVIEW_PAGE_HEIGHT = 1123;
const PREVIEW_SCALE = 0.4;

/** Scaled, live render of the selected template; re-renders with every edit. */
function TemplatePreview({
  templateId,
  data,
}: {
  templateId: string;
  data: ResumeData;
}) {
  return (
    <div
      className="mt-4 overflow-hidden rounded-xl border border-hairline bg-white shadow-card"
      style={{ height: Math.round(PREVIEW_PAGE_HEIGHT * PREVIEW_SCALE) }}
    >
      <div
        aria-label={`${templateId} 模板实时预览`}
        style={{
          width: PREVIEW_PAGE_WIDTH,
          transform: `scale(${PREVIEW_SCALE})`,
          transformOrigin: "top left",
        }}
      >
        {renderTemplate(templateId, data)}
      </div>
    </div>
  );
}

function CenteredNotice({ title, message }: { title: string; message: string }) {
  return (
    <div className="jp-page flex items-center justify-center px-4">
      <div className="jp-card w-full max-w-md animate-rise p-8 text-center">
        <h1 className="font-display text-lg font-bold tracking-tight text-fg">{title}</h1>
        <p className="mt-2 text-sm text-muted">{message}</p>
        <Link to="/" className="jp-btn jp-btn-ghost mt-6">
          返回简历列表
        </Link>
      </div>
    </div>
  );
}

export default function ResumeEditor() {
  const { id } = useParams<{ id: string }>();
  const resumeId = Number(id);
  const validId = Number.isInteger(resumeId) && resumeId > 0;

  const [resume, setResume] = useState<Resume | null>(null);
  const [data, setData] = useState<ResumeData | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [switchingTemplate, setSwitchingTemplate] = useState(false);
  const [templateError, setTemplateError] = useState<string | null>(null);
  const [exporting, setExporting] = useState<ResumeExportFormat | null>(null);
  const [exportError, setExportError] = useState<string | null>(null);

  // Latest `updated_at` observed for this document. Kept in a ref so a template
  // switch can send the same optimistic token the autosave hook is using.
  const tokenRef = useRef<string | null>(null);

  // Full-replace contract: every autosave PUTs the complete `data` object back,
  // guarded by the `updated_at` the document was loaded from.
  const persist = useCallback(
    async (next: ResumeData, baseUpdatedAt: string): Promise<string> => {
      const { data: saved } = await api.patch<Resume>(`/resumes/${resumeId}`, {
        data: next,
        base_updated_at: baseUpdatedAt,
      });
      tokenRef.current = saved.updated_at;
      return saved.updated_at;
    },
    [resumeId],
  );

  const { status, enqueue, reset } = useDebouncedAutosave(persist);

  useEffect(() => {
    if (!validId) {
      setLoadError("简历编号无效，请从简历列表进入。");
      return;
    }
    let cancelled = false;
    setResume(null);
    setData(null);
    setLoadError(null);
    setTemplateError(null);
    tokenRef.current = null;
    api
      .get<Resume>(`/resumes/${resumeId}`)
      .then(({ data: loaded }) => {
        if (cancelled) {
          return;
        }
        tokenRef.current = loaded.updated_at;
        setResume(loaded);
        setData(loaded.data);
        reset(loaded.updated_at);
      })
      .catch(() => {
        if (!cancelled) {
          setLoadError("简历加载失败，请返回列表后重试。");
        }
      });
    return () => {
      cancelled = true;
    };
  }, [resumeId, validId, reset]);

  function handleChange(next: ResumeData): void {
    setData(next);
    enqueue(next);
  }

  /**
   * Persist a new `template_id` while keeping autosave consistent: every PATCH
   * bumps `updated_at`, so the switch sends the current data + token together
   * and then adopts the returned token for the next autosave.
   */
  async function handleTemplateChange(nextTemplateId: string): Promise<void> {
    if (
      !resume ||
      !data ||
      nextTemplateId === resume.template_id ||
      switchingTemplate
    ) {
      return;
    }
    const previousResume = resume;
    setTemplateError(null);
    setSwitchingTemplate(true);
    setResume({ ...resume, template_id: nextTemplateId });
    try {
      const { data: saved } = await api.patch<Resume>(`/resumes/${resumeId}`, {
        template_id: nextTemplateId,
        data,
        base_updated_at: tokenRef.current ?? previousResume.updated_at,
      });
      tokenRef.current = saved.updated_at;
      setResume(saved);
      setData(saved.data);
      reset(saved.updated_at);
    } catch {
      setResume(previousResume);
      setTemplateError("模板切换失败，请重试。");
    } finally {
      setSwitchingTemplate(false);
    }
  }

  /**
   * Download the resume in one of the four formats. The request goes through
   * the authenticated axios client (a plain link cannot send the Bearer token),
   * which triggers a browser download of the returned blob.
   */
  async function handleExport(format: ResumeExportFormat): Promise<void> {
    setExportError(null);
    setExporting(format);
    try {
      await downloadResume(resumeId, format);
    } catch {
      setExportError("导出失败，请重试。");
    } finally {
      setExporting(null);
    }
  }

  if (loadError) {
    return <CenteredNotice title="无法打开简历" message={loadError} />;
  }

  if (!resume || !data) {
    return <CenteredNotice title="加载中…" message="正在获取简历内容。" />;
  }

  return (
    <div className="jp-page">
      <header className="sticky top-3 z-40 mx-auto w-full max-w-6xl px-4 sm:px-6 lg:px-8">
        <div className="jp-card jp-island flex flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-5">
          <Link to="/" className="shrink-0">
            <Brand />
          </Link>
          <div className="flex flex-wrap items-center justify-end gap-2">
            <NotificationBell />
            <div
              className="flex flex-wrap items-center gap-1.5"
              role="group"
              aria-label="导出简历"
            >
              {EXPORT_OPTIONS.map((option) => (
                <button
                  key={option.format}
                  type="button"
                  onClick={() => void handleExport(option.format)}
                  disabled={exporting !== null || status === "conflict"}
                  className="jp-btn jp-btn-ghost jp-btn-sm"
                >
                  {exporting === option.format ? "导出中…" : option.label}
                </button>
              ))}
            </div>
            <span className={`text-sm font-medium ${statusClassName(status)}`} role="status">
              {STATUS_LABEL[status]}
            </span>
          </div>
        </div>
      </header>

      {exportError ? (
        <div className="jp-shell max-w-6xl pt-4">
          <p role="alert" className="text-sm font-medium text-warning">
            {exportError}
          </p>
        </div>
      ) : null}

      <section className="jp-shell relative max-w-6xl overflow-hidden pt-6">
        <span className="jp-bg-word" aria-hidden>
          EDIT
        </span>
        <Reveal>
          <div className="relative z-10">
            <p className="jp-eyebrow">RESUME EDITOR</p>
            <h1 className="mt-2 break-words font-display text-3xl font-bold tracking-tight text-fg sm:text-4xl lg:text-5xl">
              {resume.name}
            </h1>
            <p className="mt-2 max-w-xl text-sm text-muted sm:text-base">预览使用所选模板，随右侧编辑实时更新。</p>
          </div>
        </Reveal>
      </section>

      <main id="main-content" tabIndex={-1} className="jp-shell grid max-w-6xl gap-4 py-10 sm:gap-6 sm:py-14 lg:grid-cols-3">
        <Reveal delay={80} className="lg:col-span-2">
          {status === "conflict" ? (
            <div
              role="alert"
              className="mb-4 rounded-2xl border border-warning/40 bg-warning/10 px-4 py-3.5 text-sm text-warning"
            >
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <p className="font-semibold">内容已更新，请刷新</p>
                  <p className="mt-1 text-xs leading-relaxed text-warning/80">
                    这份简历在其它标签页或设备上被修改过。为避免覆盖对方的修改，自动保存已暂停；
                    请刷新页面获取最新内容后再继续编辑。
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => window.location.reload()}
                  className="shrink-0 rounded-xl border border-warning/40 bg-surface px-3 py-1.5 text-xs font-semibold text-warning transition hover:bg-warning/15"
                >
                  刷新页面
                </button>
              </div>
            </div>
          ) : null}

          <ResumeForm
            data={data}
            onChange={handleChange}
            readOnly={status === "conflict"}
          />
        </Reveal>

        <aside className="lg:col-span-1">
          <Reveal delay={140} className="h-full">
          <div className="jp-card p-5 sm:p-6 lg:sticky lg:top-6">
            <div className="flex items-center justify-between gap-2">
              <h2 className="font-display text-base font-bold tracking-tight text-fg">预览</h2>
              <span className="text-xs text-muted">实时</span>
            </div>

            <div className="mt-3 flex flex-wrap gap-1.5" role="group" aria-label="选择模板">
              {TEMPLATE_OPTIONS.map((option) => {
                const active = resume.template_id === option.id;
                return (
                  <button
                    key={option.id}
                    type="button"
                    aria-pressed={active}
                    disabled={
                      switchingTemplate || status === "conflict" || status === "saving"
                    }
                    onClick={() => void handleTemplateChange(option.id)}
                    className={
                      active
                        ? "jp-navlink jp-navlink-active disabled:opacity-60"
                        : "jp-navlink disabled:opacity-50"
                    }
                  >
                    {option.label}
                  </button>
                );
              })}
            </div>

            {templateError ? (
              <p role="alert" className="mt-2 text-xs font-medium text-warning">
                {templateError}
              </p>
            ) : null}

            <TemplatePreview templateId={resume.template_id} data={data} />
          </div>
          </Reveal>
        </aside>
      </main>
    </div>
  );
}
