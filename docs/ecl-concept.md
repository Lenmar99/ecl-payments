# Hybrid Expected Credit Loss Model: Concept and Build Plan

Oct 9, 2026 · @Martynas

## Summary

Build one engine that calculates expected credit loss for every credit exposure a payments acquirer with a banking licence carries, and reports it two ways: an **accounting view** (IFRS 9 allowance, IAS 37 provisions) and an **economic view** (expected loss used for merchant reserves, pricing and limits). That is the hybrid.

- **Accounting view.** Lifetime expected loss on trade receivables through a provision matrix; a three-stage IFRS 9 general approach for merchant cash advances (Capital) and other loans; low-credit-risk treatment for bank and central-bank cash. Probability-weighted across macro scenarios.
- **Economic view.** Probability of default × loss given default × exposure for the off-balance-sheet merchant potential liability (chargebacks, refunds, undelivered goods when a merchant fails). This is typically an acquirer's largest credit exposure and sits outside IFRS 9 until a loss is probable.
- **Single-name layer.** Large exposures and watchlist names are assessed individually, not just through segment averages, because H1 2026's loss jump came from one counterparty.

The model's job is to move loss recognition from write-off time to the period the risk appears, and to give the credit function one number per merchant, segment and product that ties to the P&L.

## Why this design: what the reference figures point to

The reference acquirer's H1 2026 figures (illustrative, used throughout this prototype) show losses being recognized when written off rather than provisioned ahead, concentrated in one name, with the largest exposures outside the allowance entirely. Each finding maps to a model feature (EUR, H1 2026 unless stated).

| Evidence | Figure | Model feature it calls for |
| --- | --- | --- |
| Bad debts and provisions = write-offs + allowance additions, exactly | 16.1 = 15.4 + 0.7 (H1 2025: 2.6 = 2.0 + 0.7) | Forward-looking allowance that builds before write-off; P&L reconciliation built in |
| Allowance additions as % of write-offs | 4% (H1 2025: 34%) | Coverage ratio and early-warning staging |
| Cause: a single counterparty impairment event plus a legacy merchant-account clean-up | Split not disclosed | Individual assessment of large names; concentration overlay; write-off policy with age limits |
| Trade receivables growth vs revenue growth | +58% vs +17%; days outstanding 23 → 31 | Aging-based provision matrix with roll rates |
| Receivables from merchants and financial institutions | 602.8, no disclosed allowance | Settlement-receivable module |
| Payables to merchants (funds the acquirer can net against) | 8,097 | Collateral and netting in exposure calculation |
| Merchant potential liability | Not on balance sheet; deposits sized on a 180-day look-back | Forward-looking merchant liability module with stress |
| Platforms SMB customers; Capital volume more than doubled in 2025 | 293K (+51%) | IFRS 9 three-stage model for Capital |
| Cash at commercial banks | 3,287 (27% of cash) | Counterparty module with rating-based PD |
| Bank guarantees and letters of credit issued | 116.4 | Off-balance-sheet commitments with conversion factors |
| "Operational losses" in miscellaneous expenses | 36.4 (+41%) | Separate tagging of credit losses booked outside the bad-debt line |

## Architecture

Data flows left to right through one calculation run per reporting date; monitoring results feed back into the parameters.

&#91;embedded content: Engine architecture · 6 data sources, 7 calculation steps, 4 outputs\]

## Exposure classes and methods

Seven exposure classes, each with the method that fits its accounting treatment and its data. The engine runs all seven on the same reporting date and scenario set.

