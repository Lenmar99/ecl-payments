# Hybrid expected credit loss model: documentation

**Status:** prototype on synthetic data calibrated to illustrative H1 2026 targets for a reference payments acquirer.
**Owner:** credit risk (first line). **Validation:** independent model validation (second line).
**Controls tested by:** internal audit (third line). Specification: `docs/ecl-concept.md`.

## 1. Purpose and scope

One engine calculates expected credit loss (ECL) for every credit exposure of a payments acquirer
with a banking licence and reports it two ways:

- **Accounting view:** the IFRS 9 allowance and P&L charge, reconciled to write-offs.
- **Economic view:** expected loss on the off-balance-sheet merchant potential liability, used for
  deposits, pricing and limits. An IAS 37 provision is booked only when an outflow is probable.

| # | Exposure class | Basis | Method |
| --- | --- | --- | --- |
| 1 | Merchant potential liability | Economic; IAS 37 when probable | PD × LGD × net exposure at default, scenario-weighted |
| 2 | Capital (merchant cash advances) | IFRS 9 general approach | Three stages; behavioural PD; 12-month or lifetime |
| 3 | Trade receivables | IFRS 9 simplified approach | Provision matrix; individual assessment of large or weak names |
| 4 | Receivables from merchants and financial institutions | IFRS 9 | Rating-based PD (schemes, partners); merchant PD (negative balances) |
| 5 | Issuing negative balances | IFRS 9 general approach | Grade PD; staging on days in arrears |
| 6 | Cash at central and commercial banks | IFRS 9, low-credit-risk exemption | Rating PD × senior unsecured LGD, 12 months |
| 7 | Undrawn Capital offers | IFRS 9 loan commitments | Credit conversion factor × PD × LGD |

Bank guarantees and letters of credit issued (€116.4m) are recorded but carry no ECL: their
beneficiaries are not disclosed and they are assumed to secure the acquirer's own obligations.

## 2. Methodology

**Core sum.** ECL = Σ_s w_s Σ_t S_(t−1) · h_t · LGD_t · EAD_t · DF_t, where w is the scenario weight,
S the survival probability, h the conditional default probability in period t and DF the discount
factor (effective interest rate; zero for non-interest exposures). Exact decimal arithmetic; the
weighted total is rounded once, half to even, to whole cents.

**Probability of default.** Internal grades 1–10 map to through-the-cycle 12-month PDs; financial
institutions use external ratings. Horizons convert with a constant hazard,
1 − (1 − PD)^(days/365). Capital adds a behavioural shift on the logit scale from repayment pace,
days without payment and sales decline. The macro satellite model moves every merchant-based PD
by scenario: logit(PD_s) = logit(PD_TTC) + β·(X_s − X̄) + β_sector·(100 − index)/10, averaged over
the first four quarters of each scenario path.

**Loss given default.** Base LGD in the base and upside scenarios, downturn LGD in the downside and
severe scenarios, by class.

**Staging (Capital and Issuing).** Stage 3: no repayment for 90 days, offboarded, insolvent or under
fraud investigation (Issuing: 90 days in arrears). Stage 2: repayment pace below 50% of expected for
30 days, no repayment for 30 days, sales down 40% against the prior 90 days, PD doubled since
origination and above 1%, or watchlist (Issuing: 30 days in arrears). Stage 1 uses a 12-month
horizon, stage 2 the remaining life (outstanding ÷ recent repayment pace, capped at 540 days),
stage 3 PD = 100%.

**Trade receivables.** Loss rate = base rate (aging bucket) × segment multiplier × forward-looking
factor (scenario), capped at 100%. Names above €250k, on the watchlist or inactive are assessed
individually: credit-impaired (PD = 100%) if any invoice is more than 90 days past due or the
merchant is offboarded (cross-default). Balances more than 365 days past due are due for write-off.

**Merchant liability.** Gross exposure per payment method = undelivered goods (daily volume ×
fulfilment days × pre-default volume uplift × claim share) + chargebacks (volume in the dispute
window × chargeback rate × default uplift) + refunds (volume in a 30-day return window × refund rate
× 1.5). Net exposure = gross − payables held − deposit − guarantees and letters of credit −
settlements withheld, floored at zero. Required deposit = coverage by grade × severe net exposure
before deposits.

