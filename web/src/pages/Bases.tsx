import { useMemo } from "react";
import { Link } from "react-router-dom";
import type { ColumnDef } from "@tanstack/react-table";
import { useApi, withParams, type Row, type WithRun } from "../api";
import { Chart } from "../components/Chart";
import { barMark, baseOption, useTokens } from "../components/chartTheme";
import { Num } from "../components/Num";
import { Table } from "../components/Table";
import { Card, Loading, Page, Tile } from "../components/ui";
import { useRunId, useRunLink } from "../context";
import { label, short } from "../format";

type ClassRow = { exposure_class: string; ifrs9_eur: number; us_gaap_eur: number; difference_eur: number; overlay_eur: number; driver: string };
type Charge = { opening_date: string; ifrs9_eur: number; us_gaap_eur: number; write_offs_eur: number; recoveries_eur: number; opening_ifrs9_eur: number; opening_us_gaap_eur: number };
type Settings = {
  forecast_period_days: number; reversion_period_days: number; zero_loss_fi_types: string[];
  cash_contractual_life_days: number; unconditionally_cancellable_commitments: string[]; asc450_probable_events: string[];
};
type Bases = WithRun & {
  available: boolean;
  by_class?: ClassRow[];
  totals?: { ifrs9_eur: number; us_gaap_eur: number; difference_eur: number };
  charge?: Charge | null;
  capital_by_stage?: Row[];
  liability?: { ias37_merchants: number; ias37_provision_eur: number; asc450_merchants: number; asc450_accrual_eur: number; names: Row[] };
  settings?: Settings;
};

const INTRO =
  "The same run valued under both accounting standards: IFRS 9 and US GAAP, whose credit-loss model is CECL (current expected credit loss, ASC 326). " +
  "Same data, probabilities of default, loss rates and scenarios; only the rules differ. US GAAP has no stages: every asset carries lifetime expected loss from the day it is booked, " +
  "and after a one-year forecast the default probability reverts to its long-run level.";

