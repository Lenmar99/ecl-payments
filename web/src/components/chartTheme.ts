import { useEffect, useState } from "react";
import type { EChartsCoreOption } from "echarts/core";

export type Tokens = {
  surface: string; ink: string; ink2: string; muted: string; grid: string; baseline: string;
  series: string[]; seqLow: string; seqHigh: string; neutral: string;
};

function readTokens(): Tokens {
  const s = getComputedStyle(document.documentElement);
  const v = (n: string) => s.getPropertyValue(n).trim();
  return {
    surface: v("--surface-1"), ink: v("--text-primary"), ink2: v("--text-secondary"),
    muted: v("--text-muted"), grid: v("--gridline"), baseline: v("--baseline"),
    series: [v("--series-1"), v("--series-2"), v("--series-3"), v("--series-4")],
    seqLow: v("--seq-100"), seqHigh: v("--seq-700"), neutral: v("--neutral"),
  };
}

/** Re-read the colour tokens when the colour scheme changes (dark mode is selected, not flipped). */
export function useTokens(): Tokens {
  const [tokens, setTokens] = useState(readTokens);
  useEffect(() => {
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const on = () => setTokens(readTokens());
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, []);
  return tokens;
}

/** Shared chart chrome: recessive axes and grid, hover tooltip, text in ink (never series colour). */
export function baseOption(t: Tokens): EChartsCoreOption {
  const axis = {
    axisLine: { lineStyle: { color: t.baseline } },
    axisTick: { show: false },
    axisLabel: { color: t.muted, fontSize: 11 },
    splitLine: { lineStyle: { color: t.grid, width: 1 } },
  };
  return {
    textStyle: { fontFamily: "system-ui, -apple-system, Segoe UI, sans-serif", color: t.ink2 },
    grid: { left: 8, right: 16, top: 28, bottom: 8, containLabel: true },
    tooltip: {
      backgroundColor: t.surface, borderColor: t.grid, textStyle: { color: t.ink, fontSize: 12 },
    },
    legend: { top: 0, left: 0, textStyle: { color: t.ink2, fontSize: 12 }, icon: "roundRect" },
    xAxis: axis,
    yAxis: axis,
  };
}

export const barMark = (t: Tokens, horizontal = false) => ({
  barMaxWidth: 22,
  itemStyle: {
    borderRadius: horizontal ? [0, 4, 4, 0] : [4, 4, 0, 0],
    borderColor: t.surface, borderWidth: 1,
  },
});