**Overlays.** Post-model adjustments with an owner, rationale, amount, effective date and expiry,
approved by someone other than the owner, reported separately from model ECL.

**Reconciliation.** Allowance movement (IFRS 7) per class and stage between an opening and a closing
run; the identity P&L charge = write-offs + closing − opening − recoveries must hold to zero
difference or the closing run is blocked.

**US GAAP basis (CECL, ASC 326).** Every run is also valued under US GAAP, with the same data,
PDs, LGDs, exposures, scenarios and overlays, and stored separately (`run_results_us_gaap`). There
are no stages: every asset carries lifetime expected loss from recognition, and credit-impaired
assets are treated as in stage 3. Forecast scenario PDs apply for 365 days, then the annual PD
reverts straight-line over 180 days to the long-run PD (without the macro shift). Capital and
Issuing use lifetime for every exposure. Cash at banks has no low-credit-risk exemption: central
banks carry a zero-loss expectation, and commercial-bank cash runs over a 30-day contractual life.
Undrawn Capital offers are unconditionally cancellable, so they carry no allowance. Trade,
settlement and negative merchant balances are already lifetime and carry over unchanged. For
merchant liability, an ASC 450 accrual replaces the IAS 37 provision: it is booked only when a loss
is likely to occur (insolvency), at the low end of the scenario range. The US GAAP charge uses the
same identity, write-offs and recoveries. Shown on the IFRS 9 vs US GAAP screen.

## 3. Data and calibration

Synthetic portfolio with a fixed seed (`make seed`), calibrated to 28 targets within 1%: processed
volume by pillar and in store, net revenue by region and pillar, the balance sheet at 30 June 2026
and its 31 December 2025 comparatives, write-offs for H1 2025 and H1 2026, and the placeholder
Capital book (€500m, 20,000 advances). Results: `docs/calibration.md`.

## 4. Validation and monitoring

Shown on the Model monitoring screen for every closing run: discrimination (Gini, alert if more than
10 points below development), calibration by grade (binomial and Jeffreys tests at 95%), stability
(PSI: watch above 0.10, redevelop above 0.25), loss backtest (explain variances above 20%) and the
sensitivity of ECL to ±10% PD, LGD and adverse scenario weights. The H1 2026 replay (Stress lab)
shows the model provisioning the single-counterparty failure in February rather than at write-off
in May, and the legacy balances before 2026.

**Known findings on the current data:** the Capital behavioural PD discriminates less than its
development benchmark; grades 7–10 default more often than their PDs predict. Both need
recalibration on real loss history before use.

## 5. Limitations and key assumptions

- All parameters are industry-style placeholders; the Capital book size is not disclosed.
- The H1 2026 split between the single-counterparty event (€9.0m) and the legacy clean-up (€4.4m) is
  an assumption; the reference figures do not split it.
- Behavioural PD weights for Capital are fixed, not estimated.
- The scenario PD uses the average shift of the first four quarters for all horizons.
- Refund exposure uses a return window and a smaller uplift than the specification's dispute-window
  formula, which would exceed all payables held.
- Merchant states (status, watchlist, credit events) carry effective dates; ratings do not, so a run
  as of an earlier date uses today's ratings.
- The deposit appetite by grade is a placeholder and produces a large aggregate shortfall.
- Identification is by user name only; production needs single sign-on.
- US GAAP basis: treating merchant cash advances as amortized-cost financial assets in scope of
  ASC 326, and undrawn offers as unconditionally cancellable, are accounting-policy assumptions.
  The forecast and reversion periods are placeholders.

## 6. Governance

- **Roles:** analysts run the engine, run stress tests, propose overlays and request parameter
  changes; approvers approve or reject (never their own request); viewers read.
- **Parameter changes:** requested, then approved by a second person; approval creates a new
  version. Versions are never edited, so every past run keeps its parameter set.
- **Runs are immutable** and record their parameter-set hash and data snapshot. Any run can be
  reproduced from its ID (`make reproduce RUN=...`): the data snapshot and parameter hash are
  checked and every result row must come back identical.
- **Audit log:** append-only and hash-chained; every governance action (runs, stress tests,
  replays, exports, overlays, parameter requests and approvals) records who, what, before and after.
  Verification runs on every view of the log.
- **Exports:** CSV, XLSX and PDF per run, each carrying the run's lineage and logged.

The parameter table below is generated from the parameter version of the selected run.