| # | Exposure class | Accounting basis | ECL method | Horizon | Key inputs |
| --- | --- | --- | --- | --- | --- |
| 1 | Merchant potential liability (chargebacks, refunds, undelivered goods if a merchant fails) | Off balance sheet; IAS 37 provision only when a loss is probable. Economic EL always | PD × LGD × net exposure at default, scenario-weighted | Exposure window: max(fulfilment horizon, dispute window) | Daily volume, fulfilment days, chargeback and refund rates, payment-method mix, deposits, guarantees, payables available for netting |
| 2 | Capital (merchant cash advances and loans) | IFRS 9 general approach, amortized cost | Three stages: 12-month ECL (stage 1), lifetime (stages 2 and 3) | Expected repayment life from repayment pace | Advance amount, fee, holdback %, daily sales split, repayment pace, platform partner |
| 3 | Trade and other receivables (invoiced fees) | IFRS 9 simplified approach | Provision matrix: aging bucket × segment loss rate + forward-looking adjustment; individual assessment above a threshold | Lifetime | Invoice aging, segment, roll rates, write-off history |
| 4 | Receivables from merchants and financial institutions (settlement receivables, negative merchant balances) | IFRS 9; mostly short-dated | Merchant side: rides on the merchant PD from class 1. Financial institution side: rating-based PD | Days to settlement; negative balances: lifetime | Balance, days outstanding, counterparty type and rating |
| 5 | Issuing and Accounts (negative card balances, overdrafts) | IFRS 9 general approach | Product-level PD/LGD; staging on days in arrears | Lifetime for drawn negative balances | Negative balance amount and age, program, platform partner |
| 6 | Cash at commercial banks, schemes and settlement partners | IFRS 9, low-credit-risk exemption for investment grade | Rating-based PD × LGD (senior unsecured), 12-month | 12 months | Balances by bank, external rating, central bank vs commercial |
| 7 | Off-balance commitments: guarantees and letters of credit issued, undrawn Capital offers | IFRS 9 for loan commitments and financial guarantees | Credit conversion factor × PD × LGD | Contract term | Notional, beneficiary, CCF |

Write-off policy applies across classes: a balance is written off when there is no reasonable expectation of recovery, with hard age limits (for example 365 days past due, or merchant account closed with no recovery path). This closes the gap that let legacy, unclosed merchant accounts build up.

## Methodology

Expected credit loss is the scenario-weighted, discounted sum of marginal default probability × loss given default × exposure at default over the exposure's life.

```latex
ECL = \sum_{s \in S} w_s \sum_{t=1}^{T} \left( S^{s}_{t-1} \cdot h^{s}_{t} \right) \cdot LGD^{s}_{t} \cdot EAD_{t} \cdot (1+r)^{-t}
```

Here w is the scenario weight, S the survival probability to the start of period t, h the conditional default probability in period t (so S × h is the marginal PD), and r the effective interest rate (zero for non-interest exposures, where discounting is immaterial at these horizons).

**1. Segmentation.** Product × commercial pillar (Digital, Unified Commerce, Platforms) × region × merchant category risk tier × size tier. Large exposures (top 50 names by net exposure, or any name above a set threshold) and watchlist names are always assessed individually.

**2. Probability of default (point in time).**

- *Enterprise merchants:* internal rating on a 1–10 scale combining a financial scorecard (public financials, external ratings, equity and CDS signals where listed) with payments behaviour. Each grade maps to a PD band and an S&P-equivalent.
- *SMB and platform merchants:* behavioural model on payments data, logistic regression or gradient boosting with monotonic constraints so it stays explainable. Features: volume trend (30 vs 90 days), chargeback, refund and fraud ratios, negative-balance days, settlement-acceleration requests, time on platform, merchant category, platform partner, Capital repayment pace.
- *Financial institutions:* external rating to PD via published default studies.
- *Term structure:* survival curves per grade; lifetime PD built from 12-month PD and grade migration matrices.
- *Forward-looking:* a satellite model links PD to macro drivers, then scenarios shift it:

```latex
\text{logit}\left(PD^{s}_{g,t}\right) = \text{logit}\left(PD^{TTC}_{g}\right) + \beta_{g}^{\top} \left( X^{s}_{t} - \bar{X} \right)
```

X holds GDP growth, unemployment, consumer spending, corporate insolvency rates by country, and sector indices (airlines, travel, retail).

**3. Exposure at default.** Capital: outstanding balance plus expected further draws, net of expected repayments to default. Merchant liability: see the next section. Commitments: notional × credit conversion factor.

**4. Loss given default.** Unsecured merchant claim after netting: 85–95% before recovery data exists. Capital: workout-based, with recoveries from continued sales holdback and collections. Banks: senior unsecured LGD by seniority. Use downturn LGD in adverse scenarios.

