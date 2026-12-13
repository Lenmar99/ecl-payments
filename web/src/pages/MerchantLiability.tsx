import { useMemo } from "react";
import { Link, useNavigate } from "react-router-dom";
import type { ColumnDef } from "@tanstack/react-table";
import { useApi, withParams, type Row, type WithRun } from "../api";
import { Chart } from "../components/Chart";
import { baseOption, useTokens } from "../components/chartTheme";
import { Exports } from "../components/Exports";
import { Num } from "../components/Num";
import { Table } from "../components/Table";
import { Card, Loading, Page, Tile } from "../components/ui";
import { useRunId, useRunLink } from "../context";
import { label } from "../format";

type Liability = WithRun & {
  totals: Record<string, number>;
  top: Row[];
  heatmap: { merchant_category: string; region: string; nead_eur: number }[];
  shortfall: Row[];
};

export default function MerchantLiability() {
  const runId = useRunId();
  const link = useRunLink();
  const nav = useNavigate();
  const t = useTokens();
  const { data, error } = useApi<Liability>(withParams("/merchants", { run_id: runId, limit: 50 }));

  const heat = useMemo(() => {
    if (!data) return null;
    const cats = [...new Set(data.heatmap.map((h) => h.merchant_category))];
    const regions = [...new Set(data.heatmap.map((h) => h.region))];
    const values = data.heatmap.map((h) => [regions.indexOf(h.region), cats.indexOf(h.merchant_category), h.nead_eur / 1e9]);
    const max = Math.max(...values.map((v) => v[2]));
    return {
      ...baseOption(t),
      grid: { left: 8, right: 8, top: 8, bottom: 56, containLabel: true },
      tooltip: { ...(baseOption(t).tooltip as object), formatter: (p: { value: number[] }) =>
        `${label(cats[p.value[1]])} · ${label(regions[p.value[0]])}<br/>Net exposure €${p.value[2].toFixed(2)}bn` },
      xAxis: { ...(baseOption(t).xAxis as object), type: "category", data: regions.map(label), splitLine: { show: false } },
      yAxis: { ...(baseOption(t).yAxis as object), type: "category", data: cats.map(label), splitLine: { show: false } },
      visualMap: { min: 0, max, calculable: false, orient: "horizontal", left: "center", bottom: 0,
        inRange: { color: [t.seqLow, t.seqHigh] }, textStyle: { color: t.muted }, formatter: (v: number) => `€${v.toFixed(1)}bn` },
      series: [{ type: "heatmap", data: values, itemStyle: { borderColor: t.surface, borderWidth: 2 },
        label: { show: true, color: t.ink, fontSize: 10, formatter: (p: { value: number[] }) => p.value[2] >= 0.05 ? p.value[2].toFixed(1) : "" } }],
    };
  }, [data, t]);

  if (!data) return <Loading error={error} />;
  const { run, totals } = data;
  const n = (k: string, kind: "eur" | "pct" | "bps" = "eur", digits?: number): ColumnDef<Row, unknown> => ({
    header: label(k.replace(/_eur$/, "")), accessorKey: k, meta: { num: true },
    cell: (c) => <Num v={Number(c.getValue())} run={run} kind={kind} digits={digits} />,
  });
  const name: ColumnDef<Row, unknown> = {
    header: "Merchant", accessorKey: "name",
    cell: (c) => <Link className="text-accent" to={link(`/merchants/${String(c.row.original.merchant_id)}`)}>{String(c.getValue())}</Link>,
  };
  const cols: ColumnDef<Row, unknown>[] = [
    name,
    { header: "Category", accessorKey: "merchant_category", cell: (c) => label(String(c.getValue())) },
    { header: "Rating", accessorKey: "internal_rating", meta: { num: true } },
    { ...n("gead_eur"), header: "Gross exposure" },
    { ...n("nead_eur"), header: "Net exposure" },
    { ...n("el_eur"), header: "Expected loss" },
    { ...n("el_bps_of_volume", "bps", 1), header: "EL (bps of volume)" },
    { ...n("take_rate_bps", "bps", 1), header: "Take rate" },
    { ...n("single_name_utilization", "pct", 0), header: "Limit use" },
    { header: "Early warnings", accessorKey: "flags", cell: (c) => (c.getValue() as string[]).map(label).join(", ") || "–" },
  ];
  const shortCols: ColumnDef<Row, unknown>[] = [
    name,
    { ...n("required_deposit_eur"), header: "Required deposit" },
    { ...n("deposit_eur"), header: "Deposit held" },
    { ...n("deposit_shortfall_eur"), header: "Shortfall" },
  ];
  return (
    <Page title="Merchant liability" run={run} actions={<Exports run={run} table="merchant_liability" />}
      intro="What the acquirer loses if a merchant fails while shoppers can still claim money back: undelivered goods, chargebacks and refunds, net of payables, deposits and guarantees. Economic view: not booked unless an outflow is probable (IAS 37).">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Tile label="Gross exposure at default"><Num v={totals.gead_eur} run={run} /></Tile>
        <Tile label="Net exposure at default"><Num v={totals.nead_eur} run={run} /></Tile>
        <Tile label="Expected loss (economic)"><Num v={totals.el_eur} run={run} /></Tile>
        <Tile label="Deposit shortfall"><Num v={totals.deposit_shortfall_eur} run={run} /></Tile>
      </div>
      <Card title="Top 50 merchants by net exposure">
        <Table data={data.top} columns={cols} onRowClick={(r) => nav(link(`/merchants/${String(r.merchant_id)}`))} testId="top50" />
      </Card>
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Net exposure by merchant category and region (€bn)">
          {heat && <Chart option={heat} height={360} label="Net exposure heat map by category and region" />}
        </Card>
        <Card title="Largest deposit shortfalls">
          <Table data={data.shortfall} columns={shortCols} testId="shortfall" />
        </Card>
      </div>
    </Page>
  );
}
