import type { Currency } from "./context";

export const CLASS_LABELS: Record<string, string> = {
  trade_receivables: "Trade receivables",
  capital: "Capital (merchant cash advances)",
  negative_balances_merchant: "Negative merchant balances",
  issuing_negative_balances: "Issuing negative balances",
  cash_at_banks: "Cash at banks",
  settlement_receivables_fi: "Settlement receivables (schemes, partners)",
  undrawn_capital_offers: "Undrawn Capital offers",
  merchant_liability_economic: "Merchant potential liability (economic)",
};

/** Short names for chart axes (tables use the full labels). */
export const SHORT_LABELS: Record<string, string> = {
  trade_receivables: "Trade receivables",
  capital: "Capital",
  negative_balances_merchant: "Negative balances",
  issuing_negative_balances: "Issuing",
  cash_at_banks: "Cash at banks",
  settlement_receivables_fi: "Settlement (FIs)",
  undrawn_capital_offers: "Undrawn offers",
  merchant_liability_economic: "Merchant liability",
};
export const short = (s: string) => SHORT_LABELS[s] ?? s;

export const LINE_LABELS: Record<string, string> = {
  opening: "Opening allowance",
  originations: "New originations",
  derecognitions_and_repayments: "Derecognitions and repayments",
  transfers_between_stages: "Transfers between stages",
  remeasurement: "Remeasurement",
  model_and_scenario_changes: "Model and scenario changes",
  overlays: "Overlays",
  write_offs_utilised: "Write-offs (allowance used)",
  write_offs_in_excess_of_allowance: "Write-offs above allowance (P&L only)",
  recoveries: "Recoveries",
  fx: "Foreign exchange",
  closing: "Closing allowance",
};

export const label = (s: string) =>
  CLASS_LABELS[s] ?? LINE_LABELS[s] ?? s.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());

export function money(eur: number | null | undefined, currency: Currency, fx: number, digits = 1) {
  if (eur === null || eur === undefined || Number.isNaN(eur)) return "–";
  const v = currency === "USD" ? eur * fx : eur;
  const sym = currency === "USD" ? "$" : "€";
  const a = Math.abs(v);
  const sign = v < 0 ? "−" : "";
  if (a >= 1e9) return `${sign}${sym}${(a / 1e9).toFixed(digits + 1)}bn`;
  if (a >= 1e6) return `${sign}${sym}${(a / 1e6).toFixed(digits)}m`;
  if (a >= 1e3) return `${sign}${sym}${(a / 1e3).toFixed(digits)}k`;
  return `${sign}${sym}${a.toFixed(2)}`;
}

export const pct = (x: number | null | undefined, d = 1) =>
  x === null || x === undefined ? "–" : `${(x * 100).toFixed(d)}%`;
export const bps = (x: number | null | undefined, d = 1) =>
  x === null || x === undefined ? "–" : `${x.toFixed(d)} bps`;
export const count = (x: number | null | undefined) =>
  x === null || x === undefined ? "–" : Math.round(x).toLocaleString("en-GB");
