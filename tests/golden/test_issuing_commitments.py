"""Golden tests: Issuing negative balances (class 5) and undrawn Capital offers (class 7)."""

from decimal import Decimal as D

import pytest

from engine.commitments import CapitalOffer, commitment_ecl
from engine.issuing import NegativeBalance, issuing_ecl
from engine.params import ParameterSet


def neg(
    dpd: int, status: str = "active", event: str | None = None, watch: bool = False
) -> NegativeBalance:
    return NegativeBalance(1, 1, 200_000, dpd, 6, watch, status, event)


@pytest.mark.parametrize(("dpd", "stage", "cents"), [(10, 1, 691), (45, 2, 691), (95, 3, 174_900)])
def test_issuing_by_days_in_arrears(params: ParameterSet, dpd: int, stage: int, cents: int) -> None:
    """2,000 EUR, grade 6. Stages 1 and 2: horizon 180 days (life < 12 months),
    PD = 1 - 0.992^(180/365); x 0.8745 weighted LGD = 6.91 EUR.
    Stage 3 (90+ days): 2,000 x 0.8745 = 1,749.00 EUR."""
    (r,) = issuing_ecl([neg(dpd)], params)
    assert (r.stage, r.result.ecl_cents) == (stage, cents)


def test_issuing_merchant_events(params: ParameterSet) -> None:
    rows = [neg(0, status="offboarded"), neg(0, event="insolvent"), neg(0, watch=True)]
    assert [r.stage for r in issuing_ecl(rows, params)] == [3, 3, 2]


def offer(status: str = "active", watch: bool = False) -> CapitalOffer:
    return CapitalOffer(1, 1, 4_000_000, D("0.30"), 6, watch, status, None)


def test_undrawn_offer_ccf(params: ParameterSet) -> None:
    """40,000 x CCF 30% = 12,000 EAD; x 0.8% x 0.735 = 70.56 EUR."""
    (r,) = commitment_ecl([offer()], params)
    assert r.ead_cents == 1_200_000 and r.stage == 1
    assert r.result.ecl_cents == 7_056


def test_offer_to_offboarded_merchant_is_withdrawn(params: ParameterSet) -> None:
    (r,) = commitment_ecl([offer(status="offboarded")], params)
    assert r.withdrawn and r.ead_cents == 0 and r.result.ecl_cents == 0


def test_offer_watchlist_is_stage_2(params: ParameterSet) -> None:
    (r,) = commitment_ecl([offer(watch=True)], params)
    assert r.stage == 2