**5. Staging (Capital, Issuing, other loans).**

| Stage | Trigger | ECL horizon |
| --- | --- | --- |
| 1 | Performing, no significant increase in credit risk | 12 months |
| 2 | Repayment pace below 50% of expected for 30 days; no repayment for 30 days; sales down 40% vs prior 90 days; PD doubled since origination and above an absolute floor; watchlist | Lifetime |
| 3 | No repayment for 90 days; merchant offboarded, insolvent or in fraud investigation | Lifetime, credit-impaired; interest on net carrying amount |

Cash advances have no fixed schedule, so days past due is replaced by a repayment-pace deficit: actual holdback collected vs the pace implied by the merchant's sales at origination.

**6. Scenarios.** Four scenarios, weights set quarterly by the credit committee: base 50%, upside 15%, downside 30%, severe 5%. Each holds a 3-year macro path per region and sector shocks (for example an airline and travel shock in the severe case).

**7. Overlays.** Post-model adjustments for risks the model cannot see yet: concentration in top names, new products without loss history (agentic commerce, stablecoin settlement), fast-growing merchants on prepaid subscriptions. Each overlay is logged with owner, rationale, amount, expiry and approval, and is reported separately.

## Merchant potential liability module

This module sizes what the acquirer loses if a merchant fails while shoppers can still claim money back. It is the largest and most forward-looking piece, and it replaces a 180-day historical look-back with exposure at the moment of default.

**Gross exposure at default** has three parts, each computed per payment method because dispute windows differ:

```latex
GEAD = \underbrace{\sum_{m} V^{daily}_{m} \cdot D^{fulfil} \cdot \phi^{dflt}_{fulfil}}_{\text{undelivered goods}} + \underbrace{\sum_{m} V^{window}_{m} \cdot cb_{m} \cdot \lambda_{cb}}_{\text{chargebacks}} + \underbrace{\sum_{m} V^{window}_{m} \cdot rf_{m} \cdot \lambda_{rf}}_{\text{refunds}}
```

- V-daily is average daily volume on reversible methods; D-fulfil is fulfilment days (zero for in-store, months for airlines and events).
- V-window is volume inside each method's dispute window: cards \~120–540 days by reason code, SEPA Direct Debit 8 weeks (13 months unauthorized), ACH 2 banking days (60 days unauthorized consumer), push payments \~0.
- cb and rf are normal chargeback and refund rates. Lambda is the uplift at default: when a merchant fails, shoppers who did not get their goods dispute almost everything, so default-time claim rates are calibrated from past failures (start with 3–5× normal for retail, near 100% of undelivered value for travel).
- Phi-dflt captures behaviour before default: volume often spikes (prepaid sales, discounting) before a failure, so exposure is measured on a stressed volume path, not today's.

**Net exposure** after the cushions the acquirer controls:

```latex
NEAD = \max\left(0,\; GEAD - \text{payables held} - \text{deposit} - \text{guarantees and letters of credit} - \text{future settlements withheld}\right)
```

**Expected loss:**

```latex
EL_{merchant} = \sum_{s} w_s \cdot PD^{s}_{horizon} \cdot LGD \cdot NEAD^{s}
```

**What the module produces per merchant:**

- Gross and net exposure, with a waterfall from gross to net.
- Expected loss in currency and in basis points of volume. This feeds risk-adjusted pricing: compare expected loss with the merchant's take rate.
- Required deposit to hold net exposure under a set appetite (for example the 99th percentile loss under the severe scenario).
- Limit utilization against single-name and sector limits.
- Early-warning flags: volume spike, fulfilment horizon lengthening, chargeback ratio trending up, negative-balance days, external news or rating actions.

**Accounting link.** The economic expected loss is not booked. A provision under IAS 37 is booked only when a merchant default makes an outflow probable. The engine shows both, so finance sees the accounting charge and risk sees the economic exposure.

## Outputs, reporting and P&L reconciliation

Every run produces an allowance that ties to the P&L through one identity, the same one that explains the reference H1 2026 figures:

```latex
\text{P\&L credit-loss charge} = \text{write-offs} + \text{closing allowance} - \text{opening allowance} - \text{recoveries}
```

