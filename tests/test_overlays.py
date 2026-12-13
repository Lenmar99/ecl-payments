"""Phase 5 acceptance: overlays are logged, need four-eyes approval, and expire."""

from datetime import date

import pytest

from db import overlays as reg
from db.store import Connection, connect, migrate
from engine.overlays import Overlay, OverlayError, apply_overlays, is_active, overlay_totals

CLASSES = ("trade_receivables", "capital")


@pytest.fixture
def con() -> Connection:
    c = connect(":memory:")
    migrate(c)
    return c


def propose(con: Connection, **kw: object) -> int:
    args: dict[str, object] = dict(
        user="analyst_a",
        exposure_class="capital",
        segment="new_products",
        amount_cents=80_000_000,
        rationale="No loss history for agentic commerce",
        effective_date=date(2026, 6, 30),
        expiry_date=date(2026, 9, 30),
    )
    args.update(kw)
    return reg.propose(con, known_classes=CLASSES, **args)  # type: ignore[arg-type]


def audit_actions(con: Connection) -> list[tuple[str, str]]:
    return [
        (r[0], r[1])
        for r in con.execute("SELECT user_name, action FROM audit_log ORDER BY event_id").fetchall()
    ]


def test_lifecycle_is_logged(con: Connection) -> None:
    oid = propose(con)
    reg.approve(con, oid, "credit_committee")
    reg.renew(con, oid, "analyst_a", date(2026, 12, 31))
    reg.approve(con, oid, "credit_committee")
    assert reg.expire(con, date(2027, 1, 1)) == [oid]
    assert reg.get(con, oid).status == "expired"
    assert audit_actions(con) == [
        ("analyst_a", "overlay.propose"),
        ("credit_committee", "overlay.approve"),
        ("analyst_a", "overlay.renew"),
        ("credit_committee", "overlay.approve"),
        ("system", "overlay.expire"),
    ]
    before, after = con.execute(
        "SELECT before_value, after_value FROM audit_log WHERE action = 'overlay.renew'"
    ).fetchone()
    assert '"expiry_date": "2026-09-30"' in before and '"expiry_date": "2026-12-31"' in after


def test_owner_cannot_approve_own_overlay(con: Connection) -> None:
    oid = propose(con)
    with pytest.raises(OverlayError, match="four-eyes"):
        reg.approve(con, oid, "analyst_a")
    assert reg.get(con, oid).status == "proposed"


@pytest.mark.parametrize(
    ("kw", "message"),
    [
        ({"rationale": "  "}, "rationale"),
        ({"user": ""}, "owner"),
        ({"amount_cents": 0}, "zero"),
        ({"expiry_date": date(2026, 6, 30)}, "expiry"),
        ({"exposure_class": "nonsense"}, "unknown"),
    ],
)
def test_overlay_needs_owner_rationale_amount_and_expiry(
    con: Connection, kw: dict[str, object], message: str
) -> None:
    with pytest.raises(OverlayError, match=message):
        propose(con, **kw)


def test_rejected_and_proposed_overlays_never_apply(con: Connection) -> None:
    a, b = propose(con), propose(con)
    reg.reject(con, b, "credit_committee")
    assert apply_overlays(reg.list_all(con), date(2026, 7, 31)) == []
    reg.approve(con, a, "credit_committee")
    applied = apply_overlays(reg.list_all(con), date(2026, 7, 31))
    assert [x.overlay_id for x in applied] == [a]


def test_overlay_applies_only_between_effective_and_expiry() -> None:
    o = Overlay(
        1, "capital", None, 100, "r", "a", "b", date(2026, 6, 30), date(2026, 9, 30), "approved"
    )
    assert not is_active(o, date(2026, 6, 29))
    assert is_active(o, date(2026, 6, 30))
    assert is_active(o, date(2026, 9, 29))
    assert not is_active(o, date(2026, 9, 30))  # expires on its expiry date
    lapsed = Overlay(**{**o.__dict__, "status": "expired"})
    assert is_active(lapsed, date(2026, 7, 31))  # history: it applied before it lapsed
    assert not is_active(lapsed, date(2026, 9, 30))
    proposed = Overlay(**{**o.__dict__, "status": "proposed"})
    assert not is_active(proposed, date(2026, 7, 31))


def test_overlay_totals_by_class() -> None:
    os_ = [
        Overlay(
            1, "capital", None, 100, "r", "a", "b", date(2026, 1, 1), date(2027, 1, 1), "approved"
        ),
        Overlay(
            2, "capital", None, -30, "r", "a", "b", date(2026, 1, 1), date(2027, 1, 1), "approved"
        ),
        Overlay(
            3,
            "trade_receivables",
            None,
            50,
            "r",
            "a",
            "b",
            date(2026, 1, 1),
            date(2027, 1, 1),
            "approved",
        ),
    ]
    assert overlay_totals(apply_overlays(os_, date(2026, 6, 30))) == {
        "capital": 70,
        "trade_receivables": 50,
    }


def test_renewal_needs_owner_and_later_expiry(con: Connection) -> None:
    oid = propose(con)
    with pytest.raises(OverlayError, match="owner"):
        reg.renew(con, oid, "someone_else", date(2027, 1, 1))
    with pytest.raises(OverlayError, match="extend"):
        reg.renew(con, oid, "analyst_a", date(2026, 9, 30))
