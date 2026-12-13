"""Compare stored totals with the calibration targets (seed/calibration_targets.yaml)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from datagen.config import SeedConfig, load_config
from db.store import Connection

EUR_M = 1e6
EUR_BN = 1e9


@dataclass(frozen=True)
class CheckRow:
    group: str
    label: str
    target: float | None
    actual: float | None
    unit: str  # "EURbn" | "EURm" | "count" | "max"
    tolerance: float
    note: str = ""

    @property
    def deviation(self) -> float | None:
        if self.target is None or self.actual is None or self.unit == "max":
            return None
        return self.actual / self.target - 1

    @property
    def passed(self) -> bool:
        if self.target is None:
            return True  # informational / later phase
        if self.actual is None:
            return False
        if self.unit == "max":
            return self.actual <= self.target
        dev = self.deviation
        return dev is not None and abs(dev) <= self.tolerance

    @property
    def status(self) -> str:
        if self.target is None:
            return "later phase"
        return "pass" if self.passed else "FAIL"


def open_on(d: str, alias: str = "") -> str:
    """SQL condition: receivable open on date d (invoiced, not yet settled or written off)."""
    a = f"{alias}." if alias else ""
    return (
        f"{a}invoice_date <= DATE '{d}' AND ({a}settled_date IS NULL OR {a}settled_date > "
        f"DATE '{d}') AND ({a}written_off_date IS NULL OR {a}written_off_date > DATE '{d}')"
    )


def _scalar(con: Connection, sql: str) -> float:
    row = con.execute(sql).fetchone()
    return float(row[0]) if row and row[0] is not None else 0.0


def calibration_report(con: Connection, cfg: SeedConfig | None = None) -> list[CheckRow]:
    cfg = cfg or load_config()
    t = cfg.targets["targets"]
    tol = float(cfg.targets["tolerance"])
    start, end = str(cfg.targets["period_start"]), str(cfg.targets["reporting_date"])
    period = f"business_date BETWEEN DATE '{start}' AND DATE '{end}'"
    rows: list[CheckRow] = []

    def add(
        group: str,
        label: str,
        target: float | None,
        actual: float | None,
        unit: str,
        note: str = "",
    ) -> None:
        rows.append(CheckRow(group, label, target, actual, unit, tol, note))

    # processed volume (EUR bn)
    vol = dict(
        con.execute(
            f"SELECT m.pillar, sum(d.volume_cents) / 100 FROM merchant_daily d "
            f"JOIN merchants m USING (merchant_id) WHERE {period} GROUP BY 1"
        ).fetchall()
    )
    pv = t["processed_volume_eur"]
    add("Processed volume", "Total", pv["total"] / EUR_BN, sum(vol.values()) / EUR_BN, "EURbn")
    for p in ("digital", "unified_commerce", "platforms"):
        add(
            "Processed volume",
            p.replace("_", " ").title(),
            pv[p] / EUR_BN,
            float(vol.get(p, 0)) / EUR_BN,
            "EURbn",
        )
    in_store = _scalar(
        con,
        f"SELECT sum(volume_cents) / 100 FROM merchant_daily "
        f"WHERE payment_method = 'card_pos' AND {period}",
    )
    add(
        "Processed volume",
        "In-store (point of sale)",
        t["in_store_volume_eur"] / EUR_BN,
        in_store / EUR_BN,
        "EURbn",
        f"{in_store / sum(vol.values()):.1%} of volume (reported 22%)",
    )

    # net revenue = volume x take rate
    rev_sql = (
        "SELECT m.{dim}, sum(d.volume_cents * m.take_rate_bps / 1e4) / 100 "
        "FROM merchant_daily d JOIN merchants m USING (merchant_id) "
        f"WHERE {period} GROUP BY 1"
    )
    by_region = dict(con.execute(rev_sql.format(dim="region")).fetchall())
    by_pillar = dict(con.execute(rev_sql.format(dim="pillar")).fetchall())
    nr = t["net_revenue_eur"]
    total_rev = sum(by_region.values())
    for r, v in nr["by_region"].items():
        actual = float(by_region.get(r, 0))
        add(
            "Net revenue by region",
            r.replace("_", " ").title(),
            v / EUR_M,
            actual / EUR_M,
            "EURm",
            f"share {actual / total_rev:.1%}",
        )
    for p, v in nr["by_pillar"].items():
        add(
            "Net revenue by pillar",
            p.replace("_", " ").title(),
            v / EUR_M,
            float(by_pillar.get(p, 0)) / EUR_M,
            "EURm",
        )

    # balance sheet (EUR m), at the reporting date and the opening comparatives
    ob = t["opening_balance_sheet"]
    for label, d, targets in (
        ("Balance sheet 30 Jun 2026", end, t),
        ("Balance sheet 31 Dec 2025 (opening)", str(ob["date"]), ob),
    ):
        add(
            label,
            "Trade and other receivables",
            targets["trade_receivables_eur"] / EUR_M,
            _scalar(
                con,
                "SELECT sum(amount_cents) / 100 FROM receivables "
                f"WHERE receivable_type = 'trade' AND {open_on(d)}",
            )
            / EUR_M,
            "EURm",
        )
        add(
            label,
            "Receivables from merchants and financial institutions",
            targets["receivables_merchants_and_fi_eur"] / EUR_M,
            _scalar(
                con,
                "SELECT sum(amount_cents) / 100 FROM receivables "
                f"WHERE receivable_type IN ('settlement', 'negative_balance') AND {open_on(d)}",
            )
            / EUR_M,
            "EURm",
        )
        for fi_type, key, name in (
            ("central_bank", "cash_central_banks_eur", "Cash at central banks"),
            ("commercial_bank", "cash_commercial_banks_eur", "Cash at commercial banks"),
        ):
            add(
                label,
                name,
                targets[key] / EUR_M,
                _scalar(
                    con,
                    "SELECT sum(b.balance_cents) / 100 FROM fi_balances b JOIN fi_counterparties f "
                    f"USING (fi_id) WHERE f.fi_type = '{fi_type}' AND b.as_of_date = DATE '{d}'",
                )
                / EUR_M,
                "EURm",
            )
    bs = "Balance sheet 30 Jun 2026"
    add(
        bs,
        "Payables to merchants and financial institutions",
        t["payables_merchants_and_fi_eur"] / EUR_M,
        _scalar(con, "SELECT sum(payables_held_cents) / 100 FROM coverage") / EUR_M,
        "EURm",
    )
    add(
        bs,
        "Guarantees and letters of credit issued",
        t["guarantees_and_lcs_issued_eur"] / EUR_M,
        _scalar(
            con,
            "SELECT sum(notional_cents) / 100 FROM commitments "
            "WHERE commitment_type IN ('bank_guarantee', 'letter_of_credit')",
        )
        / EUR_M,
        "EURm",
    )

    # credit-loss history
    wo = t["write_offs_eur"]
    cl = "Credit losses"

    def trade_wo(a: str, b: str, extra: str = "") -> float:
        return _scalar(
            con,
            "SELECT sum(amount_cents) / 100 FROM write_offs "
            f"WHERE exposure_class = 'trade_receivables' "
            f"AND write_off_date BETWEEN DATE '{a}' AND DATE '{b}' {extra}",
        )

    add(
        cl,
        "Trade receivable write-offs H1 2025",
        wo["h1_2025"] / EUR_M,
        trade_wo("2025-01-01", "2025-06-30") / EUR_M,
        "EURm",
    )
    add(
        cl,
        "Trade receivable write-offs H1 2026",
        wo["h1_2026"] / EUR_M,
        trade_wo("2026-01-01", "2026-06-30") / EUR_M,
        "EURm",
    )
    pnl = t["pnl_charge_eur"]
    add(
        cl,
        "H1 2026 one-off events (single counterparty + legacy clean-up)",
        (pnl["h1_2026"] - pnl["h1_2025"]) / EUR_M,
        trade_wo(
            "2026-01-01",
            "2026-06-30",
            "AND reason IN ('single_counterparty_event', 'legacy_clean_up')",
        )
        / EUR_M,
        "EURm",
        "stress replay inputs; target = 16.064 - 2.620 (split is an assumption)",
    )
    add(
        cl,
        "Baseline P&L credit-loss charge H1 2025",
        None,
        None,
        "EURm",
        f"target {pnl['h1_2025'] / EUR_M:.3f}m is an engine output (phase 8 backtest)",
    )
    add(
        cl,
        "Stress replay P&L charge H1 2026",
        None,
        None,
        "EURm",
        f"target {pnl['h1_2026'] / EUR_M:.3f}m is an engine output (phase 8)",
    )

    # Capital placeholder
    cap = t["capital_book"]
    cb = "Capital book (placeholder, not disclosed)"
    outstanding = _scalar(
        con,
        "SELECT sum(a.amount_cents + a.fee_cents - coalesce(r.collected, 0)) / 100 "
        "FROM capital_advances a LEFT JOIN (SELECT advance_id, sum(collected_cents) AS collected "
        "FROM capital_repayments GROUP BY 1) r USING (advance_id) WHERE a.status = 'active'",
    )
    add(cb, "Outstanding balance", cap["outstanding_eur"] / EUR_M, outstanding / EUR_M, "EURm")
    add(
        cb,
        "Open advances",
        float(cap["open_advances"]),
        _scalar(con, "SELECT count(*) FROM capital_advances WHERE status = 'active'"),
        "count",
    )
    add(
        cb,
        "Largest advance (EUR)",
        float(cap["max_advance_eur"]),
        _scalar(con, "SELECT max(amount_cents) / 100 FROM capital_advances"),
        "max",
        "must not exceed the cap",
    )
    return rows


def _fmt(v: float | None, unit: str) -> str:
    if v is None:
        return "-"
    if unit == "EURbn":
        return f"{v:,.2f}"
    if unit == "EURm":
        return f"{v:,.3f}"
    return f"{v:,.0f}"


def render_markdown(rows: list[CheckRow], snapshot_id: str, cfg: SeedConfig) -> str:
    passed = sum(r.passed for r in rows if r.target is not None)
    checked = sum(r.target is not None for r in rows)
    out = [
        "# Calibration: synthetic data vs reference H1 2026 targets",
        "",
        f"Generated {datetime.now(UTC):%Y-%m-%d %H:%M} UTC by `make seed`. "
        f"Seed {cfg.seed}, config hash `{cfg.hash()}`, data snapshot `{snapshot_id}`.",
        f"Tolerance: within {cfg.targets['tolerance']:.0%} of target. "
        f"Result: **{passed}/{checked} targets pass**.",
        "",
        "Targets: `seed/calibration_targets.yaml` (illustrative figures for a reference "
        "acquirer, H1 2026). Units: EURbn or EURm as labelled.",
        "",
    ]
    group = None
    for r in rows:
        if r.group != group:
            group = r.group
            out += [
                "",
                f"## {group}",
                "",
                "| Item | Unit | Target | Actual | Deviation | Status | Note |",
                "| --- | --- | ---: | ---: | ---: | --- | --- |",
            ]
        dev = f"{r.deviation:+.3%}" if r.deviation is not None else "-"
        out.append(
            f"| {r.label} | {r.unit} | {_fmt(r.target, r.unit)} | {_fmt(r.actual, r.unit)} "
            f"| {dev} | {r.status} | {r.note} |"
        )
    out += [
        "",
        "## Assumptions behind the synthetic data",
        "",
        "- In-store volume split by pillar is not disclosed: Unified Commerce 60% in-store, "
        "Platforms takes the remainder, Digital 0%.",
        "- Net revenue = volume x merchant take rate; take rates are raked so both the pillar "
        "and the region revenue totals match.",
        "- Payables to merchants and financial institutions are allocated entirely to merchants "
        "(settlement delay x daily net settlement) so they can be netted in the merchant "
        "liability module.",
        "- Receivables from merchants and financial institutions: 78% due from schemes and "
        "settlement partners (current), 22% negative merchant balances (aged; 15% issuing).",
        "- H1 2026 write-offs split (not disclosed): EUR 1.985m business as usual, EUR 9.0m "
        "single counterparty, EUR 4.4m legacy merchant-account clean-up. Write-offs for "
        "H1 2024, H2 2024 and H2 2025 are placeholders. No recoveries (none reported).",
        "- Capital write-offs on closed advances are tagged `capital` and kept out of the "
        "reported trade-receivable line.",
        "- Capital book: placeholder from the spec (EUR 500m, 20,000 open advances, max "
        "EUR 100k), plus closed advances for vintage history.",
        "",
    ]
    return "\n".join(out)