**Allowance movement table** (the IFRS 7 roll-forward), per exposure class and stage: opening allowance; new originations; derecognitions and repayments; transfers between stages 1, 2 and 3; remeasurement from PD, LGD or exposure changes; model and scenario changes; overlays; write-offs; recoveries; FX; closing allowance.

**Standard outputs:**

| Output | Audience | Frequency |
| --- | --- | --- |
| Allowance and P&L charge by class, stage, segment, region | Finance, auditors | Monthly; quarterly close |
| Coverage ratios (allowance / exposure) and allowance build vs write-offs | Credit committee | Monthly |
| Stage migration matrix and stage 2 / stage 3 share | Credit committee | Monthly |
| Expected loss in basis points of volume, by pillar and merchant category | Commercial, pricing | Monthly |
| Top 50 single-name exposures: gross, net, PD, EL, limit use | Credit committee, CRO | Weekly |
| Merchant liability deposit adequacy (required vs held) | Credit operations | Daily |
| Stress results by scenario and sector shock | ALCO, board risk committee | Quarterly |
| Backtest: predicted vs realized losses | Model validation | Quarterly |
| Overlay register | Credit committee, audit | Quarterly |

**Key metrics to show on the home screen:** total allowance; P&L charge for the period; credit loss in basis points of volume; allowance-to-write-off coverage; stage 2 share of Capital; share of net merchant exposure in the top 50 names; deposit shortfall.

## US GAAP basis (CECL, ASC 326)

Every run also values the book under US GAAP. Under ASC 326, the current expected credit loss (CECL) model, the allowance is lifetime expected loss for every asset from the day it is recognised, with no stages. Both bases use the same data snapshot, parameter set, PDs, LGDs, exposures and macro scenarios, so the difference between them comes only from the accounting rules. Results go to their own table (`run_results_us_gaap`), and the IFRS 9 results are unchanged.

**Reasonable and supportable forecast, then reversion.** For any period that starts within the forecast period F, the scenario PD (with the macro shift) is used. After F, the annual PD reverts straight-line over R days to the long-run PD (without the macro shift), which stands in for historical loss information:

```latex
w(e) = \begin{cases} 1 & e < F \\ \max\left(0,\ 1 - \frac{e - F}{R}\right) & e \ge F \end{cases} \qquad PD^{annual}_{s,t} = w(e_t)\, PD_s + \left(1 - w(e_t)\right) PD^{long\text{-}run}
```

Here e_t is the number of days elapsed at the start of period t. The period hazard follows from PD-annual as under IFRS 9. Probability-weighted scenarios are kept: ASC 326 allows them but doesn't require them, and keeping them isolates the accounting difference.

| # | Exposure class | IFRS 9 (today) | US GAAP (CECL) |
| --- | --- | --- | --- |
| 1 | Merchant potential liability | IAS 37 provision when an outflow is probable (insolvent or under fraud investigation), scenario-weighted best estimate | ASC 450 accrual only when a loss is probable, meaning likely to occur (insolvent). With no best estimate within the range, the low end is accrued (the lowest scenario). Economic expected loss is unchanged. |
| 2 | Capital | 12 months in stage 1, lifetime in stages 2 and 3 | Lifetime for every advance, with reversion after the forecast period; credit-impaired advances as in stage 3 |
| 3 | Trade receivables | Simplified approach: lifetime provision matrix | Same: an aging matrix meets ASC 326 |
| 4 | Receivables from merchants and financial institutions | Lifetime to settlement; merchant side lifetime | Same |
| 5 | Issuing negative balances | Staged on days in arrears | Lifetime for every balance; impaired as in stage 3 |
| 6 | Cash at central and commercial banks | Low-credit-risk exemption, 12-month PD | No exemption. Central banks carry a zero-loss expectation; commercial-bank cash is valued over its contractual life (parameter `us_gaap.cash_contractual_life_days`). |
| 7 | Undrawn Capital offers | Conversion factor × 12-month PD × LGD | No allowance: offers the acquirer can withdraw unconditionally are out of scope for off-balance-sheet credit losses |

