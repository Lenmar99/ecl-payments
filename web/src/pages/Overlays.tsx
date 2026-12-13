import { useState } from "react";
import type { ColumnDef } from "@tanstack/react-table";
import { request, useApi, withParams, type Row, type WithRun } from "../api";
import { Num } from "../components/Num";
import { Table } from "../components/Table";
import { Card, Loading, Page } from "../components/ui";
import { useCan, useRunId, useUser } from "../context";
import { CLASS_LABELS, label } from "../format";

export default function Overlays() {
  const runId = useRunId();
  const [version, setVersion] = useState(0);
  const summary = useApi<WithRun>(withParams("/portfolio/summary", { run_id: runId }));
  const list = useApi<Row[]>("/overlays", version);
  const { user } = useUser();
  const canApprove = useCan("approve_overlay");
  const canPropose = useCan("propose_overlay");
  const [msg, setMsg] = useState<string | null>(null);
  const [form, setForm] = useState({ exposure_class: "capital", segment: "", amount_eur: 0, rationale: "", effective_date: "", expiry_date: "" });
  const run = summary.data?.run;
  if (!run || !list.data) return <Loading error={summary.error ?? list.error} />;
  const act = async (id: number, action: string) => {
    setMsg(null);
    try {
      await request(`/overlays/${id}/${action}`, { method: "POST" });
      setVersion((v) => v + 1);
    } catch (e) { setMsg(String(e instanceof Error ? e.message : e)); }
  };
  const propose = async () => {
    setMsg(null);
    try {
      await request("/overlays", { method: "POST", body: JSON.stringify({ ...form, segment: form.segment || null }) });
      setVersion((v) => v + 1);
    } catch (e) { setMsg(String(e instanceof Error ? e.message : e)); }
  };
  const cols: ColumnDef<Row, unknown>[] = [
    { header: "Class", accessorKey: "exposure_class", cell: (c) => label(String(c.getValue())) },
    { header: "Segment", accessorKey: "segment", cell: (c) => label(String(c.getValue() ?? "–")) },
    { header: "Amount", accessorKey: "amount_eur", meta: { num: true }, cell: (c) => <Num v={Number(c.getValue())} run={run} /> },
    { header: "Owner", accessorKey: "owner" },
    { header: "Approver", accessorKey: "approver", cell: (c) => (c.getValue() ?? "–") as string },
    { header: "Effective", accessorKey: "effective_date" },
    { header: "Expires", accessorKey: "expiry_date" },
    { header: "Status", accessorKey: "status" },
    { header: "Rationale", accessorKey: "rationale", cell: (c) => <span className="block min-w-[18rem] max-w-md whitespace-normal text-xs">{String(c.getValue())}</span> },
    {
      header: "", id: "actions",
      cell: (c) => c.row.original.status === "proposed" && canApprove && c.row.original.owner !== user ? (
        <span className="flex gap-1">
          <button className="rounded border border-line px-2 text-xs" onClick={() => act(Number(c.row.original.overlay_id), "approve")}>Approve</button>
          <button className="rounded border border-line px-2 text-xs" onClick={() => act(Number(c.row.original.overlay_id), "reject")}>Reject</button>
        </span>
      ) : null,
    },
  ];
  return (
    <Page title="Overlays" run={run}
      intro="Post-model adjustments for risks the model cannot see yet. Each has an owner, a rationale, an amount and an expiry, needs approval by someone other than its owner, and is reported separately from model ECL. Every action is written to the audit log.">
      <p className="text-sm text-ink-2">Acting as {user}. {canApprove ? "You can approve or reject overlays proposed by others." : canPropose ? "You can propose overlays; someone with the approver role must approve them." : "Read only."}</p>
      {msg && <p role="alert" className="text-sm text-critical">{msg}</p>}
      <Card title="Overlay register"><Table data={list.data} columns={cols} testId="overlays" /></Card>
      {canPropose && <Card title="Propose an overlay (you will be the owner)">
        <div className="grid gap-2 text-sm md:grid-cols-3">
          <label>Class<select value={form.exposure_class} onChange={(e) => setForm({ ...form, exposure_class: e.target.value })} className="mt-1 w-full rounded border border-line bg-page px-2 py-1">
            {Object.keys(CLASS_LABELS).map((k) => <option key={k} value={k}>{label(k)}</option>)}</select></label>
          <label>Segment<input value={form.segment} onChange={(e) => setForm({ ...form, segment: e.target.value })} className="mt-1 w-full rounded border border-line bg-page px-2 py-1" /></label>
          <label>Amount (EUR)<input type="number" value={form.amount_eur} onChange={(e) => setForm({ ...form, amount_eur: Number(e.target.value) })} className="mt-1 w-full rounded border border-line bg-page px-2 py-1" /></label>
          <label>Effective<input type="date" value={form.effective_date} onChange={(e) => setForm({ ...form, effective_date: e.target.value })} className="mt-1 w-full rounded border border-line bg-page px-2 py-1" /></label>
          <label>Expires<input type="date" value={form.expiry_date} onChange={(e) => setForm({ ...form, expiry_date: e.target.value })} className="mt-1 w-full rounded border border-line bg-page px-2 py-1" /></label>
          <label className="md:col-span-3">Rationale<textarea value={form.rationale} onChange={(e) => setForm({ ...form, rationale: e.target.value })} className="mt-1 w-full rounded border border-line bg-page px-2 py-1" /></label>
        </div>
        <button onClick={propose} className="mt-3 rounded bg-accent px-3 py-1.5 text-sm text-white">Propose</button>
      </Card>}
    </Page>
  );
}
