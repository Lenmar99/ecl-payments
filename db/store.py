"""Connection, migrations and bulk loading."""

from __future__ import annotations

import json
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"
DEFAULT_DB = Path(__file__).resolve().parent.parent / "data" / "ecl.duckdb"

SPEC_TABLES = (
    "merchants",
    "merchant_daily",
    "coverage",
    "capital_advances",
    "capital_repayments",
    "receivables",
    "fi_counterparties",
    "commitments",
    "macro_scenarios",
    "model_parameters",
    "overlays",
    "runs",
    "run_results",
    "audit_log",
)

Connection = duckdb.DuckDBPyConnection


def connect(path: Path | str = DEFAULT_DB, read_only: bool = False) -> Connection:
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    return duckdb.connect(str(path), read_only=read_only)


_shared: dict[str, Connection] = {}
_shared_lock = threading.Lock()


def shared_cursor(path: Path | str) -> Connection:
    """A cursor on one connection per database file for this process. Use from threads (the
    API's request pool): DuckDB allows one connection per file, with a cursor per thread."""
    key = str(Path(path).resolve())
    with _shared_lock:
        base = _shared.get(key)
        if base is None:
            base = _shared[key] = connect(path)
    return base.cursor()


def migrate(con: Connection) -> list[str]:
    """Apply pending SQL migrations in filename order. Returns the ones applied."""
    con.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations "
        "(version VARCHAR PRIMARY KEY, applied_at TIMESTAMP NOT NULL)"
    )
    done = {r[0] for r in con.execute("SELECT version FROM schema_migrations").fetchall()}
    applied = []
    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        if path.stem in done:
            continue
        con.execute(path.read_text())
        con.execute("INSERT INTO schema_migrations VALUES (?, ?)", [path.stem, datetime.now(UTC)])
        applied.append(path.stem)
    return applied


def table_columns(con: Connection, table: str) -> list[str]:
    rows = con.execute(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_name = ? ORDER BY ordinal_position",
        [table],
    ).fetchall()
    return [r[0] for r in rows]


def insert_df(con: Connection, table: str, df: pd.DataFrame) -> None:
    """Insert a DataFrame, matching columns by name (extra DataFrame columns are an error)."""
    cols = table_columns(con, table)
    missing = set(df.columns) - set(cols)
    if missing:
        raise ValueError(f"{table}: unknown columns {sorted(missing)}")
    con.register("_incoming", df)
    try:
        names = ", ".join(df.columns)
        con.execute(f"INSERT INTO {table} ({names}) SELECT {names} FROM _incoming")
    finally:
        con.unregister("_incoming")


def row_counts(con: Connection) -> dict[str, int]:
    tables = [
        r[0]
        for r in con.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = 'main' ORDER BY table_name"
        ).fetchall()
    ]
    counts: dict[str, int] = {}
    for t in tables:
        row = con.execute(f"SELECT count(*) FROM {t}").fetchone()
        counts[t] = int(row[0]) if row else 0
    return counts


def content_hash(con: Connection, tables: list[str]) -> str:
    """Order-independent fingerprint of table contents."""
    parts: list[Any] = []
    for t in tables:
        row = con.execute(f"SELECT count(*), sum(hash(x)) FROM {t} x").fetchone()
        parts.append([t, *(str(v) for v in (row or ()))])
    import hashlib

    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:16]
