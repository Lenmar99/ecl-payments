"""Money helpers. Storage is integer cents (EUR); reports use Decimal."""

from decimal import ROUND_HALF_EVEN, Decimal

CENTS_PER_EUR = 100


def eur_to_cents(amount: Decimal | int | str) -> int:
    """Convert a EUR amount to integer cents, rounding half to even."""
    cents = (Decimal(amount) * CENTS_PER_EUR).quantize(Decimal(1), rounding=ROUND_HALF_EVEN)
    return int(cents)


def cents_to_eur(cents: int) -> Decimal:
    """Convert integer cents to a EUR Decimal with two places."""
    return (Decimal(cents) / CENTS_PER_EUR).quantize(Decimal("0.01"))


def eur_to_usd(amount_eur: Decimal, fx_eur_usd: Decimal) -> Decimal:
    """Presentation-only conversion; fx_eur_usd comes from model_parameters."""
    return (amount_eur * fx_eur_usd).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)
