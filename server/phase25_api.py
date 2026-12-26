"""Phase 25 — Platform operations monitoring APIs (/api/platform/v1/operations/*), capacity limits & scheduled report execution."""

from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, text

from server.coordination import redis_status
from server.identity import DB, protect_write
from server.job_platform import enqueue_job, execute_scheduled_report
from server.platform_admin import Admin, _storage_bytes
from server.workspaces import Authorized

platform_ops_router = APIRouter(prefix="/api/platform/v1/operations", dependencies=[Depends(protect_write)])
ws_ops_router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}", dependencies=[Depends(protect_write)])


@platform_ops_router.get("/overview")
def ops_overview(admin: Admin, db: DB):
    admin.require("platform.health.read")
    redis_info = redis_status()
    db_ok = True
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        db_ok = False
    queued = int(db.scalar(text("SELECT count(*) FROM platform_jobs WHERE status='queued'")) or 0)
    claimed = int(db.scalar(text("SELECT count(*) FROM platform_jobs WHERE status='claimed'")) or 0)
    dead = int(db.scalar(text("SELECT count(*) FROM platform_jobs WHERE status='dead_letter'")) or 0)
    alerts_open = int(db.scalar(text("SELECT count(*) FROM operational_alerts WHERE status='open'")) or 0)
    return {
        "api_status": "HEALTHY",
        "database_status": "HEALTHY" if db_ok else "OFFLINE",
        "redis": redis_info,
        "jobs": {"queued": queued, "claimed": claimed, "dead_letter": dead},
        "alerts_open": alerts_open,
        "storage_bytes": _storage_bytes(),
        "telephony_provider": os.getenv("TELEPHONY_PROVIDER", "").strip().lower() or "UNCONFIGURED",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@platform_ops_router.get("/workers")
def ops_workers(admin: Admin, db: DB):
    admin.require("platform.health.read")
    rows = db.execute(text("""
        SELECT workspace_id, worker_id, worker_type, health_status, active_jobs, failed_jobs, queue_depth, last_heartbeat
        FROM worker_heartbeats ORDER BY last_heartbeat DESC LIMIT 50
    """)).mappings().all()
    return {"workers": [dict(r, workspace_id=str(r["workspace_id"]), last_heartbeat=r["last_heartbeat"].isoformat() if r["last_heartbeat"] else None) for r in rows]}


@platform_ops_router.get("/queues")
def ops_queues(admin: Admin, db: DB):
    admin.require("platform.health.read")
    rows = db.execute(text("""
        SELECT job_type, status, count(*) AS cnt
        FROM platform_jobs GROUP BY job_type, status ORDER BY job_type, status
    """)).mappings().all()
    return {"summary": [dict(r) for r in rows]}


@platform_ops_router.get("/database")
def ops_database(admin: Admin, db: DB):
    admin.require("platform.health.read")
    rev = db.scalar(text("SELECT version_num FROM alembic_version"))
    conns = int(db.scalar(text("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()")) or 0)
    size_bytes = int(db.scalar(text("SELECT pg_database_size(current_database())")) or 0)
    return {"status": "HEALTHY", "alembic_revision": rev, "active_connections": conns, "database_size_bytes": size_bytes}


@platform_ops_router.get("/capacity")
def ops_capacity(admin: Admin, db: DB):
    admin.require("platform.health.read")
    rows = db.execute(text("""
        SELECT workspace_id, scope_type, scope_ref, max_concurrent, max_per_minute
        FROM capacity_limits ORDER BY scope_type, scope_ref LIMIT 100
    """)).mappings().all()
    return {"limits": [dict(r, workspace_id=str(r["workspace_id"])) for r in rows]}


@platform_ops_router.get("/alerts")
def ops_alerts(admin: Admin, db: DB):
    admin.require("platform.health.read")
    rows = db.execute(text("""
        SELECT id, severity, source, title, status, created_at FROM operational_alerts
        ORDER BY created_at DESC LIMIT 100
    """)).mappings().all()
    return {"alerts": [dict(r, id=str(r["id"]), created_at=r["created_at"].isoformat() if r["created_at"] else None) for r in rows]}


@platform_ops_router.get("/storage")
def ops_storage(admin: Admin, db: DB):
    admin.require("platform.health.read")
    return {"encrypted_local_configured": bool(os.getenv("SECURITY_ENCRYPTION_KEY", "").strip()), "legacy_bytes": _storage_bytes(), "s3_status": "UNCONFIGURED"}


@platform_ops_router.get("/events")
def ops_events(admin: Admin, db: DB):
    admin.require("platform.audit.read")
    rows = db.execute(text("""
        SELECT id, occurred_at, event, target_type, reason FROM platform_audit
        ORDER BY occurred_at DESC LIMIT 50
    """)).mappings().all()
    return {"events": [dict(r, id=str(r["id"]), occurred_at=r["occurred_at"].isoformat() if r["occurred_at"] else None) for r in rows]}


# --- Workspace Capacity Limits & Scheduled Report Run ---

class CapacityLimitBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    scope_type: Literal["platform", "workspace", "branch", "employee", "provider", "campaign"]
    scope_ref: str = Field(default="default", min_length=1, max_length=120)
    max_concurrent: int = Field(default=5, ge=1, le=1000)
    max_per_minute: int = Field(default=60, ge=1, le=10000)


@ws_ops_router.get("/capacity")
def list_ws_capacity(access: Authorized, db: DB):
    rows = db.execute(text("""
        SELECT id, scope_type, scope_ref, max_concurrent, max_per_minute
        FROM capacity_limits WHERE workspace_id=:w ORDER BY scope_type, scope_ref
    """), {"w": access.workspace.id}).mappings().all()
    return {"limits": [dict(r, id=str(r["id"])) for r in rows]}


@ws_ops_router.put("/capacity")
def upsert_ws_capacity(body: CapacityLimitBody, access: Authorized, db: DB):
    if access.membership.role not in {"Owner", "Admin"}:
        raise HTTPException(403, "Owner or Admin required.")
    db.execute(text("""
        INSERT INTO capacity_limits (workspace_id, id, scope_type, scope_ref, max_concurrent, max_per_minute, updated_at)
        VALUES (:w, :id, :st, :sr, :mc, :mpm, now())
        ON CONFLICT (workspace_id, scope_type, scope_ref) DO UPDATE SET
            max_concurrent=:mc, max_per_minute=:mpm, updated_at=now()
    """), {
        "w": access.workspace.id, "id": uuid4(), "st": body.scope_type,
        "sr": body.scope_ref, "mc": body.max_concurrent, "mpm": body.max_per_minute,
    })
    return {"saved": True, **body.model_dump()}


@ws_ops_router.post("/analytics/schedules/{schedule_id}/run")
def run_scheduled_report_now(schedule_id: UUID, access: Authorized, db: DB):
    access.require("workspace.read")
    try:
        out = execute_scheduled_report(db, access.workspace.id, schedule_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from None
    return out


@ws_ops_router.get("/analytics/schedules/{schedule_id}/runs")
def list_scheduled_report_runs(schedule_id: UUID, access: Authorized, db: DB):
    rows = db.execute(text("""
        SELECT id, status, export_format, row_count, size_bytes, error_summary, started_at, completed_at
        FROM bi_scheduled_report_runs
        WHERE workspace_id=:w AND schedule_id=:s ORDER BY started_at DESC LIMIT 50
    """), {"w": access.workspace.id, "s": schedule_id}).mappings().all()
    return {"runs": [dict(r, id=str(r["id"]), started_at=r["started_at"].isoformat() if r["started_at"] else None, completed_at=r["completed_at"].isoformat() if r["completed_at"] else None) for r in rows]}
