"""Period close (`make close`): opening valuation, closing valuation, allowance movement and
the P&L identity. The closing run is blocked if the identity does not hold to the cent."""

from __future__ import annotations

import argparse
from datetime import date

import pandas as pd

from datagen.config import load_config
from db.reconciliation import movement_table, reconciliation_table, stage_movement_table
from db.runner import execute_run
from db.store import DEFAULT_DB, Connection, connect


def close_period(
    con: Connection, opening: date, version: str = "v1", closing_version: str | None = None
) -> tuple[str, str]:
    opening_run = execute_run(con, version, created_by="close", as_of=opening)
    closing_run = execute_run(
        con, closing_version or version, created_by="close", opening_run_id=opening_run
    )
    return opening_run, closing_run


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", default=str(DEFAULT_DB))
    ap.add_argument("--version", default="v1")
    ap.add_argument(
        "--opening",
        default=str(load_config().targets["targets"]["opening_balance_sheet"]["date"]),
    )
    args = ap.parse_args(argv)
    con = connect(args.db)
    opening_run, closing_run = close_period(con, date.fromisoformat(args.opening), args.version)
    print(f"Opening run {opening_run}\nClosing run {closing_run}\n")
    with pd.option_context(
        "display.float_format", "{:,.3f}".format, "display.width", 200, "display.max_columns", 20
    ):
        print("Allowance movement (EUR m, effect on the allowance)")
        print(movement_table(con, closing_run).to_string(index=False))
        print("\nCapital by stage (EUR m)")
        print(stage_movement_table(con, closing_run, "capital").to_string(index=False))
        print("\nP&L identity: charge = write-offs + closing - opening - recoveries (EUR m)")
        print(reconciliation_table(con, closing_run).to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
