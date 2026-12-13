import { useMemo } from "react";
import type { ColumnDef } from "@tanstack/react-table";
import { useApi, withParams, type Row, type WithRun } from "../api";
import { Chart } from "../components/Chart";
import { barMark, baseOption, useTokens } from "../components/chartTheme";
import { Num } from "../components/Num";
import { Table } from "../components/Table";
import { Card, Loading, Page } from "../components/ui";
import { useRunId } from "../context";
import { label } from "../format";

type Cps = WithRun & { counterparties: Row[]; by_rating: { rating: string; exposure_eur: number; ecl_eur: number }[] };
const ORDER = ["AAA", "AA+", "AA", "AA-", "A+", "A", "A-", "BBB+", "BBB", "BBB-", "BB+", "BB", "BB-", "B"];

export default function Counterparties() {
  const runId = useRunId();
  const t = useTokens();
  const { data, error } = useApi<Cps>(withParams("/counterparties", { run_id: runId }));
  const chart = useMemo(() => {
    if (!data) return null;
    const rows = [...data.by_rating].sort((a, b) => ORDER.indexOf(a.rating) - ORDER.indexOf(b.rating));
    return {
      ...baseOption(t),
      tooltip: { ...(baseOption(t).tooltip as object), trigger: "axis", valueFormatter: (v: number) => `€${v.toFixed(2)}bn` },
      xAxis: { ...(baseOption(t).xAxis as object), type: "category", data: rows.map((r) => r.rating) },
      yAxis: { ...(baseOption(t).yAxis as object), type: "value" },
      series: [{ type: "bar", ...barMark(t), itemStyle: { ...barMark(t).itemStyle, color: t.series[0] }, data: rows.map((r) => r.exposure_eur / 1e9) }],
    };
  }, [data, t]);
  if (!data) return <Loading error={error} />;
  const { run } = data;
  const cols: ColumnDef<Row, unknown>[] = [
    { header: "Counterparty", accessorKey: "name" },
    { header: "Type", accessorKey: "fi_type", cell: (c) => label(String(c.getValue())) },
    { header: "Rating", accessorKey: "rating" },
    { header: "Stage", accessorKey: "stage", meta: { num: true } },
    { header: "Cash", accessorKey: "cash_eur", meta: { num: true }, cell: (c) => <Num v={c.getValue() as number | null} run={run} /> },
    { header: "Settlement receivables", accessorKey: "settlement_eur", meta: { num: true }, cell: (c) => <Num v={c.getValue() as number | null} run={run} /> },
    { header: "Share of exposure", accessorKey: "share", meta: { num: true }, cell: (c) => <Num v={Number(c.getValue())} run={run} kind="pct" /> },
    { header: "ECL", accessorKey: "ecl_eur", meta: { num: true }, cell: (c) => <Num v={Number(c.getValue())} run={run} digits={2} /> },
  ];
  return (
    <Page title="Counterparties" run={run}
      intro="Cash at central and commercial banks and settlement receivables from schemes and partners. Rating-based default probability; investment grade (BBB- or better) stays in stage 1 under the low-credit-risk exemption; central banks carry no loss.">
      <Card title="Exposure by external rating (€bn)">{chart && <Chart option={chart} height={240} label="Exposure by rating" />}</Card>
      <Card title="Banks and partners (concentration)"><Table data={data.counterparties} columns={cols} testId="counterparties" /></Card>
    </Page>
  );
}
