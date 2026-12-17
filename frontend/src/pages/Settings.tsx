import { useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";

import api from "../api/client";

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
    <div className="min-h-screen bg-slate-100">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-3xl items-center justify-between px-6 py-4">
          <div className="flex items-center gap-3">
            <Link to="/" className="text-sm text-slate-500 hover:text-slate-900">
              ← 返回列表
            </Link>
            <span className="text-slate-300">|</span>
            <span className="text-lg font-semibold text-slate-900">
              LLM 设置
            </span>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-3xl px-6 py-8">
        <div className="rounded-xl border border-slate-200 bg-white p-6">
          <h1 className="text-base font-semibold text-slate-900">
            模型服务配置
          </h1>
          <p className="mt-1 text-sm text-slate-500">
            配置用于 AI 功能的 OpenAI 兼容接口。API 密钥仅会加密保存，并以掩码形式显示。
          </p>

          {loadError ? (
            <p role="alert" className="mt-4 text-sm text-red-600">
              {loadError}
            </p>
          ) : loading ? (
            <p className="mt-4 text-sm text-slate-500">加载中…</p>
          ) : (
            <form className="mt-6 space-y-4" onSubmit={handleSubmit}>
              <label className="block">
                <span className="mb-1 block text-sm text-slate-700">
                  Base URL
                </span>
                <input
                  type="url"
                  required
                  value={baseUrl}
                  onChange={(event) => setBaseUrl(event.target.value)}
                  className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm outline-none focus:border-slate-500"
                  placeholder="https://api.deepseek.com"
                />
              </label>

              <label className="block">
                <span className="mb-1 block text-sm text-slate-700">模型</span>
                <input
                  type="text"
                  required
                  value={model}
                  onChange={(event) => setModel(event.target.value)}
                  className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm outline-none focus:border-slate-500"
                  placeholder="deepseek-chat"
                />
              </label>

              <label className="block">
                <span className="mb-1 block text-sm text-slate-700">
                  API 密钥
                </span>
                <input
                  type="password"
                  autoComplete="off"
                  value={apiKey}
                  onChange={(event) => setApiKey(event.target.value)}
                  className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm outline-none focus:border-slate-500"
                  placeholder={hasKey ? "留空则保持现有密钥不变" : "请输入 API 密钥"}
                />
                <span className="mt-1 block text-xs text-slate-500">
                  {hasKey
                    ? `已保存密钥：${masked}（留空保存则保持不变）`
                    : "尚未配置密钥"}
                </span>
              </label>

              {saveError ? (
                <p role="alert" className="text-sm text-red-600">
                  {saveError}
                </p>
              ) : null}
              {saveMessage ? (
                <p role="status" className="text-sm text-emerald-600">
                  {saveMessage}
                </p>
              ) : null}

              {checkResult ? (
                <p
                  role="status"
                  className={
                    checkResult.ok
                      ? "text-sm text-emerald-600"
                      : "text-sm text-amber-700"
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
                  className="rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-700 disabled:opacity-60"
                >
                  {saving ? "保存中…" : "保存"}
                </button>
                <button
                  type="button"
                  onClick={() => void handleCheck()}
                  disabled={saving || checking}
                  className="rounded-md border border-slate-300 px-4 py-2 text-sm text-slate-700 hover:bg-slate-50 disabled:opacity-60"
                >
                  {checking ? "测试中…" : "测试连接"}
                </button>
              </div>
            </form>
          )}
        </div>
      </main>
    </div>
  );
}
