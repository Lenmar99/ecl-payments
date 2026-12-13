import { useApi, withParams, type Run, type WithRun } from "../api";
import { Num } from "../components/Num";
import { Card, Loading, Page, Status } from "../components/ui";
import { useRunId } from "../context";
import { label } from "../format";

type Report = {
  opening_run_id: string; period_days: number; sensitivity_shock: number;
  discrimination: { model: string; population: number; defaults: number; gini: number; development_gini: number; alert: boolean }[];
  calibration: { grade: string; n: number; defaults: number; predicted_pd: number; observed_rate: number; binomial_p: number; jeffreys_p: number; fails: boolean }[];
  stability: { measure: string; psi: number; status: string }[];
  backtest: { label: string; expected_eur: number; realised_eur: number; variance: number | null; explain: boolean; note: string | null }[];
  sensitivity: { exposure_class: string; driver: string; shock: number; ecl_eur: number; change_eur: number }[];
  thresholds: Record<string, unknown>;
};
type Mon = WithRun & { checks: { check: string; passed: boolean | null }[]; report: Report | null; note: string | null };

function Th({ children, right = false }: { children: string; right?: boolean }) {
  return <th className={`p-1 text-ink-2 ${right ? "text-right" : "text-left"}`}>{children}</th>;
}

function Sensitivity({ rows, run }: { rows: Report["sensitivity"]; run: Run }) {
  const classes = [...new Set(rows.map((r) => r.exposure_class))];
  const cell = (c: string, d: string, s: number) => rows.find((r) => r.exposure_class === c && r.driver === d && Math.abs(r.shock - s) < 1e-9)?.change_eur ?? null;
  const cols: [string, number][] = [["pd", 0.1], ["pd", -0.1], ["lgd", 0.1], ["lgd", -0.1], ["adverse_weights", 0.1], ["adverse_weights", -0.1]];
  return (
    <table className="w-full text-sm" data-testid="sensitivity">
      <thead><tr><Th>Class</Th>{cols.map(([d, s]) => <Th key={`${d}${s}`} right>{`${d === "adverse_weights" ? "Adverse weights" : d.toUpperCase()} ${s > 0 ? "+" : "−"}10%`}</Th>)}</tr></thead>
      <tbody>{classes.map((c) => (
        <tr key={c} className="border-t border-line"><td className="p-1">{label(c)}</td>
          {cols.map(([d, s]) => <td key={`${d}${s}`} className="p-1 text-right"><Num v={cell(c, d, s)} run={run} /></td>)}</tr>
      ))}</tbody>
    </table>
  );
}

export default function Monitoring() {
  const runId = useRunId();
  const { data, error } = useApi<Mon>(withParams("/monitoring", { run_id: runId }));
  if (!data) return <Loading error={error} />;
  const { run, report: r } = data;
  return (
    <Page title="Model monitoring" run={run}
      intro={r ? `Period ${r.period_days} days from opening run ${r.opening_run_id}. Discrimination, calibration, stability, loss backtest and sensitivity, with the thresholds from the parameter set.` : data.note ?? ""}>
      <Card title="Run checks">
        <ul className="space-y-1 text-sm" data-testid="checks">
          {data.checks.map((c) => <li key={c.check}><Status ok={c.passed}>{c.check}</Status></li>)}
        </ul>
      </Card>
      {r && (
        <>
          <Card title="Discrimination (Gini; alert if more than 10 points below development)">
            <table className="w-full text-sm" data-testid="discrimination">
              <thead><tr><Th>Model</Th><Th right>Population</Th><Th right>Defaults</Th><Th right>Gini</Th><Th right>Development</Th><Th right>Status</Th></tr></thead>
              <tbody>{r.discrimination.map((d) => (
                <tr key={d.model} className="border-t border-line"><td className="p-1">{label(d.model)}</td>
                  <td className="p-1 text-right"><Num v={d.population} run={run} kind="count" /></td><td className="p-1 text-right"><Num v={d.defaults} run={run} kind="count" /></td>
                  <td className="num p-1 text-right">{d.gini.toFixed(3)}</td><td className="num p-1 text-right">{d.development_gini.toFixed(2)}</td>
                  <td className="p-1 text-right"><Status ok={!d.alert}>{d.alert ? "alert" : "ok"}</Status></td></tr>
              ))}</tbody>
            </table>
          </Card>
          <Card title="Calibration by internal grade (binomial and Jeffreys tests, 95%)">
            <table className="w-full text-sm" data-testid="calibration">
              <thead><tr><Th>Grade</Th><Th right>Merchants</Th><Th right>Defaults</Th><Th right>Predicted PD</Th><Th right>Observed rate</Th><Th right>Binomial p</Th><Th right>Jeffreys p</Th><Th right>Status</Th></tr></thead>
              <tbody>{r.calibration.map((c) => (
                <tr key={c.grade} className="border-t border-line"><td className="p-1">{c.grade}</td>
                  <td className="p-1 text-right"><Num v={c.n} run={run} kind="count" /></td><td className="p-1 text-right"><Num v={c.defaults} run={run} kind="count" /></td>
                  <td className="p-1 text-right"><Num v={c.predicted_pd} run={run} kind="pct" digits={2} /></td><td className="p-1 text-right"><Num v={c.observed_rate} run={run} kind="pct" digits={2} /></td>
                  <td className="num p-1 text-right">{c.binomial_p.toFixed(3)}</td><td className="num p-1 text-right">{c.jeffreys_p.toFixed(3)}</td>
                  <td className="p-1 text-right"><Status ok={!c.fails}>{c.fails ? "PD too low" : "ok"}</Status></td></tr>
              ))}</tbody>
            </table>
          </Card>
          <div className="grid gap-4 lg:grid-cols-2">
            <Card title="Stability (population stability index: above 0.10 watch, above 0.25 redevelop)">
              <table className="w-full text-sm" data-testid="stability">
                <thead><tr><Th>Measure</Th><Th right>PSI</Th><Th right>Status</Th></tr></thead>
                <tbody>{r.stability.map((s) => (
                  <tr key={s.measure} className="border-t border-line"><td className="p-1">{label(s.measure)}</td><td className="num p-1 text-right">{s.psi.toFixed(4)}</td>
                    <td className="p-1 text-right"><Status ok={s.status === "stable" ? true : s.status === "watch" ? null : false}>{s.status}</Status></td></tr>
                ))}</tbody>
              </table>
            </Card>
            <Card title="Loss backtest: allowance at opening vs losses realised (explain above 20%)">
              <table className="w-full text-sm" data-testid="backtest">
                <thead><tr><Th>Class</Th><Th right>Expected</Th><Th right>Realised</Th><Th right>Variance</Th></tr></thead>
                <tbody>{r.backtest.map((b) => (
                  <tr key={b.label} className="border-t border-line align-top"><td className="p-1">{label(b.label)}{b.note && <div className="text-xs text-muted">{b.note}</div>}</td>
                    <td className="p-1 text-right"><Num v={b.expected_eur} run={run} /></td><td className="p-1 text-right"><Num v={b.realised_eur} run={run} /></td>
                    <td className="p-1 text-right"><Status ok={!b.explain}><Num v={b.variance} run={run} kind="pct" digits={0} /></Status></td></tr>
                ))}</tbody>
              </table>
            </Card>
          </div>
          <Card title={`Sensitivity: change in ECL for ±${(r.sensitivity_shock * 100).toFixed(0)}% PD, LGD and adverse scenario weights`}>
            <Sensitivity rows={r.sensitivity} run={run} />
          </Card>
        </>
      )}
    </Page>
  );
}
