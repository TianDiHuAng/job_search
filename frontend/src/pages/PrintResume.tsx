import { useEffect, useState, type CSSProperties } from "react";
import { useParams, useSearchParams } from "react-router-dom";

import { renderTemplate } from "../templates";
import type { ResumeData } from "../types/resume";

/** Shape of `GET /api/print/resume/{id}?token=` (token-only, no app chrome). */
interface PrintPayload {
  id: number;
  template_id: string;
  data: ResumeData;
}

type PrintState =
  | { status: "loading" }
  | { status: "ready"; payload: PrintPayload }
  | { status: "error"; message: string };

const noticeStyle: CSSProperties = {
  minHeight: "100vh",
  display: "flex",
  alignItems: "center",
  justifyContent: "center",
  background: "#ffffff",
  color: "#4b5563",
  fontFamily: "system-ui, -apple-system, 'Segoe UI', sans-serif",
  fontSize: "14px",
};

const pageStyle: CSSProperties = {
  minHeight: "100vh",
  background: "#ffffff",
};

/**
 * Public, full-bleed print view at `/print/resume/:id?token=...`.
 *
 * It is rendered inside headless Chromium by the PDF exporter, so it must not
 * depend on the app shell or an authenticated session: the one-time `token`
 * query parameter is the only authorisation, and the resume JSON is fetched from
 * the public `GET /api/print/resume/{id}` endpoint. No navigation chrome is
 * emitted; the selected template renders edge to edge for printing.
 */
export default function PrintResume() {
  const { id } = useParams<{ id: string }>();
  const [searchParams] = useSearchParams();
  const token = searchParams.get("token") ?? "";
  const [state, setState] = useState<PrintState>({ status: "loading" });

  useEffect(() => {
    const resumeId = Number(id);
    if (!Number.isInteger(resumeId) || resumeId <= 0) {
      setState({ status: "error", message: "打印链接无效。" });
      return;
    }
    if (!token) {
      setState({
        status: "error",
        message: "打印链接缺少访问令牌，请重新导出。",
      });
      return;
    }

    let cancelled = false;
    setState({ status: "loading" });
    const query = new URLSearchParams({ token }).toString();

    void (async () => {
      try {
        const response = await fetch(`/api/print/resume/${resumeId}?${query}`);
        if (!response.ok) {
          throw new Error(`print request failed: ${response.status}`);
        }
        const payload = (await response.json()) as PrintPayload;
        if (!cancelled) {
          setState({ status: "ready", payload });
        }
      } catch {
        if (!cancelled) {
          setState({
            status: "error",
            message: "简历加载失败，打印链接可能已过期。",
          });
        }
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [id, token]);

  if (state.status === "loading") {
    return <div style={noticeStyle}>正在准备打印…</div>;
  }
  if (state.status === "error") {
    return <div style={noticeStyle}>{state.message}</div>;
  }

  const { template_id, data } = state.payload;
  return <div style={pageStyle}>{renderTemplate(template_id, data)}</div>;
}
