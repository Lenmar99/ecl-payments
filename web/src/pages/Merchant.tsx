import { useMemo } from "react";
import { useParams } from "react-router-dom";
import type { ColumnDef } from "@tanstack/react-table";
import { useApi, withParams, type Row, type WithRun } from "../api";
import { Chart } from "../components/Chart";
import { barMark, baseOption, useTokens } from "../components/chartTheme";
import { Num } from "../components/Num";
import { Table } from "../components/Table";
import { Card, Loading, Page, Tile } from "../components/ui";
import { useRunId } from "../context";
import { label } from "../format";

type Detail = WithRun & {
  merchant: Row;
  liability: Row | null;
  methods: { payment_method: string; undelivered_eur: number; chargebacks_eur: number; refunds_eur: number }[];
  exposures: Row[];
  pd_history: Row[];
  write_offs: Row[];
};

export default function Merchant() {
  const { id = "" } = useParams();
  const runId = useRunId();
  const t = useTokens();
  const { data, error } = useApi<Detail>(withParams(`/merchants/${id}`, { run_id: runId }));

  const waterfall = useMemo(() => {
    const l = data?.liability;
    if (!l) return null;
    const gross = Number(l.gead_eur) / 1e6;
    const steps: [string, number][] = [
      ["Payables held", Number(l.payables_eur) / 1e6],
      ["Deposit", Number(l.deposit_eur) / 1e6],
      ["Guarantees and letters of credit", Number(l.guarantees_lc_eur) / 1e6],
      ["Settlements withheld", Number(l.withheld_eur) / 1e6],
    ];
    const cats = ["Gross exposure", ...steps.map((s) => s[0]), "Net exposure"];
    const base: number[] = [0];
    const delta: (number | null)[] = [gross];
    let level = gross;
    for (const [, v] of steps) {
      const used = Math.min(v, Math.max(level, 0));
      level -= used;
      base.push(level);
      delta.push(used);
    }
    const net = Number(l.nead_eur) / 1e6;
    base.push(0);
    delta.push(net);
    const total = (i: number) => i === 0 || i === cats.length - 1;
    return {
      ...baseOption(t),
      grid: { left: 8, right: 16, top: 24, bottom: 8, containLabel: true },
      legend: { show: false },
      tooltip: { ...(baseOption(t).tooltip as object), trigger: "axis",
        formatter: (ps: { dataIndex: number; seriesName: string; value: number }[]) => {
          const p = ps.find((x) => x.seriesName === "value");
          return p ? `${cats[p.dataIndex]}: €${p.value.toFixed(2)}m` : "";
        } },
      xAxis: { ...(baseOption(t).xAxis as object), type: "category", data: cats, axisLabel: { color: t.muted, fontSize: 11, interval: 0, width: 90, overflow: "break" } },
      yAxis: { ...(baseOption(t).yAxis as object), type: "value" },
      series: [
        { name: "base", type: "bar", stack: "w", silent: true, itemStyle: { color: "transparent" }, data: base },
        { name: "value", type: "bar", stack: "w", ...barMark(t),
          data: delta.map((v, i) => ({ value: v, itemStyle: { ...barMark(t).itemStyle, borderRadius: 4, color: total(i) ? t.series[0] : t.neutral } })),
          label: { show: true, position: "top", color: t.ink2, fontSize: 11, formatter: (p: { value: number; dataIndex: number }) =>
            total(p.dataIndex) ? `€${p.value.toFixed(1)}m` : p.value ? `−€${p.value.toFixed(1)}m` : "" } },
      ],
    };
  }, [data, t]);

  const methods = useMemo(() => {
    if (!data || !data.methods.length) return null;
    const parts = [["undelivered_eur", "Undelivered goods"], ["chargebacks_eur", "Chargebacks"], ["refunds_eur", "Refunds"]] as const;
    return {
      ...baseOption(t),
      tooltip: { ...(baseOption(t).tooltip as object), trigger: "axis", valueFormatter: (v: number) => `€${v.toFixed(2)}m` },
      grid: { left: 8, right: 16, top: 52, bottom: 8, containLabel: true },
      xAxis: { ...(baseOption(t).xAxis as object), type: "category", data: data.methods.map((m) => label(m.payment_method)) },
      yAxis: { ...(baseOption(t).yAxis as object), type: "value" },
      series: parts.map(([k, name], i) => ({
        name, type: "bar", stack: "g", ...barMark(t),
        itemStyle: { ...barMark(t).itemStyle, color: t.series[i], borderRadius: i === parts.length - 1 ? [4, 4, 0, 0] : 0 },
        data: data.methods.map((m) => m[k] / 1e6),
      })),
    };
  }, [data, t]);

  if (!data) return <Loading error={error} />;
  const { run, merchant: m, liability: l } = data;
  const expCols: ColumnDef<Row, unknown>[] = [
    { header: "Class", accessorKey: "exposure_class", cell: (c) => label(String(c.getValue())) },
    { header: "Exposure", accessorKey: "exposure_id" },
    { header: "Stage", accessorKey: "stage", cell: (c) => (c.getValue() ?? "–") as string },
    { header: "Exposure at default", accessorKey: "ead_eur", meta: { num: true }, cell: (c) => <Num v={Number(c.getValue())} run={run} /> },
    { header: "ECL", accessorKey: "ecl_eur", meta: { num: true }, cell: (c) => <Num v={Number(c.getValue())} run={run} /> },
  ];
  return (
    <Page title={String(m.name)} run={run}
      intro={`${label(String(m.merchant_category))} · ${label(String(m.pillar))} · ${label(String(m.region))} · ${label(String(m.size_tier))} · internal rating ${String(m.internal_rating)} · account ${String(m.account_status)}${m.credit_event ? ` · ${label(String(m.credit_event))}` : ""}${m.watchlist_flag ? " · on watchlist" : ""}`}>
      {l ? (
        <>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
            <Tile label="Net exposure (base)"><Num v={Number(l.nead_eur)} run={run} /></Tile>
            <Tile label="Net exposure (severe)"><Num v={Number(l.nead_severe_eur)} run={run} /></Tile>
            <Tile label="Expected loss" note={`default probability ${(Number(l.pd_horizon) * 100).toFixed(3)}% over ${String(l.horizon_days)} days`}>
              <Num v={Number(l.el_eur)} run={run} />
            </Tile>
            <Tile label="Expected loss vs take rate" note="basis points of volume over the exposure window">
              <Num v={Number(l.el_bps_of_volume)} run={run} kind="bps" /> / <Num v={Number(l.take_rate_bps)} run={run} kind="bps" />
            </Tile>
            <Tile label="Deposit: required / held"><Num v={Number(l.required_deposit_eur)} run={run} /> / <Num v={Number(l.deposit_eur)} run={run} /></Tile>
          </div>
          <Card title="Gross-to-net exposure at default (base scenario, €m)">
            {waterfall && <Chart option={waterfall} height={300} label="Gross to net exposure waterfall" />}
            <p className="mt-2 text-xs text-muted" data-testid="waterfall-caption">
              Gross <Num v={Number(l.gead_eur)} run={run} /> less payables, deposit, guarantees and withheld settlements = net <Num v={Number(l.nead_eur)} run={run} />.
              {l.probable_outflow ? <> IAS 37 provision booked: <Num v={Number(l.ias37_provision_eur)} run={run} />.</> : " No IAS 37 provision (outflow not probable)."}
            </p>
          </Card>
          <div className="grid gap-4 lg:grid-cols-2">
            <Card title="Gross exposure by payment method (€m)">
              {methods && <Chart option={methods} height={240} label="Gross exposure by payment method" />}
            </Card>
            <Card title="Early-warning flags">
              {(l.flags as string[]).length
                ? <ul className="list-inside list-disc text-sm">{(l.flags as string[]).map((f) => <li key={f}>{label(f)}</li>)}</ul>
                : <p className="text-sm text-muted">No flags raised.</p>}
              <h3 className="mb-1 mt-4 text-xs font-semibold text-ink-2">Default probability history (exposure window)</h3>
              <ul className="text-sm">
                {data.pd_history.map((h) => (
                  <li key={String(h.run_id)}>{String(h.reporting_date)}: {(Number(h.pd_horizon) * 100).toFixed(3)}% · run {String(h.run_id)}</li>
                ))}
              </ul>
            </Card>
          </div>
        </>
      ) : (
        <Card><p className="text-sm text-muted">No merchant liability result for this merchant in this run.</p></Card>
      )}
      <Card title="Other exposures to this merchant (IFRS 9)">
        <Table data={data.exposures} columns={expCols} testId="merchant-exposures" />
      </Card>
      {data.write_offs.length > 0 && (
        <Card title="Write-offs">
          <ul className="text-sm">
            {data.write_offs.map((w, i) => (
              <li key={i}>{String(w.write_off_date)} · {label(String(w.exposure_class))} · {label(String(w.reason))} · <Num v={Number(w.amount_eur)} run={run} /></li>
            ))}
          </ul>
        </Card>
      )}
    </Page>
  );
}
