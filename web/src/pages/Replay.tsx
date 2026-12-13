import { useMemo } from "react";
import { Link } from "react-router-dom";
import { useApi } from "../api";
import { Chart } from "../components/Chart";
import { baseOption, useTokens } from "../components/chartTheme";
import { Card, Loading, Status } from "../components/ui";
import { useCurrency } from "../context";
import { label, money, pct } from "../format";

type Point = { as_of: string; grp: string; allowance_eur: number; write_offs_to_date_eur: number };
type Replay = {
  replay_id: string; fx_eur_usd: number; snapshot_id: string; parameter_version: string; parameter_hash: string; from_date: string; to_date: string;
  by_group: Record<string, { opening_allowance_eur: number; closing_allowance_eur: number; write_offs_eur: number; model_charge_eur: number }>;
  baseline: { model_charge_eur: number; reported_eur: number; variance: number };
  stress: { one_off_write_offs_eur: number; reported_eur: number; variance: number };
  reported_basis_total: { replay_eur: number; reported_eur: number; variance: number };
  model_basis: {
    h1_charge_eur: number; provisioned_before_period_eur: number; legacy_share_provisioned_at_opening: number;
    single_counterparty_write_off_date: string; single_counterparty_first_month_end_half_provisioned: string | null;
  };
  timeline: Point[];
};