export default function Bases() {
  const runId = useRunId();
  const link = useRunLink();
  const t = useTokens();
  const { data, error } = useApi<Bases>(withParams("/bases/comparison", { run_id: runId }));
  const chart = useMemo(() => {
    if (!data?.by_class) return null;
    const rows = data.by_class.filter((r) => r.ifrs9_eur || r.us_gaap_eur);
    return {
      ...baseOption(t),
      legend: { top: 0, textStyle: { color: t.ink2 } },
      tooltip: { ...(baseOption(t).tooltip as object), trigger: "axis", valueFormatter: (v: number) => `€${v.toFixed(2)}m` },
      xAxis: {
        ...(baseOption(t).xAxis as object), type: "category", data: rows.map((r) => short(r.exposure_class)),
        axisLabel: { ...((baseOption(t).xAxis as { axisLabel?: object }).axisLabel ?? {}), interval: 0, width: 80, overflow: "break" },
      },
      yAxis: { ...(baseOption(t).yAxis as object), type: "value" },
      series: [
        { name: "IFRS 9", type: "bar", ...barMark(t), itemStyle: { ...barMark(t).itemStyle, color: t.series[0] }, data: rows.map((r) => r.ifrs9_eur / 1e6) },
        { name: "US GAAP", type: "bar", ...barMark(t), itemStyle: { ...barMark(t).itemStyle, color: t.series[1] }, data: rows.map((r) => r.us_gaap_eur / 1e6) },
      ],
    };
  }, [data, t]);
  if (!data) return <Loading error={error} />;
  const { run } = data;
  if (!data.available || !data.by_class || !data.totals || !data.liability || !data.settings) {
    return (
      <Page title="IFRS 9 vs US GAAP" run={run} intro={INTRO}>
        <Card><p className="text-sm text-ink-2">This run has no US GAAP results: its parameter set predates the US GAAP basis.</p></Card>
      </Page>
    );
  }
  const { totals, charge, liability, settings } = data;
  const classCols: ColumnDef<ClassRow, unknown>[] = [
    { header: "Exposure class", accessorKey: "exposure_class", cell: (c) => label(String(c.getValue())) },
    { header: "IFRS 9 allowance", accessorKey: "ifrs9_eur", meta: { num: true }, cell: (c) => <Num v={Number(c.getValue())} run={run} /> },
    { header: "US GAAP allowance", accessorKey: "us_gaap_eur", meta: { num: true }, cell: (c) => <Num v={Number(c.getValue())} run={run} /> },
    { header: "Difference", accessorKey: "difference_eur", meta: { num: true }, cell: (c) => <Num v={Number(c.getValue())} run={run} /> },
    { header: "What drives it", accessorKey: "driver" },
  ];
  const capCols: ColumnDef<Row, unknown>[] = [
    { header: "IFRS 9 stage", accessorKey: "ifrs9_stage" },
    { header: "Advances", accessorKey: "advances", meta: { num: true } },
    { header: "Exposure", accessorKey: "ead_eur", meta: { num: true }, cell: (c) => <Num v={Number(c.getValue())} run={run} /> },
    { header: "IFRS 9 allowance", accessorKey: "ifrs9_eur", meta: { num: true }, cell: (c) => <Num v={Number(c.getValue())} run={run} /> },
    { header: "US GAAP allowance", accessorKey: "us_gaap_eur", meta: { num: true }, cell: (c) => <Num v={Number(c.getValue())} run={run} /> },
  ];
  const liabCols: ColumnDef<Row, unknown>[] = [
    { header: "Merchant", accessorKey: "name", cell: (c) => <Link className="text-accent" to={link(`/merchants/${String(c.row.original.merchant_id)}`)}>{String(c.getValue())}</Link> },
    { header: "Credit event", accessorKey: "credit_event", cell: (c) => label(String(c.getValue() ?? "–")) },
    { header: "IAS 37 provision", accessorKey: "ias37_provision_eur", meta: { num: true }, cell: (c) => <Num v={Number(c.getValue())} run={run} /> },
    { header: "ASC 450 accrual", accessorKey: "asc450_accrual_eur", meta: { num: true }, cell: (c) => <Num v={Number(c.getValue())} run={run} /> },
  ];
  return (
    <Page title="IFRS 9 vs US GAAP" run={run} intro={INTRO}>
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Tile label="Allowance, IFRS 9"><Num v={totals.ifrs9_eur} run={run} /></Tile>
        <Tile label="Allowance, US GAAP"><Num v={totals.us_gaap_eur} run={run} /></Tile>
        <Tile label="Difference (US GAAP − IFRS 9)" note={`${((totals.difference_eur / totals.ifrs9_eur) * 100).toFixed(1)}% of the IFRS 9 allowance`}>
          <Num v={totals.difference_eur} run={run} />
        </Tile>
        <Tile label="P&L charge, US GAAP" note={charge ? `IFRS 9: ${(charge.ifrs9_eur / 1e6).toFixed(2)}m since ${charge.opening_date}` : "Needs a closing run with an opening run"}>
          {charge ? <Num v={charge.us_gaap_eur} run={run} /> : "–"}
        </Tile>
      </div>
      <Card title="Allowance by exposure class (€m), including overlays">{chart && <Chart option={chart} height={260} label="Allowance by class under IFRS 9 and US GAAP" />}</Card>
      <Card title="By exposure class"><Table data={data.by_class} columns={classCols} testId="bases-by-class" /></Card>
      {charge && (
        <Card title="P&L credit-loss charge for the period">
          <p className="mb-2 text-sm text-ink-2">
            Charge = write-offs + closing allowance − opening allowance − recoveries, on each basis. Write-offs ({(charge.write_offs_eur / 1e6).toFixed(2)}m) and
            recoveries are the same; the bases differ only in the allowance at each end of the period.
          </p>
          <table className="w-full text-sm" data-testid="bases-charge">
            <thead><tr className="text-left text-ink-2"><th className="p-1"></th><th className="p-1 text-right">IFRS 9</th><th className="p-1 text-right">US GAAP</th></tr></thead>
            <tbody>
              <tr className="border-t border-line"><td className="p-1">Opening allowance (model, {charge.opening_date})</td><td className="p-1 text-right"><Num v={charge.opening_ifrs9_eur} run={run} /></td><td className="p-1 text-right"><Num v={charge.opening_us_gaap_eur} run={run} /></td></tr>
              <tr className="border-t border-line font-semibold"><td className="p-1">P&L charge</td><td className="p-1 text-right"><Num v={charge.ifrs9_eur} run={run} /></td><td className="p-1 text-right"><Num v={charge.us_gaap_eur} run={run} /></td></tr>
            </tbody>
          </table>
        </Card>
      )}
      <Card title="Capital book by IFRS 9 stage">
        <p className="mb-2 text-sm text-ink-2">
          Stage 1 advances carry 12 months of expected loss under IFRS 9 and their whole remaining life under US GAAP, so the gap is only as large as the
          life beyond 12 months: short advances that repay within a year come out the same. Stages 2 and 3 are lifetime on both bases, but US GAAP
          reverts to long-run default rates after {settings.forecast_period_days} days, which lowers long-dated stage 2 advances when the forecast is adverse.
        </p>
        <Table data={data.capital_by_stage ?? []} columns={capCols} testId="bases-capital" />
      </Card>
      <Card title="Merchant potential liability: provision against accrual">
        <p className="mb-2 text-sm text-ink-2">
          IAS 37 books a provision when an outflow is more likely than not ({liability.ias37_merchants} merchants, <Num v={liability.ias37_provision_eur} run={run} />).
          US GAAP (ASC 450) accrues only when a loss is likely to occur — insolvency — and, with no better estimate, at the low end of the range
          ({liability.asc450_merchants} merchants, <Num v={liability.asc450_accrual_eur} run={run} />). The economic expected loss is the same on both bases.
        </p>
        <Table data={liability.names} columns={liabCols} testId="bases-liability" />
      </Card>
      <Card title="Assumptions behind the US GAAP basis">
        <ul className="list-disc space-y-1 pl-5 text-sm text-ink-2">
          <li>Forecast period {settings.forecast_period_days} days, then straight-line reversion over {settings.reversion_period_days} days to the long-run default probability.</li>
          <li>Merchant cash advances are financial assets at amortized cost in scope of CECL (an accounting-policy assumption).</li>
          <li>Undrawn Capital offers can be withdrawn unconditionally, so they carry no allowance.</li>
          <li>No low-credit-risk exemption. Zero-loss expectation for: {settings.zero_loss_fi_types.map((x) => label(x).toLowerCase()).join(", ")}. Other bank cash runs over a {settings.cash_contractual_life_days}-day contractual life.</li>
          <li>Probability-weighted scenarios and overlays apply to both bases unchanged.</li>
        </ul>
      </Card>
    </Page>
  );
}
