import { useMemo } from "react";
import { useNavigate } from "react-router-dom";
import { useApi, withParams, type WithRun } from "../api";
import { Chart } from "../components/Chart";
import { barMark, baseOption, useTokens } from "../components/chartTheme";
import { Num } from "../components/Num";
import { Card, Loading, Page, Tile } from "../components/ui";
import { useRunId, useRunLink } from "../context";

type Staging = WithRun & {
  stages: { stage: number; advances: number; ead_eur: number; ecl_eur: number; coverage: number }[];
  pace_distribution: { pace_ratio: number; advances: number }[];
  vintages: { vintage: string; months_on_book: number; cumulative_loss_rate: number }[];
  migration: { opening_run_id: string; cells: { from_stage: string; to_stage: string; advances: number }[] } | null;
};

export default function Capital() {
  const runId = useRunId();
  const link = useRunLink();
  const nav = useNavigate();
  const t = useTokens();
  const { data, error } = useApi<Staging>(withParams("/capital/staging", { run_id: runId }));

  const pace = useMemo(() => data && ({
    ...baseOption(t),
    tooltip: { ...(baseOption(t).tooltip as object), trigger: "axis" },
    xAxis: { ...(baseOption(t).xAxis as object), type: "category", name: "collected ÷ expected (last 30 days)", nameLocation: "middle", nameGap: 28, nameTextStyle: { color: t.muted },
      data: data.pace_distribution.map((p) => (p.pace_ratio >= 1.5 ? "1.5+" : p.pace_ratio.toFixed(1))) },
    yAxis: { ...(baseOption(t).yAxis as object), type: "value", name: "advances", nameTextStyle: { color: t.muted } },
    grid: { left: 8, right: 16, top: 28, bottom: 32, containLabel: true },
    series: [{ type: "bar", ...barMark(t), itemStyle: { ...barMark(t).itemStyle, color: t.series[0] }, data: data.pace_distribution.map((p) => p.advances) }],
  }), [data, t]);

  const vintages = useMemo(() => {
    if (!data) return null;
    const names = [...new Set(data.vintages.map((v) => v.vintage))].slice(-4); // newest four: 4 series max
    return {
      ...baseOption(t),
      legend: { ...(baseOption(t).legend as object), data: names },
      tooltip: { ...(baseOption(t).tooltip as object), trigger: "axis", valueFormatter: (v: number) => `${(v * 100).toFixed(2)}%` },
      xAxis: { ...(baseOption(t).xAxis as object), type: "value", name: "months on book", nameLocation: "middle", nameGap: 24, nameTextStyle: { color: t.muted }, min: 1 },
      yAxis: { ...(baseOption(t).yAxis as object), type: "value", axisLabel: { color: t.muted, formatter: (v: number) => `${(v * 100).toFixed(1)}%` } },
      grid: { left: 8, right: 16, top: 32, bottom: 28, containLabel: true },
      series: names.map((n, i) => ({
        name: n, type: "line", showSymbol: false, lineStyle: { width: 2 }, color: t.series[i],
        endLabel: { show: true, formatter: n, color: t.ink2, fontSize: 11 },
        data: data.vintages.filter((v) => v.vintage === n).map((v) => [v.months_on_book, v.cumulative_loss_rate]),
      })),
    };
  }, [data, t]);

  if (!data) return <Loading error={error} />;
  const { run } = data;
  const from = ["1", "2", "3", "new"];
  const to = ["1", "2", "3", "closed"];
  const cell = (f: string, tt: string) => data.migration?.cells.find((c) => c.from_stage === f && c.to_stage === tt)?.advances ?? 0;
  return (
    <Page title="Capital book" run={run}
      intro="Merchant cash advances: IFRS 9 general approach. Stage 2 = significant increase in credit risk (pace below half of expected, no repayment for 30 days, sales down 40%, default probability doubled, watchlist). Stage 3 = no repayment for 90 days, offboarded, insolvent or under fraud investigation.">
      <div className="grid grid-cols-3 gap-3">
        {data.stages.map((s) => (
          <div key={s.stage} role="link" tabIndex={0} className="cursor-pointer"
            onClick={() => nav(link(`/class/capital?stage=${s.stage}`))}
            onKeyDown={(e) => { if (e.key === "Enter") nav(link(`/class/capital?stage=${s.stage}`)); }}>
            <Tile label={`Stage ${s.stage}: ${s.stage === 1 ? "12-month ECL" : "lifetime ECL"}`}
              note={`${s.advances.toLocaleString("en-GB")} advances · coverage ${(s.coverage * 100).toFixed(2)}%`}>
              <Num v={s.ecl_eur} run={run} /> <span className="text-sm font-normal text-ink-2">on <Num v={s.ead_eur} run={run} /></span>
            </Tile>
          </div>
        ))}
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title={`Stage migration since the opening run (advances)${data.migration ? "" : " – needs an opening run"}`}>
          {data.migration && (
            <table className="w-full text-sm" data-testid="migration">
              <thead><tr><th className="p-1 text-left text-ink-2">From \ to</th>{to.map((s) => <th key={s} className="p-1 text-right text-ink-2">{s === "closed" ? "Repaid / written off" : `Stage ${s}`}</th>)}</tr></thead>
              <tbody>
                {from.map((f) => (
                  <tr key={f} className="border-t border-line">
                    <td className="p-1 text-ink-2">{f === "new" ? "Originated in period" : `Stage ${f}`}</td>
                    {to.map((tt) => <td key={tt} className="num p-1 text-right">{f === "new" && tt === "closed" ? "–" : <Num v={cell(f, tt)} run={run} kind="count" />}</td>)}
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
        <Card title="Repayment pace distribution (stage 2 trigger below 0.5)">
          {pace && <Chart option={pace} height={240} label="Repayment pace distribution" />}
        </Card>
      </div>
      <Card title="Vintage loss curves (cumulative written-off share of originated amount)">
        {vintages && <Chart option={vintages} height={260} label="Vintage loss curves" />}
      </Card>
    </Page>
  );
}
