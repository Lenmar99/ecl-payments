---
description: Build the hybrid ECL web app phase by phase, from the concept and build plan in this folder
argument-hint: [phase number(s), e.g. "0-1", "2", "status"]
---

You are building the **Hybrid Expected Credit Loss (ECL) web application** described in the concept and build plan saved in this folder (the project root).

Requested phase(s): **$ARGUMENTS**
- If empty, do phases 0 and 1.
- If "status", don't build anything. Report which phases are done, which acceptance criteria pass or fail, and what comes next.

## Step 1: Locate and load the spec (always do this first)

1. If `docs/ecl-concept.md` exists, it is the spec. Read it in full.
2. If it doesn't exist, search this folder for the concept doc. Look for any `*.md`, `*.docx` or `*.pdf` whose name or content mentions "Expected Credit Loss", "ECL" or "Build Plan".
   - Convert a `.docx` with `pandoc` (or `python-docx` if pandoc is missing).
   - Extract text from a `.pdf` with `pdftotext`.
   - Save the result as `docs/ecl-concept.md` and keep the original where it is.
3. If no spec is found, stop and tell me which files you looked at. Do not invent the spec.
4. The spec is the source of truth for:
   - exposure classes;
   - formulas (PD × LGD × EAD, staging, scenario weighting, overlays, merchant liability GEAD → NEAD → EL);
   - the data model;
   - the screens;
   - the calibration targets;
   - the acceptance criteria of each phase.

   Where these instructions and the spec disagree, follow the spec and tell me about the conflict.

## Step 2: Project memory (first run only)

If `CLAUDE.md` doesn't exist, create it from the spec's "Starter CLAUDE.md" section. It must at least state the following:
- `engine/` is pure Python 3.12, with no web or DB imports. FastAPI lives in `api/`; React + TypeScript + Vite lives in `web/`.
- Money is stored as integer cents (EUR). USD is shown only at the presentation layer, using the FX parameter (default 1.15).
- Every model parameter lives in the `model_parameters` table or seed file. There are no magic numbers in the code.
- Runs are immutable. A rerun creates a new run_id, and every run records its parameter-set hash and data snapshot.
- Synthetic data uses a fixed seed. Calibration targets and results are in `docs/calibration.md`.
- Golden tests live in `tests/golden/`. They must never be edited to make code pass.
- The commands are `make seed`, `make test`, `make run` and `make lint`.

If `CLAUDE.md` already exists, read it and follow it.

## Step 3: Plan, then build only the requested phase(s)

1. Use a task list. Add one item for each deliverable, plus one for each acceptance criterion of the requested phase(s) as written in the spec.
2. Before writing code, give me a plan of no more than 10 lines: the files you'll create, the key design choices, and any assumption the spec leaves open.
3. Build exactly the requested phase(s). Do not start the next phase.
4. Each phase must hold these invariants where they apply:
   - **Phase 0 (setup):**
     - repo skeleton and Docker Compose;
     - Makefile;
     - lint and type checks (ruff, mypy, eslint);
     - CI-ready pytest;
     - DuckDB for the prototype.
   - **Phase 1 (synthetic data):** the generator hits every calibration target in the spec within 1%. Print a targets-vs-actual table and save it to `docs/calibration.md`.
   - **Phase 2 (core engine):** hand-calculated golden tests for PD, LGD, EAD and ECL for each exposure class.
   - **Phase 3 (Capital staging):** stage 1, 2 and 3 triggers as in the spec, with lifetime vs 12-month ECL, and tests for each trigger.
   - **Phase 4 (merchant liability):** the waterfall GEAD → collateral, reserves and offsets → NEAD → EL, under IAS 37 (kept separate from IFRS 9).
   - **Phase 5 (scenarios and overlays):** probability-weighted scenarios, and overlays with an owner, a rationale and an expiry date.
   - **Phase 6 (reconciliation):** this identity is enforced as a test: P&L charge = write-offs + closing allowance − opening allowance − recoveries. A failure blocks the run.
   - **Phase 7 (front end):** the screens listed in the spec. Every number links back to its run_id.
   - **Phase 8 (stress and monitoring):** includes the H1 2026 replay. The baseline is about €2.6M per half. The stress is about +€13.4M from a single-counterparty impairment and a legacy clean-up, matching the reported €16.064M (€15.385M write-offs + €0.679M allowance).
   - **Phase 9 (hardening):**
     - roles;
     - an append-only audit log;
     - CSV/XLSX export;
     - a model documentation page.
5. Run `make lint` and `make test` after building. Fix any failures. Do not weaken tests or targets to get a pass.

## Step 4: Stop and report

End each run with:
- a table of each acceptance criterion and its result (✅ or ❌) with evidence: the test name, or the actual value vs the target;
- the key output table (for Phase 1, calibration targets vs actuals);
- assumptions made and deviations from the spec;
- the exact command for the next phase, e.g. `/build-ecl 2`.

Then stop and wait for me.
