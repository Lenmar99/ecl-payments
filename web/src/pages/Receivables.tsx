import { Link } from "react-router-dom";
import type { ColumnDef } from "@tanstack/react-table";
import { useApi, withParams, type Row, type WithRun } from "../api";
import { Num } from "../components/Num";
import { Table } from "../components/Table";
import { Card, Loading, Page, Tile } from "../components/ui";
import { useRunId, useRunLink } from "../context";
import { label } from "../format";

type Matrix = WithRun & {
  matrix: { bucket: string; size_tier: string; balance_eur: number; ecl_eur: number; loss_rate: number; invoices: number }[];
  individual: Row[];
  totals: Record<string, number>;
};
const BUCKETS = ["current", "1-30", "31-60", "61-90", "91-180", "181-365", "365+"];
const TIERS = ["enterprise", "mid_market"];

export default function Receivables() {
  const runId = useRunId();
  const link = useRunLink();
  const { data, error } = useApi<Matrix>(withParams("/receivables/matrix", { run_id: runId }));
  if (!data) return <Loading error={error} />;
  const { run, totals } = data;
  const get = (b: string, s: string) => data.matrix.find((m) => m.bucket === b && m.size_tier === s);
  const maxRate = Math.max(...data.matrix.map((m) => m.loss_rate));
  const shade = (r: number) => `color-mix(in oklab, var(--seq-700) ${Math.round((r / maxRate) * 70)}%, var(--seq-100))`;
  const cols: ColumnDef<Row, unknown>[] = [
    { header: "Merchant", accessorKey: "name", cell: (c) => <Link className="text-accent" to={link(`/merchants/${String(c.row.original.merchant_id)}`)}>{String(c.getValue())}</Link> },
    { header: "Rating", accessorKey: "internal_rating", meta: { num: true } },
    { header: "Invoices", accessorKey: "invoices", meta: { num: true } },
    { header: "Most days past due", accessorKey: "max_dpd", meta: { num: true } },
    { header: "Balance", accessorKey: "balance_eur", meta: { num: true }, cell: (c) => <Num v={Number(c.getValue())} run={run} /> },
    { header: "ECL", accessorKey: "ecl_eur", meta: { num: true }, cell: (c) => <Num v={Number(c.getValue())} run={run} /> },
  ];
  return (
    <Page title="Receivables" run={run}
      intro="Trade receivables (invoiced fees), IFRS 9 simplified approach: lifetime loss through a provision matrix by aging bucket and segment, with a forward-looking factor per scenario. Names above the threshold, on the watchlist or inactive are assessed individually.">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Tile label="Collective balance"><Num v={totals.collective_balance_eur} run={run} /></Tile>
        <Tile label="Collective ECL"><Num v={totals.collective_ecl_eur} run={run} /></Tile>
        <Tile label="Individually assessed balance"><Num v={totals.individual_balance_eur} run={run} /></Tile>
        <Tile label="Individually assessed ECL"><Num v={totals.individual_ecl_eur} run={run} /></Tile>
      </div>
      <Card title="Provision matrix: loss rate (balance) by days past due and segment">
        <div className="overflow-x-auto">
          <table className="w-full text-sm" data-testid="provision-matrix">
            <thead><tr><th className="p-1 text-left text-ink-2">Segment</th>{BUCKETS.map((b) => <th key={b} className="p-1 text-right text-ink-2">{b === "current" ? "Not yet due" : `${b} days`}</th>)}</tr></thead>
            <tbody>
              {TIERS.map((s) => (
                <tr key={s} className="border-t border-line">
                  <td className="p-1 text-ink-2">{label(s)}</td>
                  {BUCKETS.map((b) => {
                    const c = get(b, s);
                    return (
                      <td key={b} className="num p-1 text-right"
                        style={c ? { background: shade(c.loss_rate), color: c.loss_rate / maxRate > 0.5 ? "var(--surface-1)" : undefined } : undefined}>
                        {c ? <><Num v={c.loss_rate} run={run} kind="pct" digits={2} /><div className="text-xs opacity-80"><Num v={c.balance_eur} run={run} /></div></> : "–"}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
      <Card title="Individually assessed names">
        <Table data={data.individual} columns={cols} testId="individual-names" />
      </Card>
    </Page>
  );
}
