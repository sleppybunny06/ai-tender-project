"use client";

import useSWR from "swr";
import { goTo } from "./navigate";
import type { User } from "./types";

// Every request goes to our own /api/backend proxy, which adds the session and talks to the backend.

export const CSRF_HEADERS = { "X-Requested-With": "tender-app" };
export const UNREACHABLE_TEXT = "The server is waking up or unreachable. Try again in a minute.";

export class ApiError extends Error {
  constructor(
    public status: number,
    public detail: string,
    public retryAfter?: number,
    /** Validation messages by field path, e.g. {"pan": "...", "turnover.0.year": "..."} (422 only). */
    public fields: Record<string, string> = {},
  ) {
    super(detail);
  }
}

type ValidationItem = { loc?: (string | number)[]; msg?: string };

// Pydantic prefixes messages raised by validators with "Value error, ".
const cleanMsg = (msg: unknown) => String(msg ?? "").replace(/^Value error, /, "");

function validationItems(body: unknown): { field: string; msg: string }[] {
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (!Array.isArray(detail)) return [];
  return (detail as ValidationItem[]).map((d) => ({ field: (d.loc ?? []).filter((p) => p !== "body").join("."), msg: cleanMsg(d.msg) }));
}

function readableDetail(body: unknown, status: number): string {
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return validationItems(body)
      .map(({ field, msg }) => (field ? `${field}: ${msg}` : msg))
      .join("; ");
  }
  return `Request failed (${status})`;
}

function fieldErrors(body: unknown): Record<string, string> {
  const fields: Record<string, string> = {};
  for (const { field, msg } of validationItems(body)) if (field && !(field in fields)) fields[field] = msg;
  return fields;
}

/** Only same-site paths are allowed as a post-login destination (no open redirects). Parsing with
 *  URL catches what string checks miss: browsers treat "\" as "/" and drop tabs and newlines. */
export function safeNext(next: string | null | undefined): string {
  const fallback = "/dashboard";
  if (typeof next !== "string" || !next.startsWith("/")) return fallback;
  const origin = typeof window === "undefined" ? "http://app.invalid" : window.location.origin;
  let url: URL;
  try {
    url = new URL(next, origin);
  } catch {
    return fallback;
  }
  if (url.origin !== origin || url.pathname.startsWith("/login") || /[\\\t\r\n]/.test(next)) return fallback;
  return url.pathname + url.search;
}

async function handle<T>(res: Response): Promise<T> {
  if (res.status === 204) return undefined as T;
  const body = await res.json().catch(() => null);
  if (res.ok) return body as T;
  if (res.status === 401) {
    goTo(`/login?next=${encodeURIComponent(window.location.pathname)}`);
  }
  const retry = Number(res.headers.get("retry-after"));
  throw new ApiError(res.status, readableDetail(body, res.status), Number.isFinite(retry) && retry > 0 ? retry : undefined, fieldErrors(body));
}

async function request<T>(url: string, init: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(url, { credentials: "same-origin", ...init });
  } catch {
    throw new ApiError(0, UNREACHABLE_TEXT);
  }
  return handle<T>(res);
}

export function apiGet<T>(path: string): Promise<T> {
  return request<T>(`/api/backend/${path}`, { headers: { accept: "application/json" } });
}

export function apiSend<T>(method: "POST" | "PUT" | "PATCH" | "DELETE", path: string, body?: unknown): Promise<T> {
  return request<T>(`/api/backend/${path}`, {
    method,
    headers: { ...CSRF_HEADERS, accept: "application/json", ...(body === undefined ? {} : { "content-type": "application/json" }) },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

export const fetcher = <T,>(path: string) => apiGet<T>(path);

export function useMe() {
  return useSWR<User, ApiError>("auth/me", fetcher);
}

/** Multipart POST. No content-type header: the browser sets it, with the boundary. */
export function apiUpload<T>(path: string, form: FormData): Promise<T> {
  return request<T>(`/api/backend/${path}`, { method: "POST", headers: { ...CSRF_HEADERS, accept: "application/json" }, body: form });
}

/**
 * Fetch a generated file (a PDF, Word file or ZIP the backend makes on request) and save it as `filename`.
 * Unlike stored files there is no signed URL: the request needs the session, so the browser fetches it and
 * hands the bytes to a temporary link.
 */
/** Fetch a generated file and return it as a Blob (e.g. to show a PDF in the page). */
export async function apiBlob(path: string): Promise<Blob> {
  let res: Response;
  try {
    res = await fetch(`/api/backend/${path}`, { credentials: "same-origin" });
  } catch {
    throw new ApiError(0, UNREACHABLE_TEXT);
  }
  if (!res.ok) await handle(res);
  return res.blob();
}

export async function apiDownload(path: string, filename: string): Promise<void> {
  const url = URL.createObjectURL(await apiBlob(path));
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}