/** H1 2026 replay: when the model recognises the loss vs recognition at write-off. */
export default function Replay() {
  const { data, error } = useApi<Replay>("/replay");
  const t = useTokens();
  const { currency } = useCurrency();
  const fx = data?.fx_eur_usd ?? 1;
  const chart = useMemo(() => {
    if (!data?.timeline) return null;
    const dates = [...new Set(data.timeline.map((p) => p.as_of))];
    const at = (d: string) => data.timeline.filter((p) => p.as_of === d);
    const open = at(dates[0]).reduce((a, p) => a + p.allowance_eur, 0);
    const model = dates.map((d) => (at(d).reduce((a, p) => a + p.allowance_eur + p.write_offs_to_date_eur, 0) - open) / 1e6);
    const writeOff = dates.map((d) => at(d).reduce((a, p) => a + p.write_offs_to_date_eur, 0) / 1e6);
    const single = dates.map((d) => (at(d).find((p) => p.grp === "single_counterparty_event")?.allowance_eur ?? 0) / 1e6);
    return {
      ...baseOption(t),
      legend: { ...(baseOption(t).legend as object), data: ["Model charge to date", "Recognised at write-off", "Allowance on the single counterparty"] },
      tooltip: { ...(baseOption(t).tooltip as object), trigger: "axis", valueFormatter: (v: number) => `€${v.toFixed(2)}m` },
      grid: { left: 8, right: 16, top: 52, bottom: 8, containLabel: true },
      xAxis: { ...(baseOption(t).xAxis as object), type: "category", data: dates },
      yAxis: { ...(baseOption(t).yAxis as object), type: "value" },
      series: [
        { name: "Model charge to date", type: "line", data: model, color: t.series[0], lineStyle: { width: 2 }, symbolSize: 8 },
        { name: "Recognised at write-off", type: "line", data: writeOff, color: t.series[1], lineStyle: { width: 2 }, symbolSize: 8 },
        { name: "Allowance on the single counterparty", type: "line", data: single, color: t.series[2], lineStyle: { width: 2, type: "dashed" }, symbolSize: 8 },
      ],
    };
  }, [data, t]);
  if (!data) return <Loading error={error} />;
  // every amount links to the replay record (parameters and data snapshot it came from)
  const m = (v: number) => (
    <Link to={`/replays/${data.replay_id}`} className="run-link num" data-run-id={data.replay_id}
      title={`From replay ${data.replay_id} (parameters ${data.parameter_version})`}>
      {money(v, currency, fx, 2)}
    </Link>
  );
  const mb = data.model_basis;
  const within = (v: number, tol: number) => Math.abs(v) <= tol;
  return (
    <Card title={`H1 2026 replay: one large counterparty failure and the legacy clean-up (${data.from_date} to ${data.to_date})`}>
      <p className="mb-3 text-sm text-ink-2">
        Trade receivables valued at every month-end. The reported figures recognised these losses when they were written off; the model recognises them when the risk appears.
        Replay {data.replay_id}, parameters {data.parameter_version} ({data.parameter_hash}), data snapshot {data.snapshot_id}.
      </p>
      <div className="overflow-x-auto">
        <table className="w-full text-sm" data-testid="replay-summary">
          <thead><tr>{["", "Replay", "Reported", "Variance", ""].map((h, i) => <th key={i} className={`p-1 text-ink-2 ${i ? "text-right" : "text-left"}`}>{h}</th>)}</tr></thead>
          <tbody>
            <tr className="border-t border-line"><td className="p-1">Baseline charge per half (model, excluding one-off names)</td>
              <td className="num p-1 text-right">{m(data.baseline.model_charge_eur)}</td><td className="num p-1 text-right">{m(data.baseline.reported_eur)} (H1 2025)</td>
              <td className="num p-1 text-right">{pct(data.baseline.variance)}</td><td className="p-1 text-right"><Status ok={within(data.baseline.variance, 0.2)}>within 20%</Status></td></tr>
            <tr className="border-t border-line"><td className="p-1">Stress: single counterparty + legacy clean-up</td>
              <td className="num p-1 text-right">{m(data.stress.one_off_write_offs_eur)}</td><td className="num p-1 text-right">{m(data.stress.reported_eur)}</td>
              <td className="num p-1 text-right">{pct(data.stress.variance)}</td><td className="p-1 text-right"><Status ok={within(data.stress.variance, 0.05)}>within 5%</Status></td></tr>
            <tr className="border-t border-line font-semibold"><td className="p-1">H1 2026 charge recognised at write-off</td>
              <td className="num p-1 text-right">{m(data.reported_basis_total.replay_eur)}</td><td className="num p-1 text-right">{m(data.reported_basis_total.reported_eur)}</td>
              <td className="num p-1 text-right">{pct(data.reported_basis_total.variance)}</td><td className="p-1 text-right"><Status ok={within(data.reported_basis_total.variance, 0.05)}>within 5%</Status></td></tr>
          </tbody>
        </table>
      </div>
      <ul className="mt-3 list-inside list-disc text-sm">
        <li>Model basis: H1 2026 charge {m(mb.h1_charge_eur)}; {m(mb.provisioned_before_period_eur)} was already provisioned at 31 December 2025 (legacy accounts {pct(mb.legacy_share_provisioned_at_opening, 0)} covered).</li>
        <li>Single counterparty: at least half provisioned by <strong>{mb.single_counterparty_first_month_end_half_provisioned ?? "–"}</strong> (90 days past due, credit-impaired); written off {mb.single_counterparty_write_off_date}.</li>
      </ul>
      {chart && <div className="mt-3"><Chart option={chart} height={280} label="Replay: model charge vs recognition at write-off" /></div>}
      <table className="mt-3 w-full text-sm">
        <thead><tr>{["Names", "Allowance 31 Dec", "Allowance 30 Jun", "Written off", "Model charge H1"].map((h, i) => <th key={h} className={`p-1 text-ink-2 ${i ? "text-right" : "text-left"}`}>{h}</th>)}</tr></thead>
        <tbody>{Object.entries(data.by_group).map(([g, v]) => (
          <tr key={g} className="border-t border-line"><td className="p-1">{label(g)}</td>
            {[v.opening_allowance_eur, v.closing_allowance_eur, v.write_offs_eur, v.model_charge_eur].map((x, i) => <td key={i} className="num p-1 text-right">{m(x)}</td>)}</tr>
        ))}</tbody>
      </table>
    </Card>
  );
}
