import { Link, useParams, useSearchParams } from "react-router-dom";
import type { ColumnDef } from "@tanstack/react-table";
import { useApi, withParams, type Row, type WithRun } from "../api";
import { Num } from "../components/Num";
import { Table } from "../components/Table";
import { Card, Loading, Page, Tile } from "../components/ui";
import { useRunId, useRunLink } from "../context";
import { label } from "../format";

type Drill = WithRun & { count: number; ecl_eur: number; ead_eur: number; rows: Row[] };

export default function ClassDrill() {
  const { cls = "" } = useParams();
  const [sp, setSp] = useSearchParams();
  const stage = sp.get("stage");
  const runId = useRunId();
  const link = useRunLink();
  const { data, error } = useApi<Drill>(
    withParams("/portfolio/ecl", { exposure_class: cls, run_id: runId, stage, limit: 200 }),
  );
  if (!data) return <Loading error={error} />;
  const { run } = data;
  const columns: ColumnDef<Row, unknown>[] = [
    { header: "Exposure", accessorKey: "exposure_id" },
    {
      header: "Merchant", accessorKey: "merchant_name",
      cell: (c) => c.row.original.merchant_id
        ? <Link className="text-accent" to={link(`/merchants/${String(c.row.original.merchant_id)}`)}>{String(c.getValue())}</Link>
        : "–",
    },
    { header: "Stage", accessorKey: "stage", cell: (c) => (c.getValue() ?? "–") as string },
    { header: "Probability of default", accessorKey: "pd", meta: { num: true }, cell: (c) => <Num v={Number(c.getValue())} run={run} kind="pct" digits={2} /> },
    { header: "Loss given default", accessorKey: "lgd", meta: { num: true }, cell: (c) => <Num v={Number(c.getValue())} run={run} kind="pct" digits={0} /> },
    { header: "Exposure at default", accessorKey: "ead_eur", meta: { num: true }, cell: (c) => <Num v={Number(c.getValue())} run={run} /> },
    { header: "ECL", accessorKey: "ecl_eur", meta: { num: true }, cell: (c) => <Num v={Number(c.getValue())} run={run} /> },
  ];
  const stages = cls === "capital" || cls === "issuing_negative_balances" || cls === "undrawn_capital_offers";
  return (
    <Page title={label(cls)} run={run} intro="Largest exposures by expected credit loss (top 200). Click a merchant for its full picture.">
      <div className="grid grid-cols-3 gap-3">
        <Tile label="Exposures"><Num v={data.count} run={run} kind="count" /></Tile>
        <Tile label="Exposure at default"><Num v={data.ead_eur} run={run} /></Tile>
        <Tile label="Model ECL"><Num v={data.ecl_eur} run={run} /></Tile>
      </div>
      {stages && (
        <div className="flex gap-2 text-sm">
          {["", "1", "2", "3"].map((s) => (
            <button key={s} onClick={() => { if (s) sp.set("stage", s); else sp.delete("stage"); setSp(sp); }}
              className={`rounded border border-line px-3 py-1 ${stage === (s || null) ? "bg-accent text-white" : ""}`}>
              {s ? `Stage ${s}` : "All stages"}
            </button>
          ))}
        </div>
      )}
      <Card><Table data={data.rows} columns={columns} testId="class-exposures" /></Card>
    </Page>
  );
}