**Decisions this basis rests on** (parameters in `us_gaap`, to be confirmed by accounting policy):

- Merchant cash advances are treated as financial assets at amortized cost in scope of ASC 326. If they're instead accounted for as purchases of future receivables, the classification and the allowance need revisiting.
- Undrawn Capital offers are unconditionally cancellable (`unconditionally_cancellable_commitments`).
- The forecast period is 365 days, matching the four quarters averaged by the macro satellite model, and reversion is straight-line over 180 days.
- Overlays apply to both bases unchanged. The US GAAP counterpart is a qualitative adjustment.

**Reconciliation.** The P&L identity holds under both bases, with the same write-offs and recoveries. The US GAAP charge is write-offs + closing − opening US GAAP allowance − recoveries, which needs the opening run's US GAAP results. Under CECL, the allowance on a new advance builds at origination, so the charge front-loads relative to IFRS 9 stage 1.

**Screen:** "IFRS 9 vs US GAAP" compares the allowance by class under both bases, the difference and its driver, the P&L charge under each, and the IAS 37 provision against the ASC 450 accrual.

## Validation, monitoring and governance

The model is only usable at a supervised bank if it can be validated, explained and overridden under control. Build these in from day one, not after.

| Area | What the app must do | Threshold or standard |
| --- | --- | --- |
| Discrimination | Gini / AUC per PD model and segment | Alert if Gini drops more than 10 points from development |
| Calibration | Predicted vs observed default rate per grade; binomial and Jeffreys tests | Flag grades failing at 95% confidence |
| Stability | Population stability index on score and key features | PSI above 0.10 watch, above 0.25 redevelop |
| Loss backtest | Expected vs realized loss by class and half-year | Explain variances above 20% |
| Sensitivity | ECL change for +/- 10% PD, LGD, scenario weights | Shown on every run |
| Overrides | Rating overrides and overlays logged with reason and approver | Override rate reported; overlays expire unless renewed |
| Lineage and audit | Every run stores inputs, parameters, model versions and outputs; immutable audit log | Reproducible run from its ID |
| Data quality | Completeness, freshness and range checks before a run | Run blocked on critical failures |

**Governance and standards to reference:** IFRS 9 (impairment) and IFRS 7 (disclosure); IAS 37 for merchant liability provisions; EBA guidelines on loan origination and monitoring and on credit risk management practices for ECL; ECB and DNB expectations on IFRS 9 overlays; model risk management in line with SR 11-7 practice. Three lines: credit risk owns the model; independent validation reviews it; internal audit tests the controls. Parameters and overlays are approved by the credit committee, and the allowance by finance at close.

## Web application design

A Python calculation engine behind an API, a React front end, and a relational store. Python keeps the modelling in mature libraries; the engine stays independent of the web layer so it can be tested and validated on its own.

**Stack**

| Layer | Choice | Why |
| --- | --- | --- |
| Engine | Python 3.12, pandas or polars, numpy, scikit-learn, statsmodels | Standard credit-modelling toolkit; vectorized for portfolio runs |
| API | FastAPI with Pydantic schemas | Typed contracts, auto docs, async run jobs |
| Store | PostgreSQL (DuckDB acceptable for a local prototype) | Run history, audit log, relational joins |
| Jobs | Background task queue (RQ or Celery with Redis) | Portfolio runs and stress tests take minutes |
| Front end | React + TypeScript + Vite, Tailwind, ECharts or Recharts, TanStack Table | Dense tables and drill-downs |
| Tests | pytest (engine), Playwright (UI) | Golden-number tests for every formula |
| Packaging | Docker Compose | One command to run locally |

**Core data model**

