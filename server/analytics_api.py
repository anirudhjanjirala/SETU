"""Phase 22 — Workspace Analytics, Metric Registry, Custom Report Builder & CSV/XLSX/PDF Export APIs."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from server.analytics_service import METRIC_REGISTRY, compute_workspace_analytics, resolve_range
from server.identity import DB, protect_write
from server.report_exports import export_csv, export_pdf, export_xlsx
from server.workspaces import Authorized, audit, read_branch

router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}/analytics", dependencies=[Depends(protect_write)])

ALLOWED_SOURCES = {
    "contacts": ("crm_contacts", ["name", "phone", "email", "created_at"]),
    "leads": ("crm_leads", ["name", "source", "status", "priority", "created_at"]),
    "deals": ("crm_deals", ["name", "value", "currency", "created_at"]),
    "calls": ("telephony_call_attempts", ["direction", "status", "provider", "requested_at"]),
    "appointments": ("ops_appointments", ["booking_ref", "status", "authority_mode", "start_at"]),
    "campaigns": ("outbound_campaigns", ["name", "state", "timezone", "created_at"]),
    "messages": ("comm_messages", ["channel", "direction", "delivery_status", "is_simulated", "created_at"]),
    "workflows": ("wf_runs", ["trigger_event", "status", "started_at"]),
    "usage": ("usage_events", ["metric_key", "quantity", "unit", "source_kind", "recorded_at"]),
}


class ReportInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=150)
    description: str = Field(default="", max_length=1000)
    data_source: Literal["contacts", "leads", "deals", "calls", "appointments", "campaigns", "messages", "workflows", "usage"]
    dimensions: list[str] = Field(default_factory=list, max_length=10)
    measures: list[str] = Field(default_factory=list, max_length=10)
    filters: dict = Field(default_factory=dict)
    chart_type: Literal["table", "bar", "line", "area", "funnel", "donut"] = "table"
    visibility: Literal["workspace", "private", "admins"] = "workspace"
    branch_id: UUID | None = None


class ScheduleReportInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    report_id: UUID
    cadence: Literal["daily", "weekly", "monthly"] = "weekly"
    export_format: Literal["csv", "xlsx", "pdf"] = "csv"


def _run_typed_report(db, wid: UUID, data_source: str, limit: int = 200) -> tuple[list[str], list[list]]:
    if data_source not in ALLOWED_SOURCES:
        raise HTTPException(422, f"Unsupported data source '{data_source}'.")
    table, cols = ALLOWED_SOURCES[data_source]
    order_col = cols[-1]
    rows = db.execute(text(f"""
        SELECT {', '.join(cols)} FROM {table} WHERE workspace_id=:w ORDER BY {order_col} DESC LIMIT :lim
    """), {"w": wid, "lim": limit}).all()
    return cols, [[(v.isoformat() if isinstance(v, datetime) else ("" if v is None else str(v))) for v in r] for r in rows]


@router.get("/metrics")
def list_metrics(access: Authorized):
    access.require("workspace.read")
    return {"items": METRIC_REGISTRY}


@router.get("/overview")
def analytics_overview(
    access: Authorized, db: DB,
    preset: str = "30d",
    start: datetime | None = None,
    end: datetime | None = None,
    include_mock: bool = True,
    branch_id: UUID | None = None,
):
    access.require("workspace.read")
    if branch_id:
        read_branch(db, access, branch_id)
    s, e = resolve_range(preset, start, end)
    if e < s:
        raise HTTPException(422, "end must be after start.")
    return compute_workspace_analytics(db, access.workspace.id, start=s, end=e, include_mock=include_mock, branch_id=branch_id)


@router.get("/reports")
def list_reports(access: Authorized, db: DB):
    access.require("workspace.read")
    rows = db.execute(text("""
        SELECT id, name, description, data_source, dimensions, measures, filters, chart_type, visibility, updated_at
        FROM bi_saved_reports WHERE workspace_id=:w AND archived=false ORDER BY updated_at DESC
    """), {"w": access.workspace.id}).mappings().all()
    return {"items": [dict(r, id=str(r["id"])) for r in rows]}


@router.post("/reports", status_code=201)
def create_report(body: ReportInput, access: Authorized, db: DB):
    access.require("crm.write")
    if body.branch_id:
        read_branch(db, access, body.branch_id)
    rid = uuid4()
    db.execute(text("""
        INSERT INTO bi_saved_reports(
            workspace_id, id, branch_id, name, description, data_source,
            dimensions, measures, filters, chart_type, visibility, created_by
        ) VALUES (
            :w, :i, :b, :n, :d, :ds,
            CAST(:dim AS jsonb), CAST(:mea AS jsonb), CAST(:flt AS jsonb), :ct, :vis, :u
        )
    """), {
        "w": access.workspace.id, "i": rid, "b": body.branch_id, "n": body.name,
        "d": body.description, "ds": body.data_source,
        "dim": json.dumps(body.dimensions), "mea": json.dumps(body.measures),
        "flt": json.dumps(body.filters), "ct": body.chart_type, "vis": body.visibility,
        "u": access.membership.user_id,
    })
    audit(db, access, "bi.report.created", target_id=rid)
    return {"id": str(rid), "name": body.name, "data_source": body.data_source}


@router.get("/reports/{report_id}/run")
def run_report(report_id: UUID, access: Authorized, db: DB):
    access.require("workspace.read")
    r = db.execute(text("SELECT name, data_source, chart_type FROM bi_saved_reports WHERE workspace_id=:w AND id=:i AND archived=false"),
                   {"w": access.workspace.id, "i": report_id}).mappings().first()
    if not r:
        raise HTTPException(404, "Saved report not found.")
    headers, rows = _run_typed_report(db, access.workspace.id, r["data_source"])
    return {"name": r["name"], "data_source": r["data_source"], "chart_type": r["chart_type"], "headers": headers, "rows": rows, "row_count": len(rows)}


@router.get("/reports/{report_id}/export")
def export_report(report_id: UUID, access: Authorized, db: DB, fmt: Literal["csv", "xlsx", "pdf"] = Query("csv")):
    access.require("workspace.read")
    r = db.execute(text("SELECT name, data_source FROM bi_saved_reports WHERE workspace_id=:w AND id=:i AND archived=false"),
                   {"w": access.workspace.id, "i": report_id}).mappings().first()
    if not r:
        raise HTTPException(404, "Saved report not found.")
    headers, rows = _run_typed_report(db, access.workspace.id, r["data_source"])
    meta = {
        "business_name": access.workspace.name,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "date_range": "Latest records (up to 200)",
    }
    safe_name = "".join(c if c.isalnum() or c in "-_" else "_" for c in r["name"])[:60] or "report"
    if fmt == "xlsx":
        return Response(
            content=export_xlsx(r["name"], headers, rows),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f"attachment; filename={safe_name}.xlsx"},
        )
    if fmt == "pdf":
        return Response(
            content=export_pdf(r["name"], headers, rows, meta=meta),
            media_type="application/pdf",
            headers={"Content-Disposition": f"attachment; filename={safe_name}.pdf"},
        )
    return Response(
        content=export_csv(r["name"], headers, rows, meta=meta),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename={safe_name}.csv"},
    )


@router.get("/scheduled")
def list_scheduled_reports(access: Authorized, db: DB):
    access.require("workspace.read")
    rows = db.execute(text("""
        SELECT s.id, s.report_id, r.name AS report_name, s.cadence, s.export_format,
               s.next_run_at, s.last_run_at, s.status, s.delivery_status
        FROM bi_scheduled_reports s
        JOIN bi_saved_reports r ON r.workspace_id=s.workspace_id AND r.id=s.report_id
        WHERE s.workspace_id=:w ORDER BY s.next_run_at ASC
    """), {"w": access.workspace.id}).mappings().all()
    return {"items": [dict(r, id=str(r["id"]), report_id=str(r["report_id"])) for r in rows]}


@router.post("/scheduled", status_code=201)
def create_scheduled_report(body: ScheduleReportInput, access: Authorized, db: DB):
    access.require("crm.write")
    exists = db.scalar(text("SELECT 1 FROM bi_saved_reports WHERE workspace_id=:w AND id=:i"),
                       {"w": access.workspace.id, "i": body.report_id})
    if not exists:
        raise HTTPException(404, "Saved report not found.")
    sid = uuid4()
    db.execute(text("""
        INSERT INTO bi_scheduled_reports(workspace_id, id, report_id, cadence, export_format, status, delivery_status)
        VALUES (:w, :i, :r, :c, :f, 'active', 'local_only')
    """), {"w": access.workspace.id, "i": sid, "r": body.report_id, "c": body.cadence, "f": body.export_format})
    return {"id": str(sid), "delivery_status": "local_only", "note": "Email delivery requires configured provider."}
