import { useState } from "react";
import { download, withParams, type Run } from "../api";
import { useCan } from "../context";

/** Export the run behind the current screen (each export is written to the audit log). */
export function Exports({ run, table }: { run: Run; table?: string }) {
  const allowed = useCan("export");
  const [err, setErr] = useState<string | null>(null);
  if (!allowed) return null;
  const get = (format: string) => {
    setErr(null);
    const name = format === "csv" ? `${run.run_id}-${table ?? "summary"}.csv` : `${run.run_id}.${format}`;
    download(withParams(`/runs/${run.run_id}/export`, { format, table: format === "csv" ? table ?? "summary" : null }), name)
      .catch((e: unknown) => setErr(String(e instanceof Error ? e.message : e)));
  };
  return (
    <div className="flex items-center gap-1 text-xs" role="group" aria-label="Export">
      <span className="text-muted">Export</span>
      {["xlsx", "pdf", "csv"].map((f) => (
        <button key={f} onClick={() => get(f)} className="rounded border border-line px-2 py-0.5 uppercase">{f}</button>
      ))}
      {err && <span role="alert" className="text-critical">{err}</span>}
    </div>
  );
}
