"""Build the DuckDB database from the synthetic generator (`make seed`)."""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from datagen.config import SEED_DIR, load_config
from datagen.generate import generate
from db.calibration import calibration_report, render_markdown
from db.store import DEFAULT_DB, Connection, connect, content_hash, insert_df, migrate, row_counts

# Tables whose content defines the data snapshot. Model parameters are versioned and pinned by
# each run's parameter hash instead, so a new approved version does not change the snapshot.
DATA_TABLES = [
    "merchants",
    "merchant_daily",
    "coverage",
    "capital_advances",
    "capital_repayments",
    "receivables",
    "fi_counterparties",
    "commitments",
    "macro_scenarios",
    "write_offs",
    "fi_balances",
]
CALIBRATION_MD = Path(__file__).resolve().parent.parent / "docs" / "calibration.md"


def build(path: Path | str) -> tuple[Connection, str]:
    """Create a fresh database at `path`, load the synthetic portfolio, record a snapshot."""
    if str(path) != ":memory:":
        Path(path).unlink(missing_ok=True)
    cfg = load_config()
    con = connect(path)
    migrate(con)
    portfolio = generate(cfg)
    for name, df in portfolio.tables.items():
        insert_df(con, name, df)
    for chunk in portfolio.merchant_daily_chunks():
        insert_df(con, "merchant_daily", chunk)
    snapshot_id = content_hash(con, DATA_TABLES)
    # users and roles, then governance inputs (not part of the data snapshot): example
    # overlays, with audit trail
    import yaml

    with (SEED_DIR / "users.yaml").open() as f:
        for u in yaml.safe_load(f)["users"]:
            con.execute("INSERT INTO users VALUES (?, ?, TRUE)", [u["user_name"], u["role"]])
    from db.overlays import load_seed
    from db.runner import RUN_CLASSES

    load_seed(con, SEED_DIR / "overlays.yaml", RUN_CLASSES)
    # housekeeping at the reporting date: overlays past expiry are marked expired (audited)
    from db.overlays import expire

    expire(con, cfg.targets["reporting_date"])
    con.execute(
        "INSERT INTO data_snapshots VALUES (?, ?, ?, ?, ?, ?, ?)",
        [
            snapshot_id,
            datetime.now(UTC),
            cfg.seed,
            str(cfg.generator["generator_version"]),
            cfg.hash(),
            cfg.targets["reporting_date"],
            json.dumps({t: c for t, c in row_counts(con).items() if t in DATA_TABLES}),
        ],
    )
    return con, snapshot_id


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", default=str(DEFAULT_DB))
    ap.add_argument("--report", default=str(CALIBRATION_MD))
    args = ap.parse_args(argv)

    t0 = time.perf_counter()
    con, snapshot_id = build(args.db)
    report = calibration_report(con)
    md = render_markdown(report, snapshot_id, load_config())
    Path(args.report).write_text(md)
    elapsed = time.perf_counter() - t0
    print(md)
    print(f"Seeded {args.db} (snapshot {snapshot_id}) in {elapsed:.1f}s")
    failed = [r for r in report if not r.passed]
    if failed:
        print(f"{len(failed)} calibration target(s) outside tolerance", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
