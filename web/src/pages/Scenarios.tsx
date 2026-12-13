import { useMemo, useState } from "react";
import { request, useApi, withParams, type Run, type WithRun } from "../api";
import { Chart } from "../components/Chart";
import { baseOption, useTokens } from "../components/chartTheme";
import { Num } from "../components/Num";
import { Card, Loading, Page } from "../components/ui";
import { useCan, useRunId, useUser } from "../context";
import { label } from "../format";

type Weights = { base: number; upside: number; downside: number; severe: number };
type View = { parameter_version: string; weights: Weights; paths: Record<string, number | string>[] };
type Request = { request_id: number; new_version: string; base_version: string; requested_by: string; status: string; decided_by: string | null; changes: { scenario_weights?: Weights } };
type Preview = { exposure_class: string; ecl_eur: number; reweighted_ecl_eur: number; change_eur: number }[];
const SCEN = ["upside", "base", "downside", "severe"] as const;
const DRIVERS = ["gdp_growth", "unemployment", "consumer_spending", "insolvency_rate", "airline_index", "travel_index", "retail_index"];

export default function Scenarios() {
  const runId = useRunId();
  const t = useTokens();
  const summary = useApi<WithRun>(withParams("/portfolio/summary", { run_id: runId }));
  const run: Run | undefined = summary.data?.run;
  const view = useApi<View>(run ? withParams("/scenarios", { parameter_version: run.parameter_version }) : null);
  const [w, setW] = useState<Weights | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [region, setRegion] = useState("emea");
  const [driver, setDriver] = useState("gdp_growth");
  const [newVersion, setNewVersion] = useState("");
  const [version, setVersion] = useState(0);
  const requests = useApi<Request[]>("/parameters/requests", version);
  const { user } = useUser();
  const canRequest = useCan("request_parameter_change");
  const canApprove = useCan("approve_parameter_change");
  const weights = w ?? view.data?.weights ?? null;
  const sum = weights ? SCEN.reduce((a, s) => a + weights[s], 0) : 0;

  const chart = useMemo(() => {
    if (!view.data) return null;
    const rows = view.data.paths.filter((p) => p.region === region);
    const quarters = [...new Set(rows.map((r) => String(r.quarter)))];
    return {
      ...baseOption(t),
      legend: { ...(baseOption(t).legend as object), data: SCEN.map(label) },
      tooltip: { ...(baseOption(t).tooltip as object), trigger: "axis" },
      grid: { left: 8, right: 16, top: 32, bottom: 8, containLabel: true },
      xAxis: { ...(baseOption(t).xAxis as object), type: "category", data: quarters },
      yAxis: { ...(baseOption(t).yAxis as object), type: "value", scale: true },
      series: SCEN.map((s, i) => ({
        name: label(s), type: "line", showSymbol: false, lineStyle: { width: 2 }, color: t.series[i],
        data: quarters.map((q) => rows.find((r) => r.scenario === s && r.quarter === q)?.[driver] ?? null),
      })),
    };
  }, [view.data, region, driver, t]);

  if (!run || !view.data || !weights) return <Loading error={summary.error ?? view.error} />;
  const doPreview = async () => {
    setMsg(null);
    try {
      setPreview(await request<Preview>(`/runs/${run.run_id}/reweight`, { method: "POST", body: JSON.stringify(weights) }));
    } catch (e) { setMsg(String(e instanceof Error ? e.message : e)); }
  };
  const doRequest = async () => {
    setMsg(null);
    try {
      await request("/parameters/requests", { method: "POST", body: JSON.stringify({ base_version: run.parameter_version, new_version: newVersion, weights }) });
      setMsg(`Requested parameter version ${newVersion}; an approver must approve it before it can be used.`);
      setVersion((v) => v + 1);
    } catch (e) { setMsg(String(e instanceof Error ? e.message : e)); }
  };
  const decide = async (id: number, d: "approve" | "reject") => {
    setMsg(null);
    try {
      await request(`/parameters/requests/${id}/${d}`, { method: "POST" });
      setVersion((v) => v + 1);
    } catch (e) { setMsg(String(e instanceof Error ? e.message : e)); }
  };
  return (
    <Page title="Scenarios" run={run}
      intro="Probability weights set quarterly by the credit committee. Preview the ECL impact on this run, then request a new parameter version; once a different approver approves it, it can be used for runs. Versions are never edited, so past runs stay reproducible.">
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title={`Weights (parameter version ${view.data.parameter_version})`}>
          <div className="grid grid-cols-4 gap-2">
            {SCEN.map((s) => (
              <label key={s} className="text-sm">
                {label(s)}
                <input type="number" step="0.05" min="0" max="1" value={weights[s]} aria-label={`${s} weight`}
                  onChange={(e) => setW({ ...weights, [s]: Number(e.target.value) })}
                  className="mt-1 w-full rounded border border-line bg-page px-2 py-1" />
              </label>
            ))}
          </div>
          <p className={`mt-2 text-xs ${Math.abs(sum - 1) < 1e-9 ? "text-muted" : "text-critical"}`}>Sum {sum.toFixed(2)} (must be 1.00)</p>
          <button onClick={doPreview} className="mt-3 rounded bg-accent px-3 py-1.5 text-sm text-white">Preview ECL impact</button>
          {canRequest && (
            <div className="mt-4 flex items-end gap-2 text-sm">
              <label>New version name<input value={newVersion} onChange={(e) => setNewVersion(e.target.value)} aria-label="new version name"
                className="mt-1 block rounded border border-line bg-page px-2 py-1" /></label>
              <button onClick={doRequest} className="rounded border border-line px-3 py-1.5">Request approval</button>
            </div>
          )}
          {msg && <p className="mt-2 text-sm" role="status">{msg}</p>}
        </Card>
        <Card title="ECL impact before saving">
          {preview ? (
            <table className="w-full text-sm" data-testid="reweight">
              <thead><tr><th className="p-1 text-left text-ink-2">Class</th><th className="p-1 text-right text-ink-2">Current</th><th className="p-1 text-right text-ink-2">With these weights</th><th className="p-1 text-right text-ink-2">Change</th></tr></thead>
              <tbody>{preview.map((p) => (
                <tr key={p.exposure_class} className="border-t border-line">
                  <td className="p-1">{label(p.exposure_class)}</td>
                  <td className="p-1 text-right"><Num v={p.ecl_eur} run={run} /></td>
                  <td className="p-1 text-right"><Num v={p.reweighted_ecl_eur} run={run} /></td>
                  <td className="p-1 text-right"><Num v={p.change_eur} run={run} /></td>
                </tr>
              ))}</tbody>
            </table>
          ) : <p className="text-sm text-muted">Change the weights and press Preview.</p>}
        </Card>
      </div>
      <Card title="Parameter change requests (a different approver must decide)">
        <table className="w-full text-sm" data-testid="parameter-requests">
          <thead><tr>{["#", "New version", "Weights (base / upside / downside / severe)", "Requested by", "Status", ""].map((h) => <th key={h} className="p-1 text-left text-ink-2">{h}</th>)}</tr></thead>
          <tbody>{(requests.data ?? []).map((r) => {
            const sw = r.changes.scenario_weights;
            return (
              <tr key={r.request_id} className="border-t border-line">
                <td className="p-1">{r.request_id}</td><td className="p-1">{r.new_version} (from {r.base_version})</td>
                <td className="num p-1">{sw ? `${sw.base} / ${sw.upside} / ${sw.downside} / ${sw.severe}` : "–"}</td>
                <td className="p-1">{r.requested_by}</td><td className="p-1">{r.status}{r.decided_by ? ` by ${r.decided_by}` : ""}</td>
                <td className="p-1">{r.status === "pending" && canApprove && r.requested_by !== user && (
                  <span className="flex gap-1">
                    <button className="rounded border border-line px-2 text-xs" onClick={() => decide(r.request_id, "approve")}>Approve</button>
                    <button className="rounded border border-line px-2 text-xs" onClick={() => decide(r.request_id, "reject")}>Reject</button>
                  </span>
                )}</td>
              </tr>
            );
          })}</tbody>
        </table>
      </Card>
      <Card title="Macro paths by scenario">
        <div className="mb-2 flex flex-wrap gap-2 text-sm">
          <select value={region} onChange={(e) => setRegion(e.target.value)} className="rounded border border-line bg-page px-2 py-1">
            {["emea", "north_america", "asia_pacific", "latin_america"].map((r) => <option key={r} value={r}>{label(r)}</option>)}
          </select>
          <select value={driver} onChange={(e) => setDriver(e.target.value)} className="rounded border border-line bg-page px-2 py-1">
            {DRIVERS.map((d) => <option key={d} value={d}>{label(d)}</option>)}
          </select>
        </div>
        {chart && <Chart option={chart} height={280} label="Macro scenario paths" />}
      </Card>
    </Page>
  );
}
