# Calibration: synthetic data vs reference H1 2026 targets

Generated 2026-12-13 13:41 UTC by `make seed`. Seed 20260630, config hash `c711bd2665683dcc`, data snapshot `3cd835a09b150dc4`.
Tolerance: within 1% of target. Result: **28/28 targets pass**.

Targets: `seed/calibration_targets.yaml` (illustrative figures for a reference acquirer, H1 2026). Units: EURbn or EURm as labelled.


## Processed volume

| Item | Unit | Target | Actual | Deviation | Status | Note |
| --- | --- | ---: | ---: | ---: | --- | --- |
| Total | EURbn | 803.80 | 803.80 | -0.000% | pass |  |
| Digital | EURbn | 427.90 | 427.90 | +0.000% | pass |  |
| Unified Commerce | EURbn | 240.90 | 240.90 | -0.000% | pass |  |
| Platforms | EURbn | 135.00 | 135.00 | -0.000% | pass |  |
| In-store (point of sale) | EURbn | 175.70 | 175.70 | +0.000% | pass | 21.9% of volume (reported 22%) |

## Net revenue by region

| Item | Unit | Target | Actual | Deviation | Status | Note |
| --- | --- | ---: | ---: | ---: | --- | --- |
| Emea | EURm | 722.528 | 722.528 | -0.000% | pass | share 55.5% |
| North America | EURm | 358.127 | 358.127 | +0.000% | pass | share 27.5% |
| Asia Pacific | EURm | 136.943 | 136.943 | -0.000% | pass | share 10.5% |
| Latin America | EURm | 85.324 | 85.324 | -0.000% | pass | share 6.5% |

## Net revenue by pillar

| Item | Unit | Target | Actual | Deviation | Status | Note |
| --- | --- | ---: | ---: | ---: | --- | --- |
| Digital | EURm | 719.677 | 719.677 | +0.000% | pass |  |
| Unified Commerce | EURm | 417.704 | 417.704 | -0.000% | pass |  |
| Platforms | EURm | 165.541 | 165.541 | -0.000% | pass |  |

## Balance sheet 30 Jun 2026

| Item | Unit | Target | Actual | Deviation | Status | Note |
| --- | --- | ---: | ---: | ---: | --- | --- |
| Trade and other receivables | EURm | 245.573 | 245.573 | +0.000% | pass |  |
| Receivables from merchants and financial institutions | EURm | 602.813 | 602.813 | +0.000% | pass |  |
| Cash at central banks | EURm | 9,106.305 | 9,106.305 | +0.000% | pass |  |
| Cash at commercial banks | EURm | 3,286.507 | 3,286.507 | +0.000% | pass |  |

## Balance sheet 31 Dec 2025 (opening)

| Item | Unit | Target | Actual | Deviation | Status | Note |
| --- | --- | ---: | ---: | ---: | --- | --- |
| Trade and other receivables | EURm | 217.007 | 217.007 | +0.000% | pass |  |
| Receivables from merchants and financial institutions | EURm | 561.683 | 561.683 | +0.000% | pass |  |
| Cash at central banks | EURm | 7,772.324 | 7,772.324 | +0.000% | pass |  |
| Cash at commercial banks | EURm | 3,025.077 | 3,025.077 | +0.000% | pass |  |

## Balance sheet 30 Jun 2026

| Item | Unit | Target | Actual | Deviation | Status | Note |
| --- | --- | ---: | ---: | ---: | --- | --- |
| Payables to merchants and financial institutions | EURm | 8,097.373 | 8,097.373 | +0.000% | pass |  |
| Guarantees and letters of credit issued | EURm | 116.448 | 116.448 | +0.000% | pass |  |

## Credit losses

| Item | Unit | Target | Actual | Deviation | Status | Note |
| --- | --- | ---: | ---: | ---: | --- | --- |
| Trade receivable write-offs H1 2025 | EURm | 1.956 | 1.956 | +0.000% | pass |  |
| Trade receivable write-offs H1 2026 | EURm | 15.385 | 15.385 | +0.000% | pass |  |
| H1 2026 one-off events (single counterparty + legacy clean-up) | EURm | 13.444 | 13.400 | -0.327% | pass | stress replay inputs; target = 16.064 - 2.620 (split is an assumption) |
| Baseline P&L credit-loss charge H1 2025 | EURm | - | - | - | later phase | target 2.620m is an engine output (phase 8 backtest) |
| Stress replay P&L charge H1 2026 | EURm | - | - | - | later phase | target 16.064m is an engine output (phase 8) |

## Capital book (placeholder, not disclosed)

| Item | Unit | Target | Actual | Deviation | Status | Note |
| --- | --- | ---: | ---: | ---: | --- | --- |
| Outstanding balance | EURm | 500.000 | 500.000 | -0.000% | pass |  |
| Open advances | count | 20,000 | 20,000 | +0.000% | pass |  |
| Largest advance (EUR) | max | 100,000 | 100,000 | - | pass | must not exceed the cap |

## Assumptions behind the synthetic data

- In-store volume split by pillar is not disclosed: Unified Commerce 60% in-store, Platforms takes the remainder, Digital 0%.
- Net revenue = volume x merchant take rate; take rates are raked so both the pillar and the region revenue totals match.
- Payables to merchants and financial institutions are allocated entirely to merchants (settlement delay x daily net settlement) so they can be netted in the merchant liability module.
- Receivables from merchants and financial institutions: 78% due from schemes and settlement partners (current), 22% negative merchant balances (aged; 15% issuing).
- H1 2026 write-offs split (not disclosed): EUR 1.985m business as usual, EUR 9.0m single counterparty, EUR 4.4m legacy merchant-account clean-up. Write-offs for H1 2024, H2 2024 and H2 2025 are placeholders. No recoveries (none reported).
- Capital write-offs on closed advances are tagged `capital` and kept out of the reported trade-receivable line.
- Capital book: placeholder from the spec (EUR 500m, 20,000 open advances, max EUR 100k), plus closed advances for vintage history.
