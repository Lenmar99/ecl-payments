"""Parameter versions. A change never edits a version in place: it creates a new,
approved version so every past run stays reproducible from its parameter hash."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from db.audit import audit
from db.store import Connection
from engine.params import ParameterSet


def load(con: Connection, version: str) -> ParameterSet:
    rows = con.execute(
        "SELECT name, value FROM model_parameters WHERE version = ?", [version]
    ).fetchall()
    if not rows:
        raise LookupError(f"no model parameters for version {version}")
    return ParameterSet(version, {name: json.loads(value) for name, value in rows})


def derive_version(
    con: Connection,
    base_version: str,
    new_version: str,
    changes: dict[str, Any],
    user: str,
    approver: str,
) -> ParameterSet:
    if approver == user:
        raise ValueError("parameter changes need an approver other than the requester")
    if con.execute(
        "SELECT 1 FROM model_parameters WHERE version = ? LIMIT 1", [new_version]
    ).fetchone():
        raise ValueError(f"version {new_version} already exists")
    base = load(con, base_version)
    unknown = set(changes) - set(base.values)
    if unknown:
        raise KeyError(f"unknown parameters {sorted(unknown)}")
    new = ParameterSet(new_version, {**base.values, **changes})
    if "scenario_weights" in changes:
        new.scenario_weights()  # validates: non-negative, sums to 1
    now = datetime.now(UTC)
    rows = con.execute(
        "SELECT name, description FROM model_parameters WHERE version = ?", [base_version]
    ).fetchall()
    for name, description in rows:
        con.execute(
            "INSERT INTO model_parameters VALUES (?, ?, ?, ?, ?, ?)",
            [
                new_version,
                name,
                json.dumps(new.values[name], sort_keys=True),
                description,
                approver,
                now,
            ],
        )
    audit(
        con,
        user,
        "parameters.derive",
        "model_parameters",
        new_version,
        {"base_version": base_version, **{k: base.values[k] for k in changes}},
        {"approver": approver, **changes},
    )
    return new


def request_change(
    con: Connection, base_version: str, new_version: str, changes: dict[str, Any], user: str
) -> int:
    """An analyst asks for a new parameter version; nothing changes until it is approved."""
    base = load(con, base_version)
    unknown = set(changes) - set(base.values)
    if unknown:
        raise KeyError(f"unknown parameters {sorted(unknown)}")
    if "scenario_weights" in changes:
        ParameterSet(new_version, {**base.values, **changes}).scenario_weights()
    exists = con.execute(
        "SELECT 1 FROM model_parameters WHERE version = ? UNION ALL SELECT 1 FROM "
        "parameter_requests WHERE new_version = ? AND status = 'pending' LIMIT 1",
        [new_version, new_version],
    ).fetchone()
    if exists:
        raise ValueError(f"version {new_version} already exists or is pending")
    from db.audit import next_id

    rid = next_id(con, "parameter_requests", "request_id")
    con.execute(
        "INSERT INTO parameter_requests VALUES (?, ?, ?, ?, ?, ?, 'pending', NULL, NULL)",
        [
            rid,
            base_version,
            new_version,
            json.dumps(changes, sort_keys=True),
            user,
            datetime.now(UTC),
        ],
    )
    audit(
        con,
        user,
        "parameters.request",
        "parameter_request",
        rid,
        None,
        {"base_version": base_version, "new_version": new_version, **changes},
    )
    return rid


def decide_change(con: Connection, request_id: int, approver: str, approve: bool) -> str:
    row = con.execute(
        "SELECT base_version, new_version, CAST(changes AS VARCHAR), requested_by, status "
        "FROM parameter_requests WHERE request_id = ?",
        [request_id],
    ).fetchone()
    if row is None:
        raise LookupError(f"parameter request {request_id} not found")
    base_version, new_version, changes, requested_by, status = row
    if status != "pending":
        raise ValueError(f"request {request_id} is already {status}")
    if approver == requested_by:
        raise ValueError("the requester cannot approve their own change (four-eyes)")
    if approve:
        derive_version(con, base_version, new_version, json.loads(changes), requested_by, approver)
    new_status = "approved" if approve else "rejected"
    con.execute(
        "UPDATE parameter_requests SET status = ?, decided_by = ?, decided_at = ? "
        "WHERE request_id = ?",
        [new_status, approver, datetime.now(UTC), request_id],
    )
    audit(
        con,
        approver,
        f"parameters.{'approve' if approve else 'reject'}",
        "parameter_request",
        request_id,
        {"status": "pending"},
        {"status": new_status},
    )
    return new_status


def list_requests(con: Connection) -> list[dict[str, Any]]:
    rows = con.execute(
        "SELECT request_id, base_version, new_version, CAST(changes AS VARCHAR), requested_by, "
        "CAST(requested_at AS VARCHAR), status, decided_by FROM parameter_requests "
        "ORDER BY request_id DESC"
    ).fetchall()
    keys = (
        "request_id",
        "base_version",
        "new_version",
        "changes",
        "requested_by",
        "requested_at",
        "status",
        "decided_by",
    )
    return [{**dict(zip(keys, r, strict=True)), "changes": json.loads(r[3])} for r in rows]
