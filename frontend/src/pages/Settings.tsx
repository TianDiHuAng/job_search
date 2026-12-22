import { useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";

import api from "../api/client";
import ThemePicker from "../theme/ThemePicker";
import { Brand } from "../components/Brand";
import NotificationBell from "../components/NotificationBell";
import Reveal from "../fx/Reveal";
import {
  readNotificationPrefs,
  writeNotificationPrefs,
  type NotificationPrefs,
} from "../notifications/prefs";

/** Shape of `GET/PUT /api/settings/llm` (key is only ever returned masked). */
interface LlmConfig {
  base_url: string;
  model: string;
  api_key_masked: string;
  has_key: boolean;
}

/** Shape of `POST /api/settings/llm/check`. */
interface LlmCheckResult {
  ok: boolean;
  message: string;
}

/** Request body for PUT; `api_key` is omitted when the user leaves it blank. */
interface LlmConfigPayload {
  base_url: string;
  model: string;
  api_key?: string;
}

/** One labelled on/off switch used by the notification section. */
function PrefToggle({
  label,
  checked,
  testId,
  onChange,
}: {
  label: string;
  checked: boolean;
  testId: string;
  onChange: (checked: boolean) => void;
}) {
  return (
    <label className="flex items-center justify-between gap-3 py-1.5">
      <span className="text-sm font-semibold text-fg">{label}</span>
      <span className="relative inline-flex shrink-0 items-center">
        <input
          type="checkbox"
          role="switch"
          data-testid={testId}
          checked={checked}
          onChange={(event) => onChange(event.target.checked)}
          className="peer sr-only"
        />
        <span
          aria-hidden
          className="h-6 w-11 rounded-full transition"
          style={{
            background: checked ? "rgb(var(--c-primary))" : "var(--seg-bg)",
            border: "1px solid var(--border-strong)",
          }}
        />
        <span
          aria-hidden
          className="pointer-events-none absolute left-0.5 top-0.5 h-5 w-5 rounded-full bg-white shadow transition"
          style={{ transform: checked ? "translateX(1.25rem)" : "none" }}
        />
      </span>
    </label>
  );
}

/** Notification-type and quiet-hours preferences, persisted on every change. */
function NotificationSettings() {
  const [prefs, setPrefs] = useState<NotificationPrefs>(() => readNotificationPrefs());

  function update<K extends keyof NotificationPrefs>(
    key: K,
    value: NotificationPrefs[K],
  ): void {
    setPrefs((previous) => {
      const next = { ...previous, [key]: value } as NotificationPrefs;
      writeNotificationPrefs(next);
      return next;
    });
  }

  return (
    <section className="jp-card p-5 sm:p-6" aria-labelledby="notification-settings-title">
      <h2 id="notification-settings-title" className="jp-section-title">
        通知设置
      </h2>
      <p className="jp-muted mt-1.5">
        选择需要接收的提醒，并可设置免打扰时段。更改会立即保存。
      </p>
      <div className="mt-4 space-y-1">
        <PrefToggle
          label="站点会话提醒"
          testId="pref-sessions"
          checked={prefs.sessions}
          onChange={(value) => update("sessions", value)}
        />
        <PrefToggle
          label="任务提醒"
          testId="pref-tasks"
          checked={prefs.tasks}
          onChange={(value) => update("tasks", value)}
        />
        <PrefToggle
          label="跟进提醒"
          testId="pref-followups"
          checked={prefs.followups}
          onChange={(value) => update("followups", value)}
        />

        <div className="jp-divider" />

        <PrefToggle
          label="免打扰"
          testId="pref-quiet"
          checked={prefs.quietHoursEnabled}
          onChange={(value) => update("quietHoursEnabled", value)}
        />
        <div className="grid grid-cols-2 gap-3 pt-1">
          <label className="block">
            <span className="jp-label">开始时间</span>
            <input
              type="time"
              data-testid="quiet-start"
              value={prefs.quietStart}
              disabled={!prefs.quietHoursEnabled}
              onChange={(event) => {
                if (event.target.value) update("quietStart", event.target.value);
              }}
              className="jp-input"
            />
          </label>
          <label className="block">
            <span className="jp-label">结束时间</span>
            <input
              type="time"
              data-testid="quiet-end"
              value={prefs.quietEnd}
              disabled={!prefs.quietHoursEnabled}
              onChange={(event) => {
                if (event.target.value) update("quietEnd", event.target.value);
              }}
              className="jp-input"
            />
          </label>
        </div>
      </div>
    </section>
  );
}

export default function Settings() {
  const [baseUrl, setBaseUrl] = useState("");
  const [model, setModel] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [masked, setMasked] = useState("");
  const [hasKey, setHasKey] = useState(false);

  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [checking, setChecking] = useState(false);

  const [loadError, setLoadError] = useState<string | null>(null);
  const [saveMessage, setSaveMessage] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [checkResult, setCheckResult] = useState<LlmCheckResult | null>(null);

  useEffect(() => {
    let cancelled = false;
    api
      .get<LlmConfig>("/settings/llm")
      .then(({ data }) => {
        if (cancelled) {
          return;
        }
        setBaseUrl(data.base_url);
        setModel(data.model);
        setMasked(data.api_key_masked);
        setHasKey(data.has_key);
        setLoading(false);
      })
      .catch(() => {
        if (!cancelled) {
          setLoadError("LLM 设置加载失败，请刷新重试。");
          setLoading(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  /** Build the payload, omitting `api_key` when blank so the server keeps it. */
  function buildPayload(): LlmConfigPayload {
    const payload: LlmConfigPayload = {
      base_url: baseUrl.trim(),
      model: model.trim(),
    };
    const trimmedKey = apiKey.trim();
    if (trimmedKey) {
      payload.api_key = trimmedKey;
    }
    return payload;
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    setSaving(true);
    setSaveMessage(null);
    setSaveError(null);
    try {
      const { data } = await api.put<LlmConfig>("/settings/llm", buildPayload());
      setMasked(data.api_key_masked);
      setHasKey(data.has_key);
      setApiKey("");
      setSaveMessage("已保存");
    } catch {
      setSaveError("保存失败，请重试。");
    } finally {
      setSaving(false);
    }
  }

  async function handleCheck(): Promise<void> {
    setChecking(true);
    setCheckResult(null);
    try {
      const { data } = await api.post<LlmCheckResult>(
        "/settings/llm/check",
        buildPayload(),
      );
      setCheckResult(data);
    } catch {
      setCheckResult({ ok: false, message: "测试连接失败，请重试。" });
    } finally {
      setChecking(false);
    }
  }

  return (
    <div className="jp-page">
      <header className="sticky top-3 z-40 mx-auto w-full max-w-3xl px-4 sm:px-6 lg:px-8">
        <div className="jp-card jp-island flex flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-5">
          <div className="flex min-w-0 items-center gap-3">
            <Link to="/" className="shrink-0">
              <Brand />
            </Link>
            <span className="hidden text-muted sm:inline">|</span>
            <span className="hidden truncate font-display text-lg font-bold tracking-tight text-fg sm:inline">
              LLM 设置
            </span>
          </div>
          <div className="flex items-center gap-2">
            <NotificationBell />
            <Link to="/" className="jp-navlink">
              ← 返回列表
            </Link>
          </div>
        </div>
      </header>

      <main id="main-content" tabIndex={-1} className="jp-shell max-w-3xl space-y-6 py-10 sm:space-y-8 sm:py-14">
        <section className="relative overflow-hidden">
          <span className="jp-bg-word" aria-hidden>
            SETTINGS
          </span>
          <Reveal>
            <div className="relative z-10">
              <p className="jp-eyebrow">MODEL SETTINGS</p>
              <h1 className="mt-3 font-display text-3xl font-bold tracking-tight text-fg sm:text-4xl lg:text-5xl">
                模型服务配置
              </h1>
              <p className="mt-3 max-w-xl text-sm text-muted sm:text-base">
                配置用于 AI 功能的 OpenAI 兼容接口。API 密钥仅会加密保存，并以掩码形式显示。
              </p>
            </div>
          </Reveal>
        </section>

        <Reveal delay={120}>
        <div className="jp-card p-5 sm:p-6">
          {loadError ? (
            <p role="alert" className="mt-4 text-sm font-medium text-danger">
              {loadError}
            </p>
          ) : loading ? (
            <p className="mt-4 text-sm text-muted">加载中…</p>
          ) : (
            <form className="space-y-5" onSubmit={handleSubmit}>
              <label className="block">
                <span className="jp-label">Base URL</span>
                <input
                  type="url"
                  required
                  value={baseUrl}
                  onChange={(event) => setBaseUrl(event.target.value)}
                  className="jp-input"
                  placeholder="https://api.deepseek.com"
                />
              </label>

              <label className="block">
                <span className="jp-label">模型</span>
                <input
                  type="text"
                  required
                  value={model}
                  onChange={(event) => setModel(event.target.value)}
                  className="jp-input"
                  placeholder="deepseek-chat"
                />
              </label>

              <label className="block">
                <span className="jp-label">API 密钥</span>
                <input
                  type="password"
                  autoComplete="off"
                  value={apiKey}
                  onChange={(event) => setApiKey(event.target.value)}
                  className="jp-input"
                  placeholder={hasKey ? "留空则保持现有密钥不变" : "请输入 API 密钥"}
                />
                <span className="mt-1.5 block text-xs text-muted">
                  {hasKey
                    ? `已保存密钥：${masked}（留空保存则保持不变）`
                    : "尚未配置密钥"}
                </span>
              </label>

              {saveError ? (
                <p role="alert" className="text-sm font-medium text-danger">
                  {saveError}
                </p>
              ) : null}
              {saveMessage ? (
                <p role="status" className="text-sm font-medium text-success">
                  {saveMessage}
                </p>
              ) : null}

              {checkResult ? (
                <p
                  role="status"
                  className={
                    checkResult.ok
                      ? "text-sm font-medium text-success"
                      : "text-sm font-medium text-warning"
                  }
                >
                  {checkResult.ok ? "连接成功：" : "连接失败："}
                  {checkResult.message}
                </p>
              ) : null}

              <div className="flex flex-wrap gap-3 pt-2">
                <button
                  type="submit"
                  disabled={saving || checking}
                  className="jp-btn jp-btn-primary"
                >
                  {saving ? "保存中…" : "保存"}
                </button>
                <button
                  type="button"
                  onClick={() => void handleCheck()}
                  disabled={saving || checking}
                  className="jp-btn jp-btn-ghost"
                >
                  {checking ? "测试中…" : "测试连接"}
                </button>
              </div>
            </form>
          )}
        </div>
        </Reveal>
        <Reveal delay={120}>
          <ThemePicker />
        </Reveal>
        <Reveal delay={120}>
          <NotificationSettings />
        </Reveal>
      </main>
    </div>
  );
}
