"""Run exports: CSV (one table), XLSX (workbook) and PDF (report). Every export carries the
run's lineage and is written to the audit log by the caller."""

from __future__ import annotations

import io
import json
from typing import Any

import pandas as pd
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from db.reconciliation import movement_table, reconciliation_table, stage_movement_table
from db.runner import load_params, run_summary
from db.store import Connection
from db.views import resolve_run

CSV_TABLES = (
    "summary",
    "reconciliation",
    "movement",
    "exposures",
    "merchant_liability",
    "sensitivities",
    "overlays",
)


def lineage(con: Connection, run_id: str) -> pd.DataFrame:
    run = resolve_run(con, run_id)
    keys = (
        "run_id",
        "reporting_date",
        "status",
        "parameter_version",
        "parameter_hash",
        "snapshot_id",
        "opening_run_id",
        "opening_date",
        "created_by",
        "created_at",
    )
    return pd.DataFrame([{"field": k, "value": run.get(k)} for k in keys])


def table(con: Connection, run_id: str, name: str) -> pd.DataFrame:
    if name == "summary":
        return run_summary(con, run_id)
    if name == "reconciliation":
        return reconciliation_table(con, run_id)
    if name == "movement":
        return movement_table(con, run_id)
    if name == "exposures":
        return con.execute(
            "SELECT exposure_class, exposure_id, stage, pd, lgd, ead_cents / 100 AS ead_eur, "
            "ecl_cents / 100 AS ecl_eur FROM run_results WHERE run_id = ? AND scenario = "
            "'weighted' ORDER BY exposure_class, exposure_id",
            [run_id],
        ).df()
    if name == "merchant_liability":
        return con.execute(
            "SELECT r.merchant_id, m.name, m.merchant_category, r.gead_cents / 100 AS gead_eur, "
            "r.nead_cents / 100 AS nead_eur, r.nead_severe_cents / 100 AS nead_severe_eur, "
            "r.el_cents / 100 AS el_eur, r.required_deposit_cents / 100 AS required_deposit_eur, "
            "r.deposit_shortfall_cents / 100 AS deposit_shortfall_eur, r.ias37_provision_cents "
            "/ 100 AS ias37_provision_eur FROM merchant_liability_results r JOIN merchants m "
            "USING (merchant_id) WHERE r.run_id = ? ORDER BY r.nead_cents DESC",
            [run_id],
        ).df()
    if name == "sensitivities":
        return con.execute(
            "SELECT exposure_class, driver, shock, ecl_cents / 100 AS ecl_eur FROM "
            "run_sensitivities WHERE run_id = ? ORDER BY 1, 2, 3",
            [run_id],
        ).df()
    if name == "overlays":
        return con.execute(
            "SELECT o.overlay_id, o.exposure_class, o.segment, r.amount_cents / 100 AS "
            "amount_eur, o.owner, o.approver, o.rationale FROM run_overlays r JOIN overlays o "
            "USING (overlay_id) WHERE r.run_id = ? ORDER BY 1",
            [run_id],
        ).df()
    raise ValueError(f"unknown table {name}; choose from {', '.join(CSV_TABLES)}")


def to_csv(con: Connection, run_id: str, name: str) -> bytes:
    buf = io.StringIO()
    buf.write(f"# run {run_id}\n")
    table(con, run_id, name).to_csv(buf, index=False)
    return buf.getvalue().encode()


def to_xlsx(con: Connection, run_id: str) -> bytes:
    run = resolve_run(con, run_id)
    params = load_params(con, run["parameter_version"])
    sheets: dict[str, pd.DataFrame] = {
        "Lineage": lineage(con, run_id),
        "Summary": run_summary(con, run_id),
        "Reconciliation": reconciliation_table(con, run_id),
        "Movement": movement_table(con, run_id),
        "Capital by stage": stage_movement_table(con, run_id, "capital"),
        "Merchant liability": table(con, run_id, "merchant_liability").head(50),
        "Sensitivities": table(con, run_id, "sensitivities"),
        "Overlays": table(con, run_id, "overlays"),
        "Parameters": pd.DataFrame(
            [
                {"name": k, "value": json.dumps(v, sort_keys=True)}
                for k, v in sorted(params.values.items())  # noqa: PD011 (a mapping)
            ]
        ),
    }
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        for name, df in sheets.items():
            df.to_excel(xw, sheet_name=name, index=False)
    return buf.getvalue()


def _pdf_table(df: pd.DataFrame, money: set[str]) -> Table:
    def fmt(col: str, v: Any) -> str:
        if v is None or (isinstance(v, float) and v != v):
            return "-"
        if col in money:
            return f"{float(v):,.0f}"
        if isinstance(v, float):
            return f"{v:,.4f}"
        return str(v)

    data = [list(df.columns)] + [
        [fmt(c, v) for c, v in zip(df.columns, row, strict=True)]
        for row in df.itertuples(index=False)
    ]
    t = Table(data, repeatRows=1)
    style: list[Any] = [
        ("FONT", (0, 0), (-1, -1), "Helvetica", 7),
        ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 7),
        ("LINEBELOW", (0, 0), (-1, 0), 0.5, colors.grey),
    ]
    for i, col in enumerate(df.columns):  # numbers right-aligned, text left
        if pd.api.types.is_numeric_dtype(df[col]):
            style.append(("ALIGN", (i, 0), (i, -1), "RIGHT"))
    t.setStyle(TableStyle(style))
    return t


def to_pdf(con: Connection, run_id: str) -> bytes:
    run = resolve_run(con, run_id)
    styles = getSampleStyleSheet()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(A4),
        leftMargin=12 * mm,
        rightMargin=12 * mm,
        topMargin=12 * mm,
        bottomMargin=12 * mm,
        title=f"Hybrid ECL run {run_id}",
    )
    story: list[Any] = [
        Paragraph("Hybrid expected credit loss: run report", styles["Title"]),
        Paragraph(
            f"Run {run_id}, reporting date {run['reporting_date']}, parameters "
            f"{run['parameter_version']} ({run['parameter_hash']}), data snapshot "
            f"{run['snapshot_id']}. Amounts in EUR.",
            styles["Normal"],
        ),
        Spacer(1, 6 * mm),
        Paragraph("ECL by exposure class", styles["Heading2"]),
        _pdf_table(
            run_summary(con, run_id).drop(columns=["coverage"]),
            {"ead_eur", "ecl_eur", "overlay_eur", "total_eur"},
        ),
    ]
    if run.get("opening_run_id"):
        rec = reconciliation_table(con, run_id)
        story += [
            Spacer(1, 6 * mm),
            Paragraph(
                f"P&L identity from opening run {run['opening_run_id']} "
                f"({run.get('opening_date')}): charge = write-offs + closing - opening "
                "- recoveries (EUR m)",
                styles["Heading2"],
            ),
            _pdf_table(rec, set()),
        ]
    ov = table(con, run_id, "overlays").drop(columns=["rationale"])
    if len(ov):
        story += [
            Spacer(1, 6 * mm),
            Paragraph("Overlays applied", styles["Heading2"]),
            _pdf_table(ov, {"amount_eur"}),
        ]
    doc.build(story)
    return buf.getvalue()
