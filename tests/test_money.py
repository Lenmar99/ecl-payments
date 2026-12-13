from decimal import Decimal

import numpy as np

from datagen.generate import allocate_cents
from engine.money import cents_to_eur, eur_to_cents, eur_to_usd


def test_eur_cents_round_trip() -> None:
    assert eur_to_cents("245573000.00") == 24_557_300_000
    assert eur_to_cents(Decimal("0.005")) == 0  # half to even
    assert eur_to_cents(Decimal("0.015")) == 2
    assert cents_to_eur(1_234_567) == Decimal("12345.67")


def test_usd_is_presentation_only_conversion() -> None:
    assert eur_to_usd(Decimal("100.00"), Decimal("1.15")) == Decimal("115.00")


def test_allocate_cents_is_exact() -> None:
    w = np.array([1.0, 2.0, 3.0, 0.5])
    out = allocate_cents(1_000_001, w)
    assert out.sum() == 1_000_001
    assert out.dtype == np.int64