| Table | Grain | Key fields |
| --- | --- | --- |
| merchants | Merchant | id, name, pillar, region, merchant category, size tier, platform partner, onboarding date, internal rating, watchlist flag |
| merchant\_daily | Merchant × day × payment method | volume, transactions, chargebacks, refunds, fraud, fulfilment days, settlement amount |
| coverage | Merchant | payables held, deposit, guarantees, letters of credit, settlement delay days |
| capital\_advances | Advance | merchant, amount, fee, holdback %, origination date, expected pace, status, stage |
| capital\_repayments | Advance × day | amount collected, sales on the day |
| receivables | Invoice or balance | counterparty, type (trade / settlement / negative balance), amount, due date, aging bucket |
| fi\_counterparties | Bank or partner | name, rating, balance, type (central bank, commercial bank, scheme, BNPL) |
| commitments | Guarantee or undrawn offer | notional, beneficiary, CCF, expiry |
| macro\_scenarios | Scenario × region × quarter | GDP, unemployment, consumer spending, insolvency rate, sector indices, weight |
| model\_parameters | Version | PD grade table, satellite betas, LGDs, uplift factors, staging thresholds |
| overlays | Overlay | class, segment, amount, rationale, owner, approver, expiry |
| runs and results | Run × exposure × scenario | PD, LGD, EAD, stage, ECL; run metadata and status |
| audit\_log | Event | user, action, before, after, timestamp |

**Engine modules**

1. ingest and validate: schema and data-quality checks
2. segment: assign segment and individual-assessment flag
3. pd: scorecard and behavioural models, grade mapping, term structure, macro satellite
4. ead: per-class exposure, including the merchant liability waterfall
5. lgd: by class, base and downturn
6. staging: triggers and stage assignment for Capital and Issuing
7. ecl: the core sum across scenarios and periods
8. overlays: apply approved post-model adjustments
9. movement: allowance roll-forward and P&L reconciliation
10. stress: scenario and sector shocks, single-name failure
11. backtest and monitoring: Gini, calibration, PSI, expected vs realized

**API (main endpoints)**

- POST /runs (reporting date, scenario set, parameter version) and GET /runs/{id}
- GET /portfolio/summary, /portfolio/ecl?class=&stage=&segment=
- GET /merchants/{id} (exposure waterfall, PD history, early-warning flags)
- GET /capital/staging, /capital/migration
- GET /receivables/matrix
- GET, PUT /scenarios; GET, POST /overlays (with approval)
- POST /stress (custom shock) and GET /stress/{id}
- GET /reports/movement, /reports/backtest

**Screens**

1. **Overview:** home-screen metrics, ECL by class, trend vs write-offs.
2. **Merchant liability:** top-50 table, sector heat map, deposit shortfall list; merchant drill-down with gross-to-net waterfall.
3. **Capital book:** stage split, migration matrix, vintage loss curves, repayment-pace distribution.
4. **Receivables:** provision matrix by aging and segment; individually assessed names.
5. **Counterparties:** bank and partner exposures by rating; concentration.
6. **Scenarios:** edit macro paths and weights; see ECL impact before saving.
7. **Overlays:** register with approval workflow and expiry.
8. **Stress lab:** "fail merchant X", "airline sector down 30%", correlated downturn; loss vs capital.
9. **Reconciliation:** allowance movement table and P&L charge identity.
10. **Model monitoring:** discrimination, calibration, stability, backtest.

## Build plan for Claude Code

Build engine-first on synthetic data calibrated to the reference acquirer's H1 2026 figures, prove every formula with golden-number tests, then add the screens. Nine phases; each ends with something you can run and check.

| Phase | Deliverable | Acceptance criteria |
| --- | --- | --- |
| 0. Setup | Repo, CLAUDE.md, Docker Compose (API, Postgres, Redis, web), CI running tests | `docker compose up` serves an empty API and web shell |
| 1. Data | Schema migrations; synthetic portfolio generator with a fixed seed | Generated totals match the calibration targets below within 1% |
| 2. Core engine | ECL sum, receivables provision matrix, bank counterparty module | Golden tests: hand-calculated examples reproduce to the cent |
| 3. Capital | PD, LGD, repayment-pace staging, 12-month vs lifetime ECL | Stage triggers fire on test cases; ECL rises at stage transfer |
| 4. Merchant liability | Gross-to-net exposure waterfall per payment method; deposit adequacy | An airline with 90 fulfilment days shows far higher net exposure than an in-store retailer of equal volume |
| 5. Scenarios and overlays | Macro satellite model, four scenarios, overlay register with approvals | Moving weight to the severe scenario raises ECL; overlays are logged and expire |
| 6. Reconciliation | Allowance movement table; P&L identity | Charge = write-offs + closing − opening allowance − recoveries, to zero difference |
| 7. Front end | The ten screens with drill-downs | A user can go from total ECL to one merchant's waterfall in three clicks |
| 8. Stress and monitoring | Stress lab, backtest, Gini, PSI, calibration tests | Replaying H1 2026 (one large counterparty failure) shows the charge the model would have provisioned earlier |
| 9. Hardening | Roles (analyst, approver, viewer), audit log, Excel and PDF export | Every run reproducible from its ID |

