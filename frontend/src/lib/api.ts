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
  ) {
    super(detail);
  }
}

type ValidationItem = { loc?: (string | number)[]; msg?: string };

function readableDetail(body: unknown, status: number): string {
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return (detail as ValidationItem[])
      .map((d) => {
        const field = (d.loc ?? []).filter((p) => p !== "body").join(".");
        return field ? `${field}: ${d.msg}` : String(d.msg);
      })
      .join("; ");
  }
  return `Request failed (${status})`;
}

/** Only same-site paths are allowed as a post-login destination (no open redirects). */
export function safeNext(next: string | null | undefined): string {
  if (!next || !next.startsWith("/") || next.startsWith("//") || next.startsWith("/login")) return "/tenders";
  return next;
}

async function handle<T>(res: Response): Promise<T> {
  if (res.status === 204) return undefined as T;
  const body = await res.json().catch(() => null);
  if (res.ok) return body as T;
  if (res.status === 401) {
    goTo(`/login?next=${encodeURIComponent(window.location.pathname)}`);
  }
  const retry = Number(res.headers.get("retry-after"));
  throw new ApiError(res.status, readableDetail(body, res.status), Number.isFinite(retry) && retry > 0 ? retry : undefined);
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

export function apiSend<T>(method: "POST" | "PATCH" | "DELETE", path: string, body?: unknown): Promise<T> {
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
