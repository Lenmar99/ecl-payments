"""Append-only, tamper-evident audit log.

The application only ever inserts. Each event stores the previous event's hash and its own
hash over (previous hash, content), so editing or deleting any event is detected by
`verify_chain`. Every governance action records who, what, before and after.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any

from db.store import Connection

GENESIS = "0" * 64


def next_id(con: Connection, table: str, column: str) -> int:
    row = con.execute(f"SELECT coalesce(max({column}), 0) + 1 FROM {table}").fetchone()
    return int(row[0]) if row else 1


def _digest(
    prev: str,
    event_id: int,
    occurred_at: str,
    user: str,
    action: str,
    entity: str,
    entity_id: str | None,
    before: str | None,
    after: str | None,
) -> str:
    payload = json.dumps(
        [prev, event_id, occurred_at, user, action, entity, entity_id, before, after]
    )
    return hashlib.sha256(payload.encode()).hexdigest()


def audit(
    con: Connection,
    user: str,
    action: str,
    entity: str,
    entity_id: str | int | None,
    before: Any = None,
    after: Any = None,
) -> int:
    row = con.execute("SELECT event_hash FROM audit_log ORDER BY event_id DESC LIMIT 1").fetchone()
    prev = row[0] if row and row[0] else GENESIS
    event_id = next_id(con, "audit_log", "event_id")
    occurred = datetime.now(UTC).replace(tzinfo=None)
    eid = None if entity_id is None else str(entity_id)
    b = None if before is None else json.dumps(before, default=str, sort_keys=True)
    a = None if after is None else json.dumps(after, default=str, sort_keys=True)
    h = _digest(prev, event_id, occurred.isoformat(), user, action, entity, eid, b, a)
    con.execute(
        "INSERT INTO audit_log (event_id, occurred_at, user_name, action, entity, entity_id, "
        "before_value, after_value, prev_hash, event_hash) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [event_id, occurred, user, action, entity, eid, b, a, prev, h],
    )
    return event_id


def verify_chain(con: Connection) -> tuple[bool, int | None, int]:
    """(intact, first broken event_id or None, events checked)."""
    rows = con.execute(
        "SELECT event_id, occurred_at, user_name, action, entity, entity_id, "
        "CAST(before_value AS VARCHAR), CAST(after_value AS VARCHAR), prev_hash, event_hash "
        "FROM audit_log ORDER BY event_id"
    ).fetchall()
    prev = GENESIS
    for i, r in enumerate(rows, start=1):
        event_id, occurred, user, action, entity, eid, b, a, ph, eh = r
        if event_id != i or ph != prev:
            return False, int(event_id), len(rows)
        expected = _digest(
            prev, int(event_id), occurred.isoformat(), user, action, entity, eid, b, a
        )
        if eh != expected:
            return False, int(event_id), len(rows)
        prev = eh
    return True, None, len(rows)


def user_role(con: Connection, user: str) -> str | None:
    row = con.execute("SELECT role FROM users WHERE user_name = ? AND active", [user]).fetchone()
    return str(row[0]) if row else None
