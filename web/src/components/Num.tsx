import { Link } from "react-router-dom";
import type { Run } from "../api";
import { useCurrency } from "../context";
import { bps, count, money, pct } from "../format";

type Kind = "eur" | "pct" | "bps" | "count" | "ratio";

/** Every number on screen links back to the run that produced it. */
export function Num({ v, run, kind = "eur", digits }: { v: number | null | undefined; run: Run; kind?: Kind; digits?: number }) {
  const { currency } = useCurrency();
  const text =
    kind === "eur" ? money(v, currency, run.fx_eur_usd, digits)
    : kind === "pct" ? pct(v, digits)
    : kind === "bps" ? bps(v, digits)
    : kind === "ratio" ? (v === null || v === undefined ? "–" : `${v.toFixed(digits ?? 2)}×`)
    : count(v);
  return (
    <Link
      to={`/runs/${run.run_id}`}
      className="run-link num"
      data-run-id={run.run_id}
      title={`From run ${run.run_id} (${run.reporting_date}, parameters ${run.parameter_version})`}
    >
      {text}
    </Link>
  );
}
