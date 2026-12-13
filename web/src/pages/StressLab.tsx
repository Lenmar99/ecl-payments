import { useMemo, useState } from "react";
import { request, useApi, withParams, type Row, type WithRun } from "../api";
import Replay from "./Replay";
import { Chart } from "../components/Chart";
import { barMark, baseOption, useTokens } from "../components/chartTheme";
import { Num } from "../components/Num";
import { Card, Loading, Page, Tile } from "../components/ui";
import { useRunId } from "../context";
import { label } from "../format";

type Stress = WithRun & { by_scenario: Row[] };
type StressRun = {
  stress_id: string; kind: string; base_run_id: string; own_funds_eur: number;
  lines: { exposure_class: string; base_eur: number; stressed_eur: number; increase_eur: number }[];
  increase_ifrs9_eur: number; increase_total_eur: number;
  increase_ifrs9_share_of_own_funds: number; increase_total_share_of_own_funds: number;
};
type Failure = WithRun & {
  name: string; nead_eur: number; nead_severe_eur: number; expected_loss_eur: number;
  downturn_lgd: number; loss_if_fails_eur: number; trade_receivables_at_risk_eur: number;
};
const SCEN = ["upside", "base", "downside", "severe"];

export default function StressLab() {
  const runId = useRunId();
  const t = useTokens();
  const stress = useApi<Stress>(withParams("/stress", { run_id: runId }));
  const top = useApi<{ top: Row[] }>(withParams("/merchants", { run_id: runId, limit: 10 }));
  const [merchant, setMerchant] = useState<string>("");
  const chosen = merchant || (top.data?.top[0] ? String(top.data.top[0].merchant_id) : "");
  const failure = useApi<Failure>(chosen ? withParams(`/stress/single-name/${chosen}`, { run_id: runId }) : null);
  const [cls, setCls] = useState("merchant_liability_economic");
  const [kind, setKind] = useState("sector_shock");
  const [index, setIndex] = useState("airline_index");
  const [points, setPoints] = useState(30);
  const [names, setNames] = useState<string[]>([]);
  const [result, setResult] = useState<StressRun | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const runStress = async () => {
    setBusy(true); setErr(null);
    try {
      const body = {
        kind, run_id: runId,
        merchant_ids: kind === "single_name" ? names.map(Number) : [],
        sector_shocks: kind === "single_name" ? [] : kind === "correlated_downturn" && points === 0 ? [] : [{ index, points }],
      };
      setResult(await request<StressRun>("/stress", { method: "POST", body: JSON.stringify(body) }));
    } catch (e) { setErr(String(e instanceof Error ? e.message : e)); } finally { setBusy(false); }
  };

  const chart = useMemo(() => {
    const row = stress.data?.by_scenario.find((r) => r.exposure_class === cls);
    if (!row) return null;
    return {
      ...baseOption(t),
      tooltip: { ...(baseOption(t).tooltip as object), trigger: "axis", valueFormatter: (v: number) => `€${v.toFixed(2)}m` },
      xAxis: { ...(baseOption(t).xAxis as object), type: "category", data: SCEN.map(label) },
      yAxis: { ...(baseOption(t).yAxis as object), type: "value" },
      series: [{ type: "bar", ...barMark(t), itemStyle: { ...barMark(t).itemStyle, color: t.series[0] }, data: SCEN.map((s) => Number(row[s])) }],
    };
  }, [stress.data, cls, t]);

  if (!stress.data) return <Loading error={stress.error} />;
  const { run } = stress.data;
  return (
    <Page title="Stress lab" run={run}
      intro="Replay H1 2026, fail named merchants, shock a sector, or run a correlated downturn, and compare the extra loss with own funds.">
      <Replay />
      <Card title="Run a stress test">
        <div className="flex flex-wrap items-end gap-3 text-sm">
          <label>Stress<select value={kind} onChange={(e) => setKind(e.target.value)} className="ml-2 rounded border border-line bg-page px-2 py-1" aria-label="stress kind">
            <option value="sector_shock">Sector shock</option><option value="correlated_downturn">Correlated downturn (all weight on severe)</option><option value="single_name">Fail named merchants</option>
          </select></label>
          {kind !== "single_name" ? (
            <>
              <label>Sector index<select value={index} onChange={(e) => setIndex(e.target.value)} className="ml-2 rounded border border-line bg-page px-2 py-1" aria-label="sector index">
                <option value="airline_index">Airlines</option><option value="travel_index">Travel (hospitality, events)</option><option value="retail_index">Retail</option>
              </select></label>
              <label>Points down<input type="number" value={points} min={0} max={90} onChange={(e) => setPoints(Number(e.target.value))} className="ml-2 w-20 rounded border border-line bg-page px-2 py-1" aria-label="index points down" /></label>
            </>
          ) : (
            <label>Merchants<select multiple value={names} onChange={(e) => setNames([...e.target.selectedOptions].map((o) => o.value))} className="ml-2 h-24 rounded border border-line bg-page px-2 py-1" aria-label="merchants to fail">
              {(top.data?.top ?? []).map((m) => <option key={String(m.merchant_id)} value={String(m.merchant_id)}>{String(m.name)}</option>)}
            </select></label>
          )}
          <button onClick={runStress} disabled={busy} className="rounded bg-accent px-3 py-1.5 text-white disabled:opacity-50">{busy ? "Running… (about 30 s)" : "Run stress"}</button>
        </div>
        {err && <p role="alert" className="mt-2 text-sm text-critical">{err}</p>}
        {result && (
          <div className="mt-4" data-testid="stress-result">
            <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
              <Tile label="Extra IFRS 9 allowance"><Num v={result.increase_ifrs9_eur} run={run} /></Tile>
              <Tile label="Extra loss incl. merchant liability"><Num v={result.increase_total_eur} run={run} /></Tile>
              <Tile label="Own funds (30 Jun 2026)"><Num v={result.own_funds_eur} run={run} /></Tile>
              <Tile label="Extra loss as share of own funds" note={`IFRS 9 only: ${(result.increase_ifrs9_share_of_own_funds * 100).toFixed(2)}%`}>
                <Num v={result.increase_total_share_of_own_funds} run={run} kind="pct" digits={2} />
              </Tile>
            </div>
            <table className="mt-3 w-full text-sm">
              <thead><tr>{["Class", "Base", "Stressed", "Increase"].map((h, i) => <th key={h} className={`p-1 text-ink-2 ${i ? "text-right" : "text-left"}`}>{h}</th>)}</tr></thead>
              <tbody>{result.lines.map((l) => (
                <tr key={l.exposure_class} className="border-t border-line"><td className="p-1">{label(l.exposure_class)}</td>
                  <td className="p-1 text-right"><Num v={l.base_eur} run={run} /></td><td className="p-1 text-right"><Num v={l.stressed_eur} run={run} /></td><td className="p-1 text-right"><Num v={l.increase_eur} run={run} /></td></tr>
              ))}</tbody>
            </table>
            <p className="mt-1 text-xs text-muted">Stress {result.stress_id} on run {result.base_run_id}.</p>
          </div>
        )}
      </Card>
      <Card title="Fail merchant X">
        <label className="text-sm">Merchant
          <select value={chosen} onChange={(e) => setMerchant(e.target.value)} className="ml-2 rounded border border-line bg-page px-2 py-1" aria-label="merchant to fail">
            {(top.data?.top ?? []).map((m) => <option key={String(m.merchant_id)} value={String(m.merchant_id)}>{String(m.name)}</option>)}
          </select>
        </label>
        {failure.data && (
          <div className="mt-3 grid grid-cols-2 gap-3 md:grid-cols-4">
            <Tile label="Loss if it fails now" note={`downturn loss given default ${(failure.data.downturn_lgd * 100).toFixed(0)}% × severe net exposure`}>
              <Num v={failure.data.loss_if_fails_eur} run={run} />
            </Tile>
            <Tile label="Expected loss carried"><Num v={failure.data.expected_loss_eur} run={run} /></Tile>
            <Tile label="Net exposure: base / severe"><Num v={failure.data.nead_eur} run={run} /> / <Num v={failure.data.nead_severe_eur} run={run} /></Tile>
            <Tile label="Trade receivables also at risk"><Num v={failure.data.trade_receivables_at_risk_eur} run={run} /></Tile>
          </div>
        )}
      </Card>
      <Card title="Expected loss by scenario">
        <select value={cls} onChange={(e) => setCls(e.target.value)} className="mb-2 rounded border border-line bg-page px-2 py-1 text-sm" aria-label="exposure class">
          {stress.data.by_scenario.map((r) => <option key={String(r.exposure_class)} value={String(r.exposure_class)}>{label(String(r.exposure_class))}</option>)}
        </select>
        {chart && <Chart option={chart} height={240} label="Expected loss by scenario" />}
      </Card>
    </Page>
  );
}
