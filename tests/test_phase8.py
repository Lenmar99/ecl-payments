"""Phase 8 acceptance: the H1 2026 replay, stress tests and monitoring on the seeded book."""

from decimal import Decimal
from typing import Any

import pytest

from datagen.config import load_config
from db.close import close_period
from db.monitoring import monitoring_report
from db.replay import build_replay, replay_summary
from db.store import Connection
from db.stress import run_stress, stress_result

TARGETS = load_config().targets["targets"]
OPENING = TARGETS["opening_balance_sheet"]["date"]


@pytest.fixture(scope="module")
def closing(seeded_db: Connection) -> str:
    return close_period(seeded_db, OPENING)[1]


@pytest.fixture(scope="module")
def replay(seeded_db: Connection, closing: str) -> dict[str, Any]:
    return replay_summary(seeded_db, build_replay(seeded_db))


def test_replay_baseline_is_about_2_6m_per_half(replay: dict[str, Any]) -> None:
    """Model charge on the book without the one-off names vs the reported H1 2025 charge
    (2.620m): within the 20% variance the spec allows before an explanation is required."""
    b = replay["baseline"]
    assert b["reported_eur"] == TARGETS["pnl_charge_eur"]["h1_2025"]
    assert abs(b["variance"]) <= 0.20, b


def test_replay_stress_is_about_13_4m(replay: dict[str, Any]) -> None:
    """Single counterparty impairment + legacy clean-up vs 16.064 - 2.620 = 13.444m."""
    s = replay["stress"]
    assert s["reported_eur"] == pytest.approx(13.444e6)
    assert abs(s["variance"]) <= 0.01, s


def test_replay_matches_the_reported_h1_2026_charge(replay: dict[str, Any]) -> None:
    """Baseline + one-offs recognised at write-off vs the reported 16.064m (15.385 + 0.679)."""
    t = replay["reported_basis_total"]
    assert t["reported_eur"] == TARGETS["pnl_charge_eur"]["h1_2026"]
    assert abs(t["variance"]) <= 0.05, t


def test_model_provisions_the_counterparty_failure_earlier(replay: dict[str, Any]) -> None:
    """Phase 8 acceptance: the model has at least half of the single-counterparty loss in the
    allowance at a month-end before the write-off, and the legacy balances before 2026."""
    mb = replay["model_basis"]
    first = mb["single_counterparty_first_month_end_half_provisioned"]
    assert first is not None and first < mb["single_counterparty_write_off_date"]
    assert first[:7] < mb["single_counterparty_write_off_date"][:7]  # an earlier month
    assert mb["legacy_share_provisioned_at_opening"] >= 0.8
    # recognised in the period the risk appeared: the H1 charge is below write-off recognition
    assert mb["h1_charge_eur"] < replay["reported_basis_total"]["replay_eur"]


def test_single_name_failure(seeded_db: Connection, closing: str) -> None:
    top = seeded_db.execute(
        "SELECT merchant_id FROM merchant_liability_results WHERE run_id = ? "
        "ORDER BY nead_cents DESC LIMIT 1",
        [closing],
    ).fetchone()
    assert top is not None
    r = stress_result(
        seeded_db, run_stress(seeded_db, "single_name", {"merchant_ids": [int(top[0])]}, closing)
    )
    lines = {ln["exposure_class"]: ln for ln in r["lines"]}
    assert lines["merchant_liability_economic"]["increase_eur"] > 0
    assert lines["cash_at_banks"]["increase_eur"] == 0
    assert r["increase_total_share_of_own_funds"] == pytest.approx(
        r["increase_total_eur"] / r["own_funds_eur"]
    )


def test_correlated_downturn_raises_every_class(seeded_db: Connection, closing: str) -> None:
    r = stress_result(seeded_db, run_stress(seeded_db, "correlated_downturn", {}, closing))
    assert all(ln["increase_eur"] >= 0 for ln in r["lines"])
    assert r["increase_ifrs9_eur"] > 0


def test_airline_shock_hits_airline_exposure_only(seeded_db: Connection, closing: str) -> None:
    sid = run_stress(
        seeded_db,
        "sector_shock",
        {"sector_shocks": [{"index": "airline_index", "points": 30}]},
        closing,
    )
    lines = {ln["exposure_class"]: ln for ln in stress_result(seeded_db, sid)["lines"]}
    assert lines["merchant_liability_economic"]["increase_eur"] > 0
    assert lines["cash_at_banks"]["increase_eur"] == 0
    assert lines["settlement_receivables_fi"]["increase_eur"] == 0
    with pytest.raises(ValueError):
        run_stress(seeded_db, "sector_shock", {}, closing)


def test_monitoring_report(seeded_db: Connection, closing: str) -> None:
    rep = monitoring_report(seeded_db, closing)
    assert {d["model"] for d in rep["discrimination"]} == {
        "capital_behavioural_pd",
        "merchant_internal_grade",
    }
    assert all(-1 <= d["gini"] <= 1 for d in rep["discrimination"])
    # defaults follow grade PD in the data, so the grade discriminates
    grade = next(d for d in rep["discrimination"] if d["model"] == "merchant_internal_grade")
    assert grade["gini"] > 0.3
    assert len(rep["calibration"]) == 10
    assert {s["measure"] for s in rep["stability"]} == {
        "capital_pd_score",
        "capital_internal_grade_mix",
    }
    assert any(b["label"] == "trade_receivables excluding one-off events" for b in rep["backtest"])


def test_every_run_stores_sensitivities(seeded_db: Connection, closing: str) -> None:
    rows = seeded_db.execute(
        "SELECT exposure_class, count(*) FROM run_sensitivities WHERE run_id = ? GROUP BY 1",
        [closing],
    ).fetchall()
    assert rows and all(n == 6 for _, n in rows)  # 3 drivers x +/-10%
    pd_up, base = seeded_db.execute(
        "SELECT (SELECT sum(ecl_cents) FROM run_sensitivities WHERE run_id = ? AND driver = "
        "'lgd' AND shock > 0 AND exposure_class = 'capital'), (SELECT sum(ecl_cents) FROM "
        "run_results WHERE run_id = ? AND scenario = 'weighted' AND exposure_class = 'capital')",
        [closing, closing],
    ).fetchone()
    assert Decimal(pd_up) / Decimal(base) == pytest.approx(Decimal("1.1"), abs=Decimal("0.01"))
