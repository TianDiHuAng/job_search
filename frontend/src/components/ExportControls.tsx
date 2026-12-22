/**
 * Shared "导出" controls for the user-scoped data exports.
 *
 * Renders a small label plus two ghost buttons (CSV / JSON) that download the
 * caller's data through the authenticated axios client. Success and failure are
 * surfaced with a toast; the page layout and existing copy are untouched.
 */

import { useState } from "react";

import {
  downloadExportData,
  type ExportDataFormat,
  type ExportDataKind,
} from "../api/client";
import { useToast } from "../ui/Toast";

export default function ExportControls({
  kind,
  label,
}: {
  kind: ExportDataKind;
  label: string;
}) {
  const { push } = useToast();
  const [busy, setBusy] = useState<ExportDataFormat | null>(null);

  async function handleExport(format: ExportDataFormat): Promise<void> {
    setBusy(format);
    try {
      const filename = await downloadExportData(kind, format);
      push(`已导出 ${filename}`, "success");
    } catch {
      push("导出失败，请稍后重试。", "error");
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="flex flex-wrap items-center gap-2">
      <span className="text-xs font-semibold uppercase tracking-wide text-muted">
        {label}
      </span>
      <button
        type="button"
        data-testid={`export-${kind}-csv`}
        aria-label={`${label} CSV`}
        onClick={() => void handleExport("csv")}
        disabled={busy !== null}
        className="jp-btn jp-btn-ghost jp-btn-sm"
      >
        {busy === "csv" ? "导出中…" : "CSV"}
      </button>
      <button
        type="button"
        data-testid={`export-${kind}-json`}
        aria-label={`${label} JSON`}
        onClick={() => void handleExport("json")}
        disabled={busy !== null}
        className="jp-btn jp-btn-ghost jp-btn-sm"
      >
        {busy === "json" ? "导出中…" : "JSON"}
      </button>
    </div>
  );
}
