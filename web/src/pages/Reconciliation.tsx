import { useState } from "react";
import { useApi, withParams, type Row, type WithRun } from "../api";
import { Exports } from "../components/Exports";
import { Num } from "../components/Num";
import { Card, Loading, Page, Status } from "../components/ui";
import { useRunId } from "../context";
import { CLASS_LABELS, label } from "../format";

type Movement = WithRun & { movement: Row[]; by_stage: Row[]; reconciliation: Row[] };

function MovementTable({ rows, run, testId }: { rows: Row[]; run: WithRun["run"]; testId: string }) {
  if (!rows.length) return <p className="text-sm text-muted">No movement for this run.</p>;
  const cols = Object.keys(rows[0]).filter((k) => k !== "line");
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm" data-testid={testId}>
        <thead><tr><th className="p-1 text-left text-ink-2">Line (€)</th>{cols.map((c) => <th key={c} className="p-1 text-right text-ink-2">{c === "total" ? "Total" : /^\d$/.test(c) ? `Stage ${c}` : label(c)}</th>)}</tr></thead>
        <tbody>{rows.map((r) => (
          <tr key={String(r.line)} className={`border-t border-line ${r.line === "opening" || r.line === "closing" ? "font-semibold" : ""}`}>
            <td className="p-1">{label(String(r.line))}</td>
            {cols.map((c) => <td key={c} className="num p-1 text-right"><Num v={Number(r[c]) * 1e6} run={run} digits={2} /></td>)}
          </tr>
        ))}</tbody>
      </table>
    </div>
  );
}

export default function Reconciliation() {
  const runId = useRunId();
  const [cls, setCls] = useState("capital");
  const { data, error } = useApi<Movement>(withParams("/reports/movement", { run_id: runId, exposure_class: cls }));
  if (!data) return <Loading error={error} />;
  const { run } = data;
  return (
    <Page title="Reconciliation" run={run} actions={<Exports run={run} table="reconciliation" />}
      intro={`Allowance movement (IFRS 7 roll-forward) from the opening run ${run.opening_run_id ?? "–"} (${run.opening_date ?? "–"}) and the P&L identity: charge = write-offs + closing − opening − recoveries. A difference blocks the run.`}>
      <Card title="P&L identity by class">
        <table className="w-full text-sm" data-testid="identity">
          <thead><tr>{["Class", "Opening", "Closing", "Write-offs", "Recoveries", "P&L charge", "Difference", "Status"].map((h) => <th key={h} className={`p-1 text-ink-2 ${h === "Class" ? "text-left" : "text-right"}`}>{h}</th>)}</tr></thead>
          <tbody>{data.reconciliation.map((r) => (
            <tr key={String(r.exposure_class)} className="border-t border-line">
              <td className="p-1">{label(String(r.exposure_class))}</td>
              {["opening_m", "closing_m", "write_offs_m", "recoveries_m", "pnl_charge_m"].map((k) => <td key={k} className="num p-1 text-right"><Num v={Number(r[k]) * 1e6} run={run} digits={2} /></td>)}
              <td className="num p-1 text-right"><Num v={Number(r.difference_cents) / 100} run={run} digits={2} /></td>
              <td className="p-1 text-right"><Status ok={r.status === "reconciled"}>{String(r.status)}</Status></td>
            </tr>
          ))}</tbody>
        </table>
      </Card>
      <Card title="Allowance movement by class"><MovementTable rows={data.movement} run={run} testId="movement" /></Card>
      <Card title="Movement by stage">
        <select value={cls} onChange={(e) => setCls(e.target.value)} className="mb-2 rounded border border-line bg-page px-2 py-1 text-sm" aria-label="class for stage view">
          {Object.keys(CLASS_LABELS).filter((k) => k !== "merchant_liability_economic").map((k) => <option key={k} value={k}>{label(k)}</option>)}
        </select>
        <MovementTable rows={data.by_stage} run={run} testId="movement-by-stage" />
      </Card>
    </Page>
  );
}
