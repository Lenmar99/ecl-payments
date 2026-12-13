"""Overlay register: propose, approve, reject, renew, expire. Every action is audited."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import yaml

from db.audit import audit, next_id
from db.store import Connection
from engine.overlays import Overlay, OverlayError, check_approver, is_expired, validate

COLUMNS = (
    "overlay_id, exposure_class, segment, amount_cents, rationale, owner, approver, "
    "effective_date, expiry_date, status"
)


def _row_to_overlay(row: tuple[Any, ...]) -> Overlay:
    return Overlay(*row)


def get(con: Connection, overlay_id: int) -> Overlay:
    row = con.execute(
        f"SELECT {COLUMNS} FROM overlays WHERE overlay_id = ?", [overlay_id]
    ).fetchone()
    if row is None:
        raise LookupError(f"overlay {overlay_id} not found")
    return _row_to_overlay(row)


def list_all(con: Connection) -> list[Overlay]:
    rows = con.execute(f"SELECT {COLUMNS} FROM overlays ORDER BY overlay_id").fetchall()
    return [_row_to_overlay(r) for r in rows]


def propose(
    con: Connection,
    user: str,
    exposure_class: str,
    segment: str | None,
    amount_cents: int,
    rationale: str,
    effective_date: date,
    expiry_date: date,
    known_classes: tuple[str, ...],
) -> int:
    oid = next_id(con, "overlays", "overlay_id")
    o = Overlay(
        oid,
        exposure_class,
        segment,
        amount_cents,
        rationale,
        user,
        None,
        effective_date,
        expiry_date,
        "proposed",
    )
    validate(o, known_classes)
    con.execute(
        "INSERT INTO overlays (overlay_id, exposure_class, segment, amount_cents, rationale, "
        "owner, approver, approved_at, effective_date, expiry_date, status, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, NULL, NULL, ?, ?, 'proposed', ?)",
        [
            oid,
            exposure_class,
            segment,
            amount_cents,
            rationale,
            user,
            effective_date,
            expiry_date,
            datetime.now(UTC),
        ],
    )
    audit(con, user, "overlay.propose", "overlay", oid, None, o.__dict__)
    return oid


def _set_status(
    con: Connection, o: Overlay, user: str, action: str, status: str, approver: str | None
) -> Overlay:
    con.execute(
        "UPDATE overlays SET status = ?, approver = ?, approved_at = ? WHERE overlay_id = ?",
        [status, approver, datetime.now(UTC) if approver else None, o.overlay_id],
    )
    after = get(con, o.overlay_id)
    audit(con, user, action, "overlay", o.overlay_id, o.__dict__, after.__dict__)
    return after


def approve(con: Connection, overlay_id: int, approver: str) -> Overlay:
    o = get(con, overlay_id)
    if o.status != "proposed":
        raise OverlayError(f"only proposed overlays can be approved (status: {o.status})")
    check_approver(o, approver)
    return _set_status(con, o, approver, "overlay.approve", "approved", approver)


def reject(con: Connection, overlay_id: int, approver: str) -> Overlay:
    o = get(con, overlay_id)
    if o.status != "proposed":
        raise OverlayError(f"only proposed overlays can be rejected (status: {o.status})")
    check_approver(o, approver)
    return _set_status(con, o, approver, "overlay.reject", "rejected", approver)


def renew(con: Connection, overlay_id: int, user: str, new_expiry: date) -> Overlay:
    """Extend an overlay; it goes back to 'proposed' and needs fresh approval."""
    o = get(con, overlay_id)
    if user != o.owner:
        raise OverlayError("only the owner can renew an overlay")
    if new_expiry <= o.expiry_date:
        raise OverlayError("a renewal must extend the expiry date")
    con.execute(
        "UPDATE overlays SET expiry_date = ?, status = 'proposed', approver = NULL, "
        "approved_at = NULL WHERE overlay_id = ?",
        [new_expiry, overlay_id],
    )
    after = get(con, overlay_id)
    audit(con, user, "overlay.renew", "overlay", overlay_id, o.__dict__, after.__dict__)
    return after


def expire(con: Connection, as_of: date, user: str = "system") -> list[int]:
    """Mark approved overlays past their expiry as expired (they stop applying anyway)."""
    expired = [o for o in list_all(con) if is_expired(o, as_of)]
    for o in expired:
        _set_status(con, o, user, "overlay.expire", "expired", o.approver)
    return [o.overlay_id for o in expired]


def load_seed(con: Connection, path: Path, known_classes: tuple[str, ...]) -> list[int]:
    with path.open() as f:
        spec = yaml.safe_load(f)
    ids = []
    for item in spec["overlays"]:
        oid = propose(
            con,
            item["owner"],
            item["exposure_class"],
            item.get("segment"),
            int(round(float(item["amount_eur"]) * 100)),
            " ".join(str(item["rationale"]).split()),
            item["effective_date"],
            item["expiry_date"],
            known_classes,
        )
        if item.get("approve", True):
            approve(con, oid, item["approver"])
        ids.append(oid)
    return ids