**Calibration targets for the synthetic data (EUR, H1 2026, illustrative reference acquirer)**

| Item | Target |
| --- | --- |
| Processed volume | 803.8bn: Digital 427.9, Unified Commerce 240.9, Platforms 135.0; in-store 22% |
| Net revenue by region | EMEA 55%, North America 27%, Asia-Pacific 11%, Latin America 7% |
| Trade and other receivables | 245.6m |
| Receivables from merchants and financial institutions | 602.8m |
| Payables to merchants and financial institutions | 8,097m |
| Cash at central banks / commercial banks | 9,106m / 3,287m |
| Guarantees and letters of credit issued | 116.4m |
| Baseline credit loss | about 2.6m per half (H1 2025) |
| Stress replay | one counterparty event plus clean-up adding about 13.4m (H1 2026) |
| Capital book | **Not disclosed: placeholder** 500m outstanding across 20,000 advances, max 100k each |

**Starter CLAUDE.md** (put this at the repo root before the first prompt):

```markdown
# Hybrid ECL engine

## Purpose
Calculate expected credit loss for a payments acquirer with a banking licence:
IFRS 9 allowance (accounting view) and expected loss on merchant potential
liability (economic view). Spec: docs/ecl-concept.md (this document).

## Rules
- Engine (engine/) is pure Python, no web imports. API (api/) calls the engine.
- Every formula has a golden-number test in tests/golden/ before it is used.
- All money in minor units (integer cents) in storage; Decimal in reports.
- Every run stores inputs, parameter version and outputs; runs are immutable.
- Parameters live in model_parameters, never hard-coded.
- Synthetic data only; fixed seed; calibration targets in docs/calibration.md.
- Plain-English labels in the UI; no unexplained acronyms.

## Commands
- make test, make run, make seed, make lint
```

**First prompt for Claude Code:**

```markdown
Read CLAUDE.md and docs/ecl-concept.md. Do phases 0 and 1 only:
set up the repo structure, Docker Compose, the database schema for the
tables in the spec, and a seeded synthetic data generator that hits the
calibration targets. Add a test that checks the generated totals against
the targets within 1%. Stop and show me the totals table before phase 2.
```

## Assumptions, open questions and sources

**Assumptions in this design**

- The acquirer's internal data (merchant-level volume, disputes, deposits, Capital repayments) exists at daily grain; the prototype uses synthetic data shaped like it.
- Merchant potential liability stays off balance sheet under IAS 37 until a loss is probable; the economic expected loss drives reserves, pricing and limits.
- Starting parameters (LGD 85–95% unsecured, default-time chargeback uplift 3–5× for retail, scenario weights 50/15/30/5, staging thresholds) are industry-style placeholders to be calibrated on the institution's own loss history.
- Capital book size is not disclosed; the 500m placeholder only sizes the demo.

**Open questions to answer with real portfolio data**

- What was the single counterparty in H1 2026, and which control would have caught it earlier?
- What is the trade receivable allowance balance and coverage today?
- Where are absorbed chargeback losses from failed merchants booked: bad debts or operational losses?
- How is Capital provisioned, and what are its vintage loss curves?
- How are payment-method dispute windows reflected in the deposit model?

**Sources**

- [IFRS 9 Financial Instruments (IFRS Foundation)](https://www.ifrs.org/issued-standards/list-of-standards/ifrs-9-financial-instruments/)
- [EBA Guidelines on credit institutions' credit risk management practices and accounting for expected credit losses](https://www.eba.europa.eu/regulation-and-policy/accounting-and-auditing/guidelines-on-accounting-for-expected-credit)
