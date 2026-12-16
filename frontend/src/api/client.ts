import axios, { AxiosError } from "axios";

/** Axios instance: same-origin, session cookie + CSRF header (Django). */
export const api = axios.create({
  baseURL: "/api",
  withCredentials: true,
  xsrfCookieName: "csrftoken",
  xsrfHeaderName: "X-CSRFToken",
  timeout: 120_000,
});

export function getCookie(name: string): string | null {
  const match = document.cookie.match(new RegExp("(^|;\\s*)" + name + "=([^;]*)"));
  return match ? decodeURIComponent(match[2]) : null;
}

// Ensure the CSRF header is set even when axios' XSRF heuristics skip it.
api.interceptors.request.use((config) => {
  const token = getCookie("csrftoken");
  if (token && config.method && config.method.toLowerCase() !== "get") {
    config.headers.set("X-CSRFToken", token);
  }
  return config;
});

type Listener = () => void;
const unauthorizedListeners = new Set<Listener>();
export function onUnauthorized(listener: Listener) {
  unauthorizedListeners.add(listener);
  return () => { unauthorizedListeners.delete(listener); };
}

api.interceptors.response.use(
  (r) => r,
  (error: AxiosError) => {
    const status = error.response?.status;
    const url = error.config?.url ?? "";
    if ((status === 401 || status === 403) && !url.includes("auth/login") && !url.includes("auth/csrf")) {
      const detail = (error.response?.data as { detail?: string } | undefined)?.detail ?? "";
      if (/credentials were not provided|not authenticated/i.test(detail)) {
        unauthorizedListeners.forEach((l) => l());
      }
    }
    return Promise.reject(error);
  },
);

export function errorMessage(error: unknown, fallback = "Something went wrong."): string {
  if (axios.isAxiosError(error)) {
    if (error.code === "ECONNABORTED") return "The server took too long to respond.";
    if (!error.response) return "Cannot reach the server. Check your network connection.";
    const data = error.response.data as { detail?: string } | string | undefined;
    if (data && typeof data === "object" && data.detail) return data.detail;
    if (error.response.status === 413) return "The file is too large.";
    if (error.response.status >= 500) return "The server encountered an error. Please try again.";
  }
  if (error instanceof Error && error.message) return error.message;
  return fallback;
}
