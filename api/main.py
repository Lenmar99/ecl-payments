"""HTTP API. Calls the engine and the store; contains no model logic.

Identification: every request except /health names its user in the `X-User` header. The
user's role (users table) decides what it may do: viewers read, analysts run and propose,
approvers approve (never their own proposal). Prototype only: production sits behind SSO.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd
from fastapi import Depends, FastAPI, Header, HTTPException, Response
from pydantic import BaseModel

import engine
from db import overlays as overlay_register
from db import views
from db.audit import audit, user_role, verify_chain
from db.export import CSV_TABLES, to_csv, to_pdf, to_xlsx
from db.parameters import decide_change, list_requests, request_change
from db.parameters import load as load_parameters
from db.replay import replay_summary
from db.reproduce import reproduce_run
from db.runner import RUN_CLASSES, execute_run, reweighted_summary, run_summary
from db.store import DEFAULT_DB, Connection, row_counts, shared_cursor
from db.stress import run_stress, stress_result
from engine.overlays import OverlayError
from engine.roles import PermissionDenied, require

# DuckDB allows one writer process; connections in this process share one instance.
DB_PATH = Path(os.environ.get("ECL_DB_PATH", str(DEFAULT_DB)))
DOCS = Path(__file__).resolve().parent.parent / "docs" / "model-documentation.md"

app = FastAPI(title="Hybrid ECL", version=engine.__version__)


@contextmanager
def db() -> Iterator[Connection]:
    con = shared_cursor(DB_PATH)
    try:
        yield con
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (OverlayError, ValueError, KeyError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    finally:
        con.close()


# ---------------------------------------------------------------- identity and roles


@dataclass(frozen=True)
class Actor:
    user: str
    role: str


def actor(x_user: str | None = Header(default=None)) -> Actor:
    if not x_user:
        raise HTTPException(status_code=401, detail="name your user in the X-User header")
    with db() as con:
        role = user_role(con, x_user)
    if role is None:
        raise HTTPException(status_code=401, detail=f"unknown or inactive user '{x_user}'")
    return Actor(x_user, role)


def need(action: str) -> Callable[[Actor], Actor]:
    def check(a: Actor = Depends(actor)) -> Actor:  # noqa: B008 (FastAPI dependency)
        try:
            require(a.user, a.role, action)
        except PermissionDenied as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        return a

    return check


Reader = Depends(need("read"))


# ---------------------------------------------------------------- health and inventory


class Health(BaseModel):
    status: str
    engine_version: str
    database: str
    seeded: bool


class Snapshot(BaseModel):
    snapshot_id: str
    seed: int
    config_hash: str
    reporting_date: str


class Inventory(BaseModel):
    snapshot: Snapshot | None
    row_counts: dict[str, int]


@app.get("/health")
def health() -> Health:
    return Health(
        status="ok",
        engine_version=engine.__version__,
        database=str(DB_PATH),
        seeded=DB_PATH.exists(),
    )


@app.get("/api/inventory")
def inventory(_: Actor = Reader) -> Inventory:
    with db() as con:
        row = con.execute(
            "SELECT snapshot_id, seed, config_hash, CAST(reporting_date AS VARCHAR) "
            "FROM data_snapshots ORDER BY created_at DESC LIMIT 1"
        ).fetchone()
        snap = (
            Snapshot(snapshot_id=row[0], seed=row[1], config_hash=row[2], reporting_date=row[3])
            if row
            else None
        )
        return Inventory(snapshot=snap, row_counts=row_counts(con))


@app.get("/me")
def me(a: Actor = Depends(actor)) -> dict[str, str]:  # noqa: B008
    return {"user": a.user, "role": a.role}


@app.get("/users")
def users(_: Actor = Reader) -> list[dict[str, Any]]:
    with db() as con:
        rows = con.execute("SELECT user_name, role FROM users WHERE active ORDER BY role, 1")
        return [{"user": u, "role": r} for u, r in rows.fetchall()]


# ---------------------------------------------------------------- runs


class RunRequest(BaseModel):
    parameter_version: str = "v1"


class ClassSummary(BaseModel):
    basis: str  # "IFRS 9" (allowance) or "economic" (merchant liability, not booked)
    exposure_class: str
    exposures: int
    ead_eur: float
    ecl_eur: float  # model ECL
    overlay_eur: float  # approved post-model adjustments, reported separately
    total_eur: float
    coverage: float | None


class Run(BaseModel):
    run_id: str
    reporting_date: str
    parameter_version: str
    parameter_hash: str
    snapshot_id: str
    status: str
    created_at: str
    by_class: list[ClassSummary]


def _get_run(con: Connection, run_id: str) -> Run:
    row = con.execute(
        "SELECT run_id, CAST(reporting_date AS VARCHAR), parameter_version, parameter_hash, "
        "snapshot_id, status, CAST(created_at AS VARCHAR) FROM runs WHERE run_id = ?",
        [run_id],
    ).fetchone()
    if row is None:
        raise LookupError(f"run {run_id} not found")
    records: list[dict[Any, Any]] = run_summary(con, run_id).to_dict("records")
    return Run(
        run_id=row[0],
        reporting_date=row[1],
        parameter_version=row[2],
        parameter_hash=row[3],
        snapshot_id=row[4],
        status=row[5],
        created_at=row[6],
        by_class=[
            ClassSummary(
                basis=str(r["basis"]),
                exposure_class=str(r["exposure_class"]),
                exposures=int(r["exposures"]),
                ead_eur=float(r["ead_eur"]),
                ecl_eur=float(r["ecl_eur"]),
                overlay_eur=float(r["overlay_eur"]),
                total_eur=float(r["total_eur"]),
                coverage=None if pd.isna(r["coverage"]) else float(r["coverage"]),
            )
            for r in records
        ],
    )


@app.post("/runs", status_code=201)
def create_run(req: RunRequest, a: Actor = Depends(need("run"))) -> Run:  # noqa: B008
    with db() as con:
        return _get_run(con, execute_run(con, req.parameter_version, a.user))


@app.get("/runs/{run_id}")
def get_run(run_id: str, _: Actor = Reader) -> Run:
    with db() as con:
        return _get_run(con, run_id)


@app.post("/runs/{run_id}/reproduce")
def reproduce(run_id: str, a: Actor = Depends(need("run"))) -> dict[str, Any]:  # noqa: B008
    with db() as con:
        r = reproduce_run(con, run_id, a.user)
        return {
            "run_id": r.run_id,
            "reproducible": r.reproducible,
            "identical": r.identical,
            "checks": r.checks,
            "rows_compared": r.rows_compared,
            "differences": [{**d, "key": list(d["key"])} for d in r.differences],
        }


EXPORT_TYPES = {
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pdf": "application/pdf",
    "csv": "text/csv",
}


@app.get("/runs/{run_id}/export")
def export(
    run_id: str,
    format: str = "xlsx",
    table: str = "summary",
    a: Actor = Depends(need("export")),  # noqa: B008
) -> Response:
    if format not in EXPORT_TYPES:
        raise HTTPException(status_code=422, detail=f"format must be one of {list(EXPORT_TYPES)}")
    if format == "csv" and table not in CSV_TABLES:
        raise HTTPException(status_code=422, detail=f"table must be one of {list(CSV_TABLES)}")
    with db() as con:
        views.resolve_run(con, run_id)  # 404 for an unknown run
        if format == "xlsx":
            body = to_xlsx(con, run_id)
        elif format == "pdf":
            body = to_pdf(con, run_id)
        else:
            body = to_csv(con, run_id, table)
        audit(
            con,
            a.user,
            "export",
            "run",
            run_id,
            None,
            {"format": format, "table": table if format == "csv" else None, "bytes": len(body)},
        )
    name = f"{run_id}-{table}.csv" if format == "csv" else f"{run_id}.{format}"
    return Response(
        content=body,
        media_type=EXPORT_TYPES[format],
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


# ---------------------------------------------------------------- scenarios and parameters


class ScenarioWeights(BaseModel):
    base: float
    upside: float
    downside: float
    severe: float


class ScenarioView(BaseModel):
    parameter_version: str
    weights: ScenarioWeights
    paths: list[dict[str, Any]]


@app.get("/scenarios")
def get_scenarios(parameter_version: str = "v1", _: Actor = Reader) -> ScenarioView:
    with db() as con:
        params = load_parameters(con, parameter_version)
        paths = con.execute("SELECT * EXCLUDE (weight) FROM macro_scenarios ORDER BY ALL").df()
        return ScenarioView(
            parameter_version=parameter_version,
            weights=ScenarioWeights(**params.get("scenario_weights")),
            paths=paths.to_dict("records"),
        )


class WeightRequest(BaseModel):
    base_version: str = "v1"
    new_version: str
    weights: ScenarioWeights


@app.post("/parameters/requests", status_code=201)
def request_weights(
    req: WeightRequest,
    a: Actor = Depends(need("request_parameter_change")),  # noqa: B008
) -> dict[str, Any]:
    """Saving weights is a request: a different approver must approve it."""
    with db() as con:
        rid = request_change(
            con,
            req.base_version,
            req.new_version,
            {"scenario_weights": req.weights.model_dump()},
            a.user,
        )
        return next(r for r in list_requests(con) if r["request_id"] == rid)


@app.get("/parameters/requests")
def parameter_requests(_: Actor = Reader) -> list[dict[str, Any]]:
    with db() as con:
        return list_requests(con)


@app.post("/parameters/requests/{request_id}/{decision}")
def decide_parameters(
    request_id: int,
    decision: str,
    a: Actor = Depends(need("approve_parameter_change")),  # noqa: B008
) -> dict[str, Any]:
    if decision not in ("approve", "reject"):
        raise HTTPException(status_code=404, detail=f"unknown decision {decision}")
    with db() as con:
        decide_change(con, request_id, a.user, decision == "approve")
        return next(r for r in list_requests(con) if r["request_id"] == request_id)


class ReweightRow(BaseModel):
    exposure_class: str
    ecl_eur: float
    reweighted_ecl_eur: float
    change_eur: float


@app.post("/runs/{run_id}/reweight")
def preview_weights(run_id: str, weights: ScenarioWeights, _: Actor = Reader) -> list[ReweightRow]:
    """ECL impact of other scenario weights before saving them (nothing is stored)."""
    with db() as con:
        df = reweighted_summary(con, run_id, weights.model_dump())
        return [ReweightRow.model_validate(r) for r in df.to_dict("records")]


# ---------------------------------------------------------------- overlays


class OverlayOut(BaseModel):
    overlay_id: int
    exposure_class: str
    segment: str | None
    amount_eur: float
    rationale: str
    owner: str
    approver: str | None
    effective_date: date
    expiry_date: date
    status: str


class OverlayIn(BaseModel):
    exposure_class: str
    segment: str | None = None
    amount_eur: float
    rationale: str
    effective_date: date
    expiry_date: date


class Renewal(BaseModel):
    new_expiry: date


def _out(o: Any) -> OverlayOut:
    d = dict(o.__dict__)
    d["amount_eur"] = d.pop("amount_cents") / 100
    return OverlayOut(**d)


@app.get("/overlays")
def list_overlays(_: Actor = Reader) -> list[OverlayOut]:
    with db() as con:
        return [_out(o) for o in overlay_register.list_all(con)]


@app.post("/overlays", status_code=201)
def create_overlay(
    o: OverlayIn,
    a: Actor = Depends(need("propose_overlay")),  # noqa: B008
) -> OverlayOut:
    """The caller is the owner."""
    with db() as con:
        oid = overlay_register.propose(
            con,
            a.user,
            o.exposure_class,
            o.segment,
            int(round(o.amount_eur * 100)),
            o.rationale,
            o.effective_date,
            o.expiry_date,
            RUN_CLASSES,
        )
        return _out(overlay_register.get(con, oid))


@app.post("/overlays/{overlay_id}/approve")
def approve_overlay(
    overlay_id: int,
    a: Actor = Depends(need("approve_overlay")),  # noqa: B008
) -> OverlayOut:
    with db() as con:
        return _out(overlay_register.approve(con, overlay_id, a.user))


@app.post("/overlays/{overlay_id}/reject")
def reject_overlay(
    overlay_id: int,
    a: Actor = Depends(need("reject_overlay")),  # noqa: B008
) -> OverlayOut:
    with db() as con:
        return _out(overlay_register.reject(con, overlay_id, a.user))


@app.post("/overlays/{overlay_id}/renew")
def renew_overlay(
    overlay_id: int,
    r: Renewal,
    a: Actor = Depends(need("renew_overlay")),  # noqa: B008
) -> OverlayOut:
    with db() as con:
        return _out(overlay_register.renew(con, overlay_id, a.user, r.new_expiry))


# ---------------------------------------------------------------- read models


def _read(fn: Callable[..., Any], *args: Any) -> Any:
    with db() as con:
        return fn(con, *args)


@app.get("/runs")
def runs(limit: int = 50, _: Actor = Reader) -> list[dict[str, Any]]:
    return _read(views.list_runs, limit)  # type: ignore[no-any-return]


@app.get("/runs/{run_id}/lineage")
def run_lineage(run_id: str, _: Actor = Reader) -> dict[str, Any]:
    return _read(views.resolve_run, run_id)  # type: ignore[no-any-return]


@app.get("/portfolio/summary")
def portfolio_summary(
    run_id: str | None = None, basis: str = "ifrs9", _: Actor = Reader
) -> dict[str, Any]:
    """Home-screen figures; basis: ifrs9 (default) or us_gaap."""
    return _read(views.portfolio_summary, run_id, basis)  # type: ignore[no-any-return]


@app.get("/portfolio/ecl")
def portfolio_ecl(
    exposure_class: str,
    run_id: str | None = None,
    stage: int | None = None,
    limit: int = 100,
    offset: int = 0,
    basis: str = "ifrs9",
    _: Actor = Reader,
) -> dict[str, Any]:
    return _read(views.portfolio_ecl, run_id, exposure_class, stage, limit, offset, basis)  # type: ignore[no-any-return]


@app.get("/merchants")
def merchants(run_id: str | None = None, limit: int = 50, _: Actor = Reader) -> dict[str, Any]:
    return _read(views.merchant_liability_overview, run_id, limit)  # type: ignore[no-any-return]


@app.get("/merchants/{merchant_id}")
def merchant(merchant_id: int, run_id: str | None = None, _: Actor = Reader) -> dict[str, Any]:
    return _read(views.merchant_detail, merchant_id, run_id)  # type: ignore[no-any-return]


@app.get("/capital/staging")
def capital_staging(run_id: str | None = None, _: Actor = Reader) -> dict[str, Any]:
    return _read(views.capital_staging, run_id)  # type: ignore[no-any-return]


@app.get("/capital/migration")
def capital_migration(run_id: str | None = None, _: Actor = Reader) -> dict[str, Any] | None:
    with db() as con:
        return views.capital_migration(con, views.resolve_run(con, run_id)["run_id"])


@app.get("/receivables/matrix")
def receivables_matrix(run_id: str | None = None, _: Actor = Reader) -> dict[str, Any]:
    return _read(views.receivables_matrix, run_id)  # type: ignore[no-any-return]


@app.get("/counterparties")
def counterparties(run_id: str | None = None, _: Actor = Reader) -> dict[str, Any]:
    return _read(views.counterparties, run_id)  # type: ignore[no-any-return]


@app.get("/reports/movement")
def movement(
    run_id: str | None = None, exposure_class: str = "capital", _: Actor = Reader
) -> dict[str, Any]:
    return _read(views.movement_report, run_id, exposure_class)  # type: ignore[no-any-return]


@app.get("/stress")
def stress(run_id: str | None = None, _: Actor = Reader) -> dict[str, Any]:
    return _read(views.stress_overview, run_id)  # type: ignore[no-any-return]


@app.get("/stress/single-name/{merchant_id}")
def stress_single_name(
    merchant_id: int, run_id: str | None = None, _: Actor = Reader
) -> dict[str, Any]:
    return _read(views.single_name_failure, run_id, merchant_id)  # type: ignore[no-any-return]


@app.get("/monitoring")
def monitoring(run_id: str | None = None, _: Actor = Reader) -> dict[str, Any]:
    return _read(views.monitoring, run_id)  # type: ignore[no-any-return]


# ---------------------------------------------------------------- stress and replay


class StressRequest(BaseModel):
    kind: str  # single_name | sector_shock | correlated_downturn
    run_id: str | None = None
    merchant_ids: list[int] = []
    sector_shocks: list[dict[str, Any]] = []  # [{"index": "airline_index", "points": 30}]


@app.post("/stress", status_code=201)
def create_stress(
    req: StressRequest,
    a: Actor = Depends(need("stress")),  # noqa: B008
) -> dict[str, Any]:
    with db() as con:
        sid = run_stress(
            con,
            req.kind,
            {"merchant_ids": req.merchant_ids, "sector_shocks": req.sector_shocks},
            req.run_id,
            a.user,
        )
        return stress_result(con, sid)


@app.get("/stress/runs/{stress_id}")
def get_stress(stress_id: str, _: Actor = Reader) -> dict[str, Any]:
    return _read(stress_result, stress_id)  # type: ignore[no-any-return]


@app.get("/replay")
def replay(replay_id: str | None = None, _: Actor = Reader) -> dict[str, Any]:
    return _read(replay_summary, replay_id)  # type: ignore[no-any-return]


# ---------------------------------------------------------------- governance


@app.get("/audit")
def audit_log(limit: int = 200, _: Actor = Reader) -> dict[str, Any]:
    with db() as con:
        intact, broken_at, checked = verify_chain(con)
        events = con.execute(
            "SELECT event_id, CAST(occurred_at AS VARCHAR) AS occurred_at, user_name, action, "
            "entity, entity_id, CAST(before_value AS VARCHAR) AS before_value, "
            "CAST(after_value AS VARCHAR) AS after_value, event_hash FROM audit_log "
            "ORDER BY event_id DESC LIMIT ?",
            [limit],
        ).df()
        return {
            "chain": {"intact": intact, "first_broken_event": broken_at, "events": checked},
            "events": views.records(events),
        }


@app.get("/bases/comparison")
def bases_comparison(run_id: str | None = None, _: Actor = Reader) -> dict[str, Any]:
    """IFRS 9 against US GAAP (CECL) for one run (docs/ecl-concept.md, US GAAP basis)."""
    return _read(views.us_gaap_comparison, run_id)  # type: ignore[no-any-return]


@app.get("/docs/model")
def model_documentation(run_id: str | None = None, _: Actor = Reader) -> dict[str, Any]:
    """The model documentation, with the parameter set of the run it describes."""
    with db() as con:
        run = views.resolve_run(con, run_id)
        rows = con.execute(
            "SELECT name, CAST(value AS VARCHAR), description, approved_by, "
            "CAST(approved_at AS VARCHAR) FROM model_parameters WHERE version = ? ORDER BY name",
            [run["parameter_version"]],
        ).fetchall()
    return {
        "run": run,
        "markdown": DOCS.read_text(),
        "parameters": [
            {"name": n, "value": v, "description": d, "approved_by": b, "approved_at": t}
            for n, v, d, b, t in rows
        ],
    }
