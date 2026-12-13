# ECL Payments

A reference expected credit loss (ECL) model for a payments acquirer with a banking licence.
It reports credit loss two ways from one engine:

- **Accounting view:** the IFRS 9 allowance and P&L charge, reconciled to write-offs.
- **Economic view:** expected loss on the off-balance-sheet merchant potential liability
  (chargebacks, refunds and undelivered goods when a merchant fails). An IAS 37 provision is
  booked only when an outflow is probable.

Every run is also valued under **US GAAP** (CECL, ASC 326, with ASC 450 for merchant liability):
the same inputs, lifetime loss for every asset with no stages, and reversion to long-run default
rates after a one-year forecast. A dedicated screen compares the two bases class by class.

Everything runs on a seeded synthetic portfolio. The calibration figures are illustrative and
describe no real institution.

**Live demo:** [ecl-payments.vercel.app](https://ecl-payments.vercel.app), a read-only snapshot of the latest closing run (see [Static demo](#static-demo)).

## What's in it

| Exposure class | Method |
| --- | --- |
| Merchant potential liability | PD × LGD × net exposure at default, scenario-weighted |
| Capital (merchant cash advances) | IFRS 9 three stages; behavioural PD from repayment pace |
| Trade receivables | Provision matrix with individual assessment of large or weak names |
| Receivables from merchants and financial institutions | Rating-based or merchant PD |
| Issuing negative balances | Grade PD; staging on days in arrears |
| Cash at central and commercial banks | Low-credit-risk exemption; rating PD × senior unsecured LGD |
| Undrawn Capital offers | Credit conversion factor × PD × LGD |

Plus an IFRS 9 vs US GAAP comparison, macro scenarios with probability weights, management overlays with approvals, a stress lab,
period close with a P&L identity check, model monitoring (Gini, PSI, calibration tests), an
append-only hash-chained audit log, and runs that are reproducible from their ID.

- Specification: [docs/ecl-concept.md](docs/ecl-concept.md)
- Model documentation: [docs/model-documentation.md](docs/model-documentation.md)
- Calibration results: [docs/calibration.md](docs/calibration.md)

## Layout

| Folder | Contents |
| --- | --- |
| `engine/` | Pure Python 3.12 calculation engine (no web, database or file access) |
| `datagen/` | Seeded synthetic portfolio generator |
| `db/` | DuckDB store, migrations, period close, replay, demo export |
| `api/` | FastAPI service over the engine and store |
| `web/` | React + TypeScript + Vite front end |
| `seed/` | Model parameters, calibration targets, scenarios, users (YAML) |
| `tests/golden/` | Hand-calculated golden-number tests for every formula |

## Run it locally

Needs Python 3.12 with [uv](https://docs.astral.sh/uv/), and Node.js.

```bash
make install   # Python and web dependencies
make seed      # synthetic data into data/ecl.duckdb, writes docs/calibration.md
make close     # period close: opening and closing runs, allowance movement
make run       # API on :8000, web on http://localhost:5173
```

Other commands: `make test`, `make lint`, `make ecl`, `make replay`, `make reproduce`, `make e2e`.
The app identifies users by the `X-User` header (no login): pick a user and role in the sidebar.

## Static demo

The full app needs the API and a local DuckDB file of about 1 GB, so the hosted version is a
static snapshot instead:

```bash
make demo        # save the API's read-only answers to web/public/demo (latest closing run)
make demo-build  # build the web app with VITE_DEMO=1, which reads those files
```

`vercel.json` builds the demo. In it you browse as a viewer; running, approving, stress tests
and exports need the full app.

## Licence

No licence has been chosen yet.
