import { useMemo } from "react";
import { useNavigate } from "react-router-dom";
import type { ColumnDef } from "@tanstack/react-table";
import { useApi, withParams, type Row, type WithRun } from "../api";
import { Chart } from "../components/Chart";
import { barMark, baseOption, useTokens } from "../components/chartTheme";
import { BasisSwitch } from "../components/BasisSwitch";
import { Exports } from "../components/Exports";
import { Num } from "../components/Num";
import { Table } from "../components/Table";
import { Card, Loading, Page, Tile } from "../components/ui";
import { BASIS_NAMES, useBasis, useRunId, useRunLink } from "../context";
import { label, short } from "../format";

type Summary = WithRun & {
  basis: string;
  kpis: Record<string, number | null>;
  by_class: Row[];
  write_off_trend: { half: string; reason: string; eur: number }[];
};

const REASONS = ["business_as_usual", "single_counterparty_event", "legacy_clean_up"];

export default function Overview() {
  const runId = useRunId();
  const { basis } = useBasis();
  const gaap = basis === "us_gaap";
  const name = BASIS_NAMES[basis];
  const { data, error } = useApi<Summary>(withParams("/portfolio/summary", { run_id: runId, basis: gaap ? basis : null }));
  const nav = useNavigate();
  const link = useRunLink();
  const t = useTokens();

  const trend = useMemo(() => {
    if (!data) return null;
    const halves = [...new Set(data.write_off_trend.map((r) => r.half))];
    const value = (h: string, reason: string) =>
      data.write_off_trend.filter((r) => r.half === h && r.reason === reason).reduce((a, r) => a + r.eur, 0) / 1e6;
    return {
      ...baseOption(t),
      tooltip: { ...(baseOption(t).tooltip as object), trigger: "axis", valueFormatter: (v: number) => `€${v.toFixed(2)}m` },
      grid: { left: 8, right: 16, top: 52, bottom: 8, containLabel: true },
      xAxis: { ...(baseOption(t).xAxis as object), type: "category", data: halves },
      yAxis: { ...(baseOption(t).yAxis as object), type: "value" },
      series: REASONS.map((reason, i) => ({
        name: label(reason), type: "bar", stack: "w", ...barMark(t),
        itemStyle: { ...barMark(t).itemStyle, color: t.series[i], borderRadius: i === REASONS.length - 1 ? [4, 4, 0, 0] : 0 },
        data: halves.map((h) => value(h, reason)),
      })),
    };
  }, [data, t]);

  const classBars = useMemo(() => {
    if (!data) return null;
    const rows = data.by_class.filter((r) => r.basis !== "economic").sort((a, b) => Number(a.total_eur) - Number(b.total_eur));
    return {
      ...baseOption(t),
      grid: { left: 8, right: 24, top: 8, bottom: 8, containLabel: true },
      tooltip: { ...(baseOption(t).tooltip as object), trigger: "item", valueFormatter: (v: number) => `€${v.toFixed(2)}m` },
      xAxis: { ...(baseOption(t).xAxis as object), type: "value" },
      yAxis: { ...(baseOption(t).yAxis as object), type: "category", data: rows.map((r) => short(String(r.exposure_class))) },
      series: [{ type: "bar", ...barMark(t, true), itemStyle: { ...barMark(t, true).itemStyle, color: t.series[0] },
        data: rows.map((r) => Number(r.total_eur) / 1e6) }],
    };
  }, [data, t]);

  if (!data) return <Loading error={error} />;
  const { run, kpis } = data;
  const columns: ColumnDef<Row, unknown>[] = [
    { header: "Exposure class", accessorKey: "exposure_class", cell: (c) => label(String(c.getValue())) },
    { header: "Basis", accessorKey: "basis" },
    { header: "Exposures", accessorKey: "exposures", meta: { num: true }, cell: (c) => <Num v={Number(c.getValue())} run={run} kind="count" /> },
    { header: "Exposure at default", accessorKey: "ead_eur", meta: { num: true }, cell: (c) => <Num v={Number(c.getValue())} run={run} /> },
    { header: "Model ECL", accessorKey: "ecl_eur", meta: { num: true }, cell: (c) => <Num v={Number(c.getValue())} run={run} /> },
    { header: "Overlays", accessorKey: "overlay_eur", meta: { num: true }, cell: (c) => <Num v={Number(c.getValue())} run={run} /> },
    { header: "Total", accessorKey: "total_eur", meta: { num: true }, cell: (c) => <Num v={Number(c.getValue())} run={run} /> },
    { header: "Coverage", accessorKey: "coverage", meta: { num: true }, cell: (c) => <Num v={Number(c.getValue())} run={run} kind="pct" digits={2} /> },
  ];
  const drill = (r: Row) => {
    const cls = String(r.exposure_class);
    nav(link(cls === "merchant_liability_economic" ? "/merchant-liability" : `/class/${cls}`));
  };
  return (
    <Page title="Overview" run={run} actions={<><BasisSwitch /><Exports run={run} table="summary" /></>}
      intro={gaap
        ? "US GAAP allowance (current expected credit loss, CECL: lifetime loss for every asset, no stages) and expected loss on merchant potential liability (economic view, not booked). Same data and scenarios as IFRS 9; the IFRS 9 vs US GAAP screen explains the differences. Click a class to drill down."
        : "IFRS 9 allowance (accounting view) and expected loss on merchant potential liability (economic view, not booked). Click a class to drill down; every number links to its run."}>
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Tile label={`Total allowance (${name}, incl. overlays)`}><Num v={kpis.total_allowance_eur} run={run} /></Tile>
        <Tile label="P&L credit-loss charge for the period" note={run.opening_date ? `${run.opening_date} to ${run.reporting_date}` : "needs an opening run"}>
          <Num v={kpis.pnl_charge_eur} run={run} />
        </Tile>
        <Tile label="Credit loss in basis points of volume"><Num v={kpis.credit_loss_bps_of_volume} run={run} kind="bps" digits={2} /></Tile>
        <Tile label="Allowance to write-offs (coverage)"><Num v={kpis.allowance_to_write_offs} run={run} kind="ratio" /></Tile>
        {gaap
          ? <Tile label="Stage 2 share of Capital (exposure)" note="US GAAP has no stages: every advance carries lifetime loss">–</Tile>
          : <Tile label="Stage 2 share of Capital (exposure)"><Num v={kpis.stage2_share_capital} run={run} kind="pct" /></Tile>}
        <Tile label="Net merchant exposure in the top 50 names"><Num v={kpis.top50_share_net_merchant_exposure} run={run} kind="pct" /></Tile>
        <Tile label="Merchant deposit shortfall"><Num v={kpis.deposit_shortfall_eur} run={run} /></Tile>
        {gaap
          ? <Tile label="ASC 450 accrual (likely losses)" note="merchant liability; booked separately from the allowance"><Num v={kpis.ias37_provision_eur} run={run} /></Tile>
          : <Tile label="IAS 37 provision (probable outflows)" note="booked separately from IFRS 9"><Num v={kpis.ias37_provision_eur} run={run} /></Tile>}
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title={`Allowance by exposure class, ${name} (€m)`}>
          {classBars && <Chart option={classBars} height={240} label="Allowance by exposure class" />}
        </Card>
        <Card title="Trade receivable write-offs by half-year (€m)">
          {trend && <Chart option={trend} height={240} label="Write-offs by half-year and reason" />}
        </Card>
      </div>
      <Card title="ECL by exposure class">
        <Table data={data.by_class} columns={columns} onRowClick={drill} testId="ecl-by-class" />
      </Card>
    </Page>
  );
}
