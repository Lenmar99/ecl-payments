import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import type { Run } from "../api";
import { useRunLink } from "../context";

export function Page({ title, intro, run, children, actions }: { title: string; intro?: string; run?: Run | null; children: ReactNode; actions?: ReactNode }) {
  const link = useRunLink();
  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-baseline justify-between gap-2">
        <div>
          <h1 className="text-xl font-semibold">{title}</h1>
          {intro && <p className="mt-1 max-w-3xl text-sm text-ink-2">{intro}</p>}
        </div>
        <div className="flex flex-col items-end gap-1">
          {run && (
            <Link to={link(`/runs/${run.run_id}`)} className="text-xs text-muted" data-run-id={run.run_id}>
              Run {run.run_id} · {run.reporting_date} · parameters {run.parameter_version}
            </Link>
          )}
          {actions}
        </div>
      </header>
      {children}
    </div>
  );
}

export function Card({ title, children, className = "" }: { title?: string; children: ReactNode; className?: string }) {
  return (
    <section className={`rounded-lg border border-line bg-surface p-4 ${className}`}>
      {title && <h2 className="mb-3 text-sm font-semibold text-ink-2">{title}</h2>}
      {children}
    </section>
  );
}

export function Tile({ label, children, note }: { label: string; children: ReactNode; note?: string }) {
  return (
    <div className="rounded-lg border border-line bg-surface p-4">
      <div className="text-xs text-ink-2">{label}</div>
      <div className="mt-1 text-2xl font-semibold">{children}</div>
      {note && <div className="mt-1 text-xs text-muted">{note}</div>}
    </div>
  );
}

export function Loading({ error }: { error?: string | null }) {
  return error ? (
    <p role="alert" className="text-critical">Could not load: {error}</p>
  ) : (
    <p className="text-muted">Loading…</p>
  );
}

export function Status({ ok, children }: { ok: boolean | null; children: ReactNode }) {
  const style = ok === null ? "text-muted" : ok ? "text-good" : "text-critical";
  const icon = ok === null ? "–" : ok ? "✓" : "✕";
  return (
    <span className={`inline-flex items-center gap-1 ${style}`}>
      <span aria-hidden>{icon}</span>
      <span className="text-ink">{children}</span>
    </span>
  );
}
