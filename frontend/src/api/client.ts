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

export default api;
