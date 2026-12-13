"""Phase 1 acceptance: generated totals match the calibration targets within 1%."""

import pandas as pd
import pytest

from datagen.config import load_config
from datagen.generate import generate
from db.calibration import calibration_report
from db.store import Connection


def test_every_calibration_target_within_tolerance(seeded_db: Connection) -> None:
    report = calibration_report(seeded_db)
    checked = [r for r in report if r.target is not None]
    assert len(checked) >= 24
    failures = [
        f"{r.group} / {r.label}: target {r.target}, actual {r.actual}"
        for r in checked
        if not r.passed
    ]
    assert not failures, "\n".join(failures)


@pytest.mark.parametrize(
    ("label", "expected"),
    [
        ("Total", 803.8),
        ("In-store (point of sale)", 175.7),
    ],
)
def test_volume_headlines(seeded_db: Connection, label: str, expected: float) -> None:
    row = next(r for r in calibration_report(seeded_db) if r.label == label)
    assert row.actual == pytest.approx(expected, rel=0.01)


def test_single_counterparty_event_is_one_merchant(seeded_db: Connection) -> None:
    rows = seeded_db.execute(
        "SELECT w.counterparty_id, m.account_status, m.watchlist_flag, m.size_tier "
        "FROM write_offs w JOIN merchants m ON m.merchant_id = w.counterparty_id "
        "WHERE w.reason = 'single_counterparty_event'"
    ).fetchall()
    assert len(rows) == 1
    _, status, watch, tier = rows[0]
    assert (status, watch, tier) == ("offboarded", True, "enterprise")


def test_capital_book_has_staging_test_cases(seeded_db: Connection) -> None:
    """Phase 3 needs open advances that trip each stage trigger."""
    row = seeded_db.execute(
        """
        WITH last30 AS (
            SELECT a.advance_id, a.expected_daily_pace_cents AS pace,
                   sum(r.collected_cents) FILTER (WHERE r.business_date > DATE '2026-05-31') AS c30,
                   max(r.business_date) FILTER (WHERE r.collected_cents > 0) AS last_paid
            FROM capital_advances a JOIN capital_repayments r USING (advance_id)
            WHERE a.status = 'active' GROUP BY ALL
        )
        SELECT count(*) FILTER (WHERE c30 < 0.5 * pace * 30),
               count(*) FILTER (WHERE last_paid <= DATE '2026-05-31'),
               count(*) FILTER (WHERE last_paid <= DATE '2026-04-01')
        FROM last30
        """
    ).fetchone()
    assert row is not None
    pace_deficit, no_pay_30, no_pay_90 = row
    assert pace_deficit > 1000
    assert no_pay_30 > 300
    assert no_pay_90 > 100


def test_snapshot_recorded(seeded_db: Connection) -> None:
    rows = seeded_db.execute("SELECT seed, config_hash FROM data_snapshots").fetchall()
    cfg = load_config()
    assert rows == [(cfg.seed, cfg.hash())]


def test_generator_is_deterministic() -> None:
    cfg = load_config()
    a, b = generate(cfg), generate(cfg)
    for name in a.tables:
        pd.testing.assert_frame_equal(a.tables[name], b.tables[name], obj=name)
    pd.testing.assert_frame_equal(next(a.merchant_daily_chunks()), next(b.merchant_daily_chunks()))


def test_state_dates_only_where_the_state_exists(seeded_db: Connection) -> None:
    """A merchant has a credit-event / watchlist / status date only if it has that state."""
    row = seeded_db.execute(
        "SELECT count(*) FILTER (WHERE (credit_event IS NULL) <> (credit_event_date IS NULL)), "
        "count(*) FILTER (WHERE watchlist_flag <> (watchlist_date IS NOT NULL)), "
        "count(*) FILTER (WHERE (account_status = 'active') <> (status_date IS NULL)) "
        "FROM merchants"
    ).fetchone()
    assert row == (0, 0, 0)
