import axios, { type AxiosRequestConfig } from "axios";

/** localStorage key holding the bearer token. */
export const TOKEN_STORAGE_KEY = "token";

/** Read the stored bearer token, tolerating non-browser/test environments. */
export function getStoredToken(): string | null {
  if (typeof localStorage === "undefined") {
    return null;
  }
  return localStorage.getItem(TOKEN_STORAGE_KEY);
}

/** Persist the bearer token (or clear it when given null). */
export function setStoredToken(token: string | null): void {
  if (typeof localStorage === "undefined") {
    return;
  }
  if (token === null) {
    localStorage.removeItem(TOKEN_STORAGE_KEY);
  } else {
    localStorage.setItem(TOKEN_STORAGE_KEY, token);
  }
}

/**
 * Attach an `Authorization: Bearer <token>` header to an axios request config
 * when a token is present in localStorage. Exported separately so it can be
 * unit tested without issuing a request.
 */
export function attachToken<T extends AxiosRequestConfig>(config: T): T {
  const token = getStoredToken();
  if (token) {
    config.headers = config.headers ?? {};
    (config.headers as Record<string, unknown>).Authorization = `Bearer ${token}`;
  }
  return config;
}

/** Shared axios instance: relative `/api` base (proxied in dev, same-origin in prod). */
export const api = axios.create({ baseURL: "/api" });

api.interceptors.request.use((config) => attachToken(config));

api.interceptors.response.use(
  (response) => response,
  (error) => {
    if (axios.isAxiosError(error) && error.response?.status === 401) {
      setStoredToken(null);
      if (
        typeof window !== "undefined" &&
        window.location &&
        window.location.pathname !== "/login"
      ) {
        window.location.assign("/login");
      }
    }
    return Promise.reject(error);
  },
);

/** The four export formats exposed by the backend. */
export type ResumeExportFormat = "pdf" | "docx" | "md" | "json";

/** The three user-scoped data kinds the backend can export. */
export type ExportDataKind = "jobs" | "matches" | "applications";

/** The two data-export formats. */
export type ExportDataFormat = "csv" | "json";

/**
 * Pull a filename out of a `Content-Disposition` header, falling back when it
 * is missing or unparseable. Exported for unit testing.
 */
export function filenameFromDisposition(
  disposition: string | undefined,
  fallback: string,
): string {
  if (!disposition) {
    return fallback;
  }
  const match = /filename\*?=(?:UTF-8''|")?([^";]+)"?/i.exec(disposition);
  if (!match) {
    return fallback;
  }
  try {
    return decodeURIComponent(match[1]);
  } catch {
    return match[1];
  }
}

/** Save a blob via a temporary object URL (no-op outside a browser). */
function triggerBlobDownload(blob: Blob, filename: string): void {
  if (
    typeof document === "undefined" ||
    typeof URL === "undefined" ||
    typeof URL.createObjectURL !== "function"
  ) {
    return;
  }
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.rel = "noopener";
  anchor.style.display = "none";
  document.body.appendChild(anchor);
  anchor.click();
  document.body.removeChild(anchor);
  URL.revokeObjectURL(url);
}

/**
 * Download one of the caller's resumes as a file.
 *
 * A plain navigation (`<a href>` / `window.open`) cannot attach the
 * `Authorization: Bearer` header, so the request MUST go through the
 * authenticated axios client with `responseType: "blob"`; the resulting blob is
 * then saved via a temporary object URL. Returns the filename that was used.
 */
export async function downloadResume(
  id: number,
  fmt: ResumeExportFormat,
): Promise<string> {
  const response = await api.get(`/export/resume/${id}.${fmt}`, {
    responseType: "blob",
  });
  const fallback = `resume-${id}.${fmt}`;
  const filename = filenameFromDisposition(
    response.headers?.["content-disposition"],
    fallback,
  );
  triggerBlobDownload(response.data as Blob, filename);
  return filename;
}

/**
 * Download one of the caller's data exports (jobs / matches / applications) as
 * CSV or JSON. Like {@link downloadResume}, the authenticated request must go
 * through the shared axios client with `responseType: "blob"` so the bearer
 * header is attached, then the blob is saved via a temporary object URL.
 * Returns the filename taken from `Content-Disposition` (or a stable fallback).
 */
export async function downloadExportData(
  kind: ExportDataKind,
  format: ExportDataFormat,
): Promise<string> {
  const response = await api.get(`/export/${kind}?format=${format}`, {
    responseType: "blob",
  });
  const fallback = `jobpilot-${kind}.${format}`;
  const filename = filenameFromDisposition(
    response.headers?.["content-disposition"],
    fallback,
  );
  triggerBlobDownload(response.data as Blob, filename);
  return filename;
}

/**
 * Download the caller's match reports as a standalone HTML report.
 *
 * Same authenticated-blob flow as {@link downloadExportData}: the bearer header
 * cannot ride along with a plain navigation, so the request goes through the
 * shared axios client and the returned blob is saved via a temporary object
 * URL. Returns the filename taken from `Content-Disposition` (or a stable
 * fallback).
 */
export async function downloadMatchReport(): Promise<string> {
  const response = await api.get("/export/matches/report", {
    responseType: "blob",
  });
  const filename = filenameFromDisposition(
    response.headers?.["content-disposition"],
    "jobpilot-match-report.html",
  );
  triggerBlobDownload(response.data as Blob, filename);
  return filename;
}

export default api;
