"""Monitoring datasets for a closing run with an opening run (phase 8): discrimination,
calibration, stability, loss backtest and sensitivities."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from db.reconciliation import run_meta
from db.runner import IFRS9_CLASSES, load_params
from db.store import Connection
from engine.monitoring import (
    Backtest,
    bin_shares,
    calibrate_grade,
    gini,
    psi,
    psi_status,
    quantile_edges,
)
from engine.pd import period_hazard


def _capital_pd(con: Connection, run_id: str) -> dict[int, float]:
    return {
        int(e): float(p)
        for e, p in con.execute(
            "SELECT exposure_id, pd FROM run_results WHERE run_id = ? AND exposure_class = "
            "'capital' AND scenario = 'base'",
            [run_id],
        ).fetchall()
    }


def capital_defaults(con: Connection, opening: date, closing_run: str, closing: date) -> set[int]:
    """Advances that defaulted in the period: written off, or stage 3 at the closing date."""
    written = {
        int(e)
        for (e,) in con.execute(
            "SELECT exposure_id FROM write_offs WHERE exposure_class = 'capital' AND "
            "write_off_date > ? AND write_off_date <= ?",
            [opening, closing],
        ).fetchall()
    }
    stage3 = {
        int(e)
        for (e,) in con.execute(
            "SELECT exposure_id FROM run_results WHERE run_id = ? AND exposure_class = "
            "'capital' AND scenario = 'weighted' AND stage = 3",
            [closing_run],
        ).fetchall()
    }
    return written | stage3


def merchant_defaults(con: Connection, opening: date, closing: date) -> set[int]:
    """Merchants with a credit event or a non-legacy trade write-off in the period."""
    rows = con.execute(
        "SELECT merchant_id FROM merchants WHERE credit_event_date > ? AND credit_event_date <= ? "
        "UNION SELECT counterparty_id FROM write_offs WHERE exposure_class = 'trade_receivables' "
        "AND reason <> 'legacy_clean_up' AND write_off_date > ? AND write_off_date <= ?",
        [opening, closing, opening, closing],
    ).fetchall()
    return {int(r[0]) for r in rows}


def monitoring_report(con: Connection, closing_run: str) -> dict[str, Any]:
    closing, version, _ = run_meta(con, closing_run)
    row = con.execute("SELECT opening_run_id FROM runs WHERE run_id = ?", [closing_run]).fetchone()
    if row is None or row[0] is None:
        raise LookupError("monitoring needs a closing run with an opening run (`make close`)")
    opening_run = str(row[0])
    opening, _, _ = run_meta(con, opening_run)
    params = load_params(con, version)
    mon = params.get("monitoring")
    days = (closing - opening).days

    # discrimination
    cap_pd = _capital_pd(con, opening_run)
    cap_def = capital_defaults(con, opening, closing_run, closing)
    ids = sorted(cap_pd)
    cap_gini = gini([cap_pd[i] for i in ids], [i in cap_def for i in ids])
    merchants = con.execute(
        "SELECT merchant_id, internal_rating FROM merchants WHERE credit_event_date IS NULL OR "
        "credit_event_date > ?",
        [opening],
    ).fetchall()
    m_def = merchant_defaults(con, opening, closing)
    grade_pd = {g: float(params.grade_pd(g)) for g in range(1, 11)}
    m_gini = gini([grade_pd[int(r)] for _, r in merchants], [int(m) in m_def for m, _ in merchants])
    dev = mon["development_gini"]
    discrimination = [
        {
            "model": name,
            "population": n,
            "defaults": d,
            "gini": g,
            "development_gini": float(dev[name]),
            "alert": float(dev[name]) - g > float(mon["gini_drop_alert"]),
        }
        for name, n, d, g in (
            ("capital_behavioural_pd", len(ids), len(cap_def & set(ids)), cap_gini),
            ("merchant_internal_grade", len(merchants), len(m_def), m_gini),
        )
    ]

    # calibration per internal grade over the period
    conf = float(mon["calibration_confidence"])
    calibration = []
    for g in range(1, 11):
        pop = [int(m) for m, r in merchants if int(r) == g]
        if not pop:
            continue
        pred = float(period_hazard(params.grade_pd(g), days, params.day_count()))
        c = calibrate_grade(str(g), len(pop), sum(1 for m in pop if m in m_def), pred)
        calibration.append({**c.__dict__, "fails": c.fails(conf)})

    # stability: Capital PD distribution and the internal-grade mix of the Capital book
    bins = int(mon["psi_bins"])
    open_pd = list(cap_pd.values())
    close_pd = list(_capital_pd(con, closing_run).values())
    edges = quantile_edges(open_pd, bins)
    grade_mix = {}
    for label, rid in (("opening", opening_run), ("closing", closing_run)):
        grade_mix[label] = dict(
            con.execute(
                "SELECT m.internal_rating, count(*) FROM run_results r JOIN capital_advances a "
                "ON a.advance_id = r.exposure_id JOIN merchants m USING (merchant_id) WHERE "
                "r.run_id = ? AND r.exposure_class = 'capital' AND r.scenario = 'weighted' "
                "GROUP BY 1",
                [rid],
            ).fetchall()
        )
    grades = list(range(1, 11))
    stability = []
    for name, value in (
        ("capital_pd_score", psi(bin_shares(open_pd, edges), bin_shares(close_pd, edges))),
        (
            "capital_internal_grade_mix",
            psi(
                [grade_mix["opening"].get(g, 0) for g in grades],
                [grade_mix["closing"].get(g, 0) for g in grades],
            ),
        ),
    ):
        stability.append(
            {
                "measure": name,
                "psi": value,
                "status": psi_status(value, float(mon["psi_watch"]), float(mon["psi_redevelop"])),
            }
        )

    # loss backtest: allowance at opening vs losses realised in the period, by class
    exp = dict(
        con.execute(
            "SELECT exposure_class, sum(ecl_cents) / 100 FROM run_results WHERE run_id = ? AND "
            "scenario = 'weighted' AND list_contains(?, exposure_class) GROUP BY 1",
            [opening_run, list(IFRS9_CLASSES)],
        ).fetchall()
    )
    real = dict(
        con.execute(
            "SELECT exposure_class, sum(amount_cents) / 100 FROM write_offs "
            "WHERE write_off_date > ? "
            "AND write_off_date <= ? GROUP BY 1",
            [opening, closing],
        ).fetchall()
    )
    one_offs = con.execute(
        "SELECT sum(amount_cents) / 100 FROM write_offs WHERE exposure_class = "
        "'trade_receivables' AND reason IN ('single_counterparty_event', 'legacy_clean_up') "
        "AND write_off_date > ? AND write_off_date <= ?",
        [opening, closing],
    ).fetchone()
    thr = float(mon["backtest_variance"])
    tests = [
        Backtest(c, float(exp.get(c, 0) or 0), float(real.get(c, 0) or 0))
        for c in IFRS9_CLASSES
        if exp.get(c) or real.get(c)
    ]
    oo = float(one_offs[0] or 0) if one_offs else 0.0
    # baseline book: drop the one-off names from both sides
    one_off_names_allowance = con.execute(
        "SELECT sum(r.ecl_cents) / 100 FROM run_results r JOIN receivables v ON v.receivable_id "
        "= r.exposure_id WHERE r.run_id = ? AND r.exposure_class = 'trade_receivables' AND "
        "r.scenario = 'weighted' AND v.counterparty_id IN (SELECT counterparty_id FROM write_offs "
        "WHERE reason IN ('single_counterparty_event', 'legacy_clean_up') AND write_off_date > ? "
        "AND write_off_date <= ?)",
        [opening_run, opening, closing],
    ).fetchone()
    oo_allow = float(one_off_names_allowance[0] or 0) if one_off_names_allowance else 0.0
    tests.append(
        Backtest(
            "trade_receivables excluding one-off events",
            float(exp.get("trade_receivables", 0) or 0) - oo_allow,
            float(real.get("trade_receivables", 0) or 0) - oo,
        )
    )
    no_history = {c for c in IFRS9_CLASSES if not real.get(c)}

    def note(label: str) -> str | None:
        if label in no_history:
            return "no realised losses in the synthetic history for this class"
        if label.startswith("trade_receivables"):
            return "allowance is lifetime; realised is one half-year of write-offs"
        return None

    backtest = [
        {
            "label": t.label,
            "expected_eur": t.expected,
            "realised_eur": t.realised,
            "variance": t.variance,
            "explain": t.needs_explanation(thr),
            "note": note(t.label),
        }
        for t in tests
    ]

    # sensitivities stored with the run
    base = dict(
        con.execute(
            "SELECT exposure_class, sum(ecl_cents) FROM run_results WHERE run_id = ? AND "
            "scenario = 'weighted' GROUP BY 1",
            [closing_run],
        ).fetchall()
    )
    sens = con.execute(
        "SELECT exposure_class, driver, shock, ecl_cents FROM run_sensitivities WHERE run_id = ? "
        "ORDER BY 1, 2, 3",
        [closing_run],
    ).fetchall()
    sensitivity = [
        {
            "exposure_class": c,
            "driver": d,
            "shock": s,
            "ecl_eur": e / 100,
            "change_eur": (e - int(base.get(c, 0))) / 100,
        }
        for c, d, s, e in sens
    ]
    return {
        "opening_run_id": opening_run,
        "period_days": days,
        "discrimination": discrimination,
        "calibration": calibration,
        "stability": stability,
        "backtest": backtest,
        "sensitivity": sensitivity,
        "thresholds": {k: (float(v) if not isinstance(v, dict) else v) for k, v in mon.items()},
        "sensitivity_shock": float(Decimal(str(params.get("sensitivity_shock")))),
    }
