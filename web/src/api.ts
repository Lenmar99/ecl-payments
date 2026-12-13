import { useEffect, useState } from "react";

export type Run = {
  run_id: string;
  reporting_date: string;
  parameter_version: string;
  parameter_hash: string;
  snapshot_id: string;
  status: string;
  opening_run_id: string | null;
  opening_date?: string | null;
  created_by: string;
  created_at: string;
  fx_eur_usd: number;
};

export type WithRun = { run: Run };
export type Row = Record<string, unknown>;

export class ApiError extends Error {}

// The acting user, sent as X-User on every request (prototype identification, no login).
let currentUser = "viewer";
export function setApiUser(user: string) {
  currentUser = user;
}

export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, {
    ...init,
    headers: { "Content-Type": "application/json", "X-User": currentUser, ...(init?.headers ?? {}) },
  });
  const type = r.headers.get("content-type") ?? "";
  if (!type.includes("application/json")) throw new ApiError(`${path}: expected JSON, got ${type || "nothing"}`);
  const body = (await r.json()) as { detail?: unknown };
  if (!r.ok) throw new ApiError(typeof body.detail === "string" ? body.detail : r.statusText);
  return body as T;
}

export function withParams(path: string, params: Record<string, string | number | null | undefined>) {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== null && v !== undefined && v !== "") q.set(k, String(v));
  const s = q.toString();
  return s ? `${path}?${s}` : path;
}

/** GET with loading and error state; refetches when `path` changes. */
export function useApi<T>(path: string | null, version = 0) {
  const [state, setState] = useState<{ data: T | null; error: string | null; path: string | null }>(
    { data: null, error: null, path: null },
  );
  useEffect(() => {
    if (!path) return;
    let live = true;
    request<T>(path)
      .then((data) => live && setState({ data, error: null, path }))
      .catch((e: unknown) => live && setState({ data: null, error: String(e instanceof Error ? e.message : e), path }));
    return () => {
      live = false;
    };
  }, [path, version]);
  const loading = state.path !== path;
  return { data: loading ? null : state.data, error: loading ? null : state.error, loading };
}

/** Download a file from the API (exports), with the acting user. */
export async function download(path: string, filename: string) {
  const r = await fetch(path, { headers: { "X-User": currentUser } });
  if (!r.ok) {
    const body = (await r.json().catch(() => ({}))) as { detail?: string };
    throw new ApiError(body.detail ?? r.statusText);
  }
  const url = URL.createObjectURL(await r.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  URL.revokeObjectURL(url);
}
