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

/** Static demo build (VITE_DEMO=1): answers come from web/public/demo, written by `make demo`. */
export const DEMO = import.meta.env.VITE_DEMO === "1";
export const DEMO_MESSAGE = "Not available in the read-only demo. Run the full app locally to do this.";

/** Path with sorted, non-empty query parameters (mirrors key() in db/demo.py). */
export function demoKey(path: string): string {
  const [base, query = ""] = path.split("?");
  const q = [...new URLSearchParams(query)].filter(([, v]) => v !== "").sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0));
  return q.length ? `${base}?${new URLSearchParams(q).toString()}` : base;
}

let demoIndex: Promise<Record<string, string>> | null = null;
async function demoRequest<T>(path: string, init?: RequestInit): Promise<T> {
  if (path === "/me") return { user: "viewer", role: "viewer" } as T;
  if (init?.method && init.method !== "GET") throw new ApiError(DEMO_MESSAGE);
  demoIndex ??= fetch(`${import.meta.env.BASE_URL}demo/index.json`).then((r) => r.json() as Promise<Record<string, string>>);
  const file = (await demoIndex)[demoKey(path)];
  if (!file) throw new ApiError("This view is not part of the demo snapshot (latest closing run only).");
  const r = await fetch(`${import.meta.env.BASE_URL}demo/${file}`);
  if (!r.ok) throw new ApiError(r.statusText);
  return (await r.json()) as T;
}

export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  if (DEMO) return demoRequest<T>(path, init);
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
  if (DEMO) throw new ApiError(DEMO_MESSAGE);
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
