"""Post-model adjustments (overlays) for risks the model cannot see yet.

Each overlay has an owner, a rationale, an amount, an effective date and an expiry, and
needs approval by someone other than its owner. It applies to a run only while approved
and effective: effective_date <= reporting date < expiry_date. Overlays are reported
separately from model ECL, never folded into it.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date


class OverlayError(ValueError):
    pass


@dataclass(frozen=True)
class Overlay:
    overlay_id: int
    exposure_class: str
    segment: str | None
    amount_cents: int  # positive adds to the allowance, negative releases
    rationale: str
    owner: str
    approver: str | None
    effective_date: date
    expiry_date: date
    status: str  # proposed | approved | rejected | expired


def validate(o: Overlay, known_classes: Sequence[str]) -> None:
    if o.exposure_class not in known_classes:
        raise OverlayError(f"unknown exposure class '{o.exposure_class}'")
    if not o.rationale.strip():
        raise OverlayError("an overlay needs a rationale")
    if not o.owner.strip():
        raise OverlayError("an overlay needs an owner")
    if o.amount_cents == 0:
        raise OverlayError("an overlay amount cannot be zero")
    if o.expiry_date <= o.effective_date:
        raise OverlayError("expiry must be after the effective date")


def check_approver(o: Overlay, approver: str) -> None:
    if not approver.strip():
        raise OverlayError("an approver is required")
    if approver == o.owner:
        raise OverlayError("the owner cannot approve their own overlay (four-eyes)")


def is_active(o: Overlay, reporting_date: date) -> bool:
    """Approved overlays apply between effective date and expiry. An overlay now marked
    'expired' was approved, so a run as of an earlier date still sees it."""
    return (
        o.status in ("approved", "expired") and o.effective_date <= reporting_date < o.expiry_date
    )


def is_expired(o: Overlay, as_of: date) -> bool:
    return o.status == "approved" and as_of >= o.expiry_date


@dataclass(frozen=True)
class AppliedOverlay:
    overlay_id: int
    exposure_class: str
    segment: str | None
    amount_cents: int


def apply_overlays(overlays: Sequence[Overlay], reporting_date: date) -> list[AppliedOverlay]:
    return [
        AppliedOverlay(o.overlay_id, o.exposure_class, o.segment, o.amount_cents)
        for o in overlays
        if is_active(o, reporting_date)
    ]


def overlay_totals(applied: Sequence[AppliedOverlay]) -> dict[str, int]:
    totals: dict[str, int] = defaultdict(int)
    for a in applied:
        totals[a.exposure_class] += a.amount_cents
    return dict(totals)
