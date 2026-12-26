"""Phase 20 — Universal Business Integration Engine APIs."""

from __future__ import annotations

import hashlib
import json
import secrets
from datetime import datetime
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import text

from server.identity import DB, protect_write
from server.integrations_engine import (
    INTEGRATION_CATALOG,
    apply_field_mapping,
    escape_csv_cell,
    validate_webhook_url,
)
from server.workspaces import Authorized, audit, read_branch

catalog_router = APIRouter(prefix="/api/v1/integrations")
router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}/integrations", dependencies=[Depends(protect_write)])


class ConnectionInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    connector_key: str = Field(min_length=2, max_length=60)
    display_name: str = Field(min_length=1, max_length=150)
    branch_id: UUID | None = None
    source_of_truth: Literal["internal", "external", "merge"] = "internal"
    config: dict = Field(default_factory=dict)


class MappingInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    connection_id: UUID | None = None
    name: str = Field(min_length=1, max_length=150)
    source_object: str = Field(min_length=1, max_length=60)
    destination_object: str = Field(min_length=1, max_length=60)
    rules: list[dict] = Field(default_factory=list, max_length=100)


class MappingPreviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rules: list[dict] = Field(default_factory=list)
    sample_row: dict = Field(default_factory=dict)


class CalendarSyncInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    appointment_id: UUID | None = None
    external_event_id: str = Field(min_length=2, max_length=180)
    title: str = Field(min_length=1, max_length=200)
    start_at: datetime
    end_at: datetime
    timezone: str = "Asia/Kolkata"
    status: Literal["confirmed", "cancelled", "tentative"] = "confirmed"


class SheetImportInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rows: list[dict] = Field(default_factory=list, max_length=500)
    mapping_rules: list[dict] = Field(default_factory=list)
    dry_run: StrictBool = True
    create_leads: StrictBool = True
    branch_id: UUID | None = None


class WebhookInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=150)
    direction: Literal["incoming", "outgoing"] = "outgoing"
    target_url: str = Field(default="", max_length=500)
    event_subscriptions: list[str] = Field(default_factory=list, max_length=30)
    branch_id: UUID | None = None


class SyncJobInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    connection_id: UUID
    sync_mode: Literal["manual", "scheduled", "incremental", "full"] = "incremental"
    direction: Literal["one_way", "two_way"] = "one_way"
    idempotency_key: str = Field(min_length=4, max_length=160)


@catalog_router.get("/catalog")
def get_catalog():
    return {"items": INTEGRATION_CATALOG}


@router.get("/connections")
def list_connections(access: Authorized, db: DB):
    access.require("workspace.read")
    rows = db.execute(text("""
        SELECT id, branch_id, connector_key, category, display_name, connection_status,
               source_of_truth, config, last_sync_at, last_error, version, updated_at
        FROM int_connections WHERE workspace_id=:w ORDER BY display_name
    """), {"w": access.workspace.id}).mappings().all()
    # Explicitly NEVER expose secret_digest!
    return {"items": [dict(r, id=str(r["id"]), branch_id=str(r["branch_id"]) if r["branch_id"] else None) for r in rows]}


@router.post("/connections", status_code=201)
def create_connection(body: ConnectionInput, access: Authorized, db: DB):
    access.require("agents.manage")
    if body.branch_id:
        read_branch(db, access, body.branch_id)
    cat = next((c for c in INTEGRATION_CATALOG if c["key"] == body.connector_key), None)
    if not cat:
        raise HTTPException(422, f"Unknown connector '{body.connector_key}'.")
    status = "MOCK" if cat["sandbox_available"] else "UNCONFIGURED"
    cid = uuid4()
    db.execute(text("""
        INSERT INTO int_connections(workspace_id, id, branch_id, connector_key, category, display_name, connection_status, source_of_truth, config)
        VALUES (:w, :i, :b, :ck, :cat, :n, :st, :sot, CAST(:cfg AS jsonb))
    """), {"w": access.workspace.id, "i": cid, "b": body.branch_id, "ck": body.connector_key,
           "cat": cat["category"], "n": body.display_name, "st": status,
           "sot": body.source_of_truth, "cfg": json.dumps(body.config)})
    audit(db, access, "integration.connection.created", target_id=cid, role=f"{body.connector_key}:{status}")
    return {"id": str(cid), "connector_key": body.connector_key, "connection_status": status}


@router.delete("/connections/{connection_id}")
def disconnect_connection(connection_id: UUID, access: Authorized, db: DB):
    access.require("agents.manage")
    db.execute(text("UPDATE int_connections SET connection_status='DISCONNECTED', updated_at=now() WHERE workspace_id=:w AND id=:i"),
               {"w": access.workspace.id, "i": connection_id})
    return {"disconnected": True}


# --- Field Mappings ---

@router.get("/mappings")
def list_mappings(access: Authorized, db: DB):
    access.require("workspace.read")
    rows = db.execute(text("""
        SELECT id, connection_id, name, source_object, destination_object, rules, version, active, updated_at
        FROM int_field_mappings WHERE workspace_id=:w AND active=true ORDER BY name
    """), {"w": access.workspace.id}).mappings().all()
    return {"items": [dict(r, id=str(r["id"]), connection_id=str(r["connection_id"]) if r["connection_id"] else None) for r in rows]}


@router.post("/mappings", status_code=201)
def create_mapping(body: MappingInput, access: Authorized, db: DB):
    access.require("agents.manage")
    mid = uuid4()
    db.execute(text("""
        INSERT INTO int_field_mappings(workspace_id, id, connection_id, name, source_object, destination_object, rules)
        VALUES (:w, :i, :cid, :n, :so, :do, CAST(:r AS jsonb))
    """), {"w": access.workspace.id, "i": mid, "cid": body.connection_id, "n": body.name,
           "so": body.source_object, "do": body.destination_object, "r": json.dumps(body.rules)})
    return {"id": str(mid), "name": body.name}


@router.post("/mappings/preview")
def preview_mapping(body: MappingPreviewInput, access: Authorized):
    access.require("workspace.read")
    mapped, errors = apply_field_mapping(body.sample_row, body.rules)
    return {"mapped": mapped, "errors": errors, "valid": len(errors) == 0}


# --- Google Calendar Local Simulator ---

@router.get("/calendar/events")
def list_calendar_events(access: Authorized, db: DB):
    access.require("workspace.read")
    rows = db.execute(text("""
        SELECT id, appointment_id, external_event_id, title, start_at, end_at, timezone, status, is_simulated, updated_at
        FROM int_calendar_events WHERE workspace_id=:w ORDER BY start_at ASC
    """), {"w": access.workspace.id}).mappings().all()
    return {"items": [dict(r, id=str(r["id"]), appointment_id=str(r["appointment_id"]) if r["appointment_id"] else None) for r in rows]}


@router.post("/calendar/sync-appointment")
def sync_calendar_event(body: CalendarSyncInput, access: Authorized, db: DB):
    access.require("crm.write")
    wid = access.workspace.id
    if body.end_at <= body.start_at:
        raise HTTPException(422, "end_at must be after start_at.")
    existing = db.execute(text("SELECT id FROM int_calendar_events WHERE workspace_id=:w AND external_event_id=:eid"),
                          {"w": wid, "eid": body.external_event_id}).mappings().first()
    if body.status != "cancelled":
        conflict = db.scalar(text("""
            SELECT count(*) FROM int_calendar_events
            WHERE workspace_id=:w AND status='confirmed' AND external_event_id <> :eid
              AND start_at < :et AND end_at > :st
        """), {"w": wid, "eid": body.external_event_id, "st": body.start_at, "et": body.end_at}) or 0
        if conflict > 0:
            raise HTTPException(409, "Simulated calendar conflict: overlapping confirmed event exists.")
    if existing:
        db.execute(text("""
            UPDATE int_calendar_events
            SET title=:t, start_at=:st, end_at=:et, timezone=:tz, status=:s, updated_at=now()
            WHERE workspace_id=:w AND id=:i
        """), {"w": wid, "i": existing["id"], "t": body.title, "st": body.start_at,
               "et": body.end_at, "tz": body.timezone, "s": body.status})
        return {"id": str(existing["id"]), "updated": True, "is_simulated": True, "status": body.status}
    eid = uuid4()
    db.execute(text("""
        INSERT INTO int_calendar_events(workspace_id, id, appointment_id, external_event_id, title, start_at, end_at, timezone, status, is_simulated)
        VALUES (:w, :i, :aid, :ext, :t, :st, :et, :tz, :s, true)
    """), {"w": wid, "i": eid, "aid": body.appointment_id, "ext": body.external_event_id,
           "t": body.title, "st": body.start_at, "et": body.end_at, "tz": body.timezone, "s": body.status})
    return {"id": str(eid), "created": True, "is_simulated": True, "status": body.status}


# --- Google Sheets Local Simulator (formula-safe export + dedup import) ---

@router.post("/sheets/import")
def sheets_import(body: SheetImportInput, access: Authorized, db: DB):
    access.require("crm.write")
    wid = access.workspace.id
    if body.branch_id:
        read_branch(db, access, body.branch_id)
    results = []
    created_contacts = 0
    created_leads = 0
    duplicates = 0
    failed = 0
    for idx, raw_row in enumerate(body.rows, start=1):
        if body.mapping_rules:
            mapped, errs = apply_field_mapping(raw_row, body.mapping_rules)
        else:
            mapped, errs = dict(raw_row), []
        if errs or not str(mapped.get("name", "")).strip():
            failed += 1
            results.append({"row": idx, "status": "error", "errors": errs or ["Missing name"]})
            continue
        name = str(mapped["name"]).strip()[:150]
        phone = str(mapped.get("phone") or "").strip()[:40] or None
        email = str(mapped.get("email") or "").strip()[:180] or None
        dup = None
        if phone:
            dup = db.scalar(text("SELECT id FROM crm_contacts WHERE workspace_id=:w AND archived=false AND phone=:p LIMIT 1"),
                            {"w": wid, "p": phone})
        if not dup and email:
            dup = db.scalar(text("SELECT id FROM crm_contacts WHERE workspace_id=:w AND archived=false AND lower(email)=lower(:e) LIMIT 1"),
                            {"w": wid, "e": email})
        if dup:
            duplicates += 1
            results.append({"row": idx, "status": "duplicate", "contact_id": str(dup)})
            continue
        if body.dry_run:
            results.append({"row": idx, "status": "ready", "mapped": mapped})
            continue
        cid = uuid4()
        db.execute(text("""
            INSERT INTO crm_contacts(workspace_id, id, branch_id, name, phone, email, custom, created_at, updated_at, archived)
            VALUES (:w, :i, :b, :n, :p, :e, '{}'::jsonb, now(), now(), false)
        """), {"w": wid, "i": cid, "b": body.branch_id, "n": name, "p": phone, "e": email})
        created_contacts += 1
        lid = None
        if body.create_leads:
            lid = uuid4()
            db.execute(text("""
                INSERT INTO crm_leads(workspace_id, id, branch_id, contact_id, name, source, status, custom, created_at, updated_at, archived)
                VALUES (:w, :i, :b, :c, :n, 'google_sheets_sim', 'new', '{}'::jsonb, now(), now(), false)
            """), {"w": wid, "i": lid, "b": body.branch_id, "c": cid, "n": f"{name} Enquiry"[:150]})
            created_leads += 1
            from server.workflow_engine import dispatch_business_event
            dispatch_business_event(db, wid, "lead.created", f"sheet.lead:{lid}", {
                "contact_id": str(cid), "lead_id": str(lid), "name": name, "phone": phone, "email": email,
            }, branch_id=body.branch_id, actor_id=access.membership.user_id)
        results.append({"row": idx, "status": "imported", "contact_id": str(cid), "lead_id": str(lid) if lid else None})
    return {
        "dry_run": body.dry_run, "is_simulated": True,
        "created_contacts": created_contacts, "created_leads": created_leads,
        "duplicates": duplicates, "failed": failed, "rows": results,
    }


@router.get("/sheets/export-safe")
def sheets_export_safe(access: Authorized, db: DB):
    """Formula-injection-safe CSV export of workspace contacts."""
    access.require("crm.read")
    rows = db.execute(text("""
        SELECT name, phone, email FROM crm_contacts WHERE workspace_id=:w AND archived=false ORDER BY name LIMIT 500
    """), {"w": access.workspace.id}).mappings().all()
    lines = ["name,phone,email"]
    for r in rows:
        vals = [escape_csv_cell(r["name"]), escape_csv_cell(r["phone"]), escape_csv_cell(r["email"])]
        quoted = ['"' + v.replace('"', '""') + '"' for v in vals]
        lines.append(",".join(quoted))
    return Response(content="\n".join(lines), media_type="text/csv",
                    headers={"Content-Disposition": "attachment; filename=contacts_safe.csv"})


# --- Webhooks (SSRF guarded, secret rotated one-time display) ---

@router.get("/webhooks")
def list_webhooks(access: Authorized, db: DB):
    access.require("workspace.read")
    rows = db.execute(text("""
        SELECT id, name, direction, target_url, event_subscriptions, status, retry_count, updated_at
        FROM int_webhooks WHERE workspace_id=:w ORDER BY name
    """), {"w": access.workspace.id}).mappings().all()
    # Explicitly NEVER expose secret_digest!
    return {"items": [dict(r, id=str(r["id"])) for r in rows]}


@router.post("/webhooks", status_code=201)
def create_webhook(body: WebhookInput, access: Authorized, db: DB):
    access.require("agents.manage")
    if body.direction == "outgoing" and body.target_url:
        ok, err = validate_webhook_url(body.target_url)
        if not ok:
            raise HTTPException(422, err)
    raw_secret = secrets.token_urlsafe(24)
    digest = hashlib.sha256(raw_secret.encode("utf-8")).hexdigest()
    wid_id = uuid4()
    db.execute(text("""
        INSERT INTO int_webhooks(workspace_id, id, branch_id, name, direction, target_url, event_subscriptions, secret_digest, status)
        VALUES (:w, :i, :b, :n, :d, :u, CAST(:ev AS jsonb), :dig, 'active')
    """), {"w": access.workspace.id, "i": wid_id, "b": body.branch_id, "n": body.name,
           "d": body.direction, "u": body.target_url, "ev": json.dumps(body.event_subscriptions), "dig": digest})
    return {"id": str(wid_id), "name": body.name, "status": "active", "signing_secret_once": raw_secret}


@router.post("/webhooks/{webhook_id}/rotate-secret")
def rotate_webhook_secret(webhook_id: UUID, access: Authorized, db: DB):
    access.require("agents.manage")
    raw_secret = secrets.token_urlsafe(24)
    digest = hashlib.sha256(raw_secret.encode("utf-8")).hexdigest()
    db.execute(text("UPDATE int_webhooks SET secret_digest=:d, updated_at=now() WHERE workspace_id=:w AND id=:i"),
               {"w": access.workspace.id, "i": webhook_id, "d": digest})
    return {"id": str(webhook_id), "signing_secret_once": raw_secret}


@router.post("/sync-jobs", status_code=201)
def create_sync_job(body: SyncJobInput, access: Authorized, db: DB):
    access.require("agents.manage")
    wid = access.workspace.id
    dup = db.execute(text("SELECT id, status FROM int_sync_jobs WHERE workspace_id=:w AND idempotency_key=:k"),
                     {"w": wid, "k": body.idempotency_key}).mappings().first()
    if dup:
        return {"duplicate": True, "id": str(dup["id"]), "status": dup["status"]}
    conn = db.scalar(text("SELECT 1 FROM int_connections WHERE workspace_id=:w AND id=:i"), {"w": wid, "i": body.connection_id})
    if not conn:
        raise HTTPException(404, "Integration connection not found.")
    jid = uuid4()
    db.execute(text("""
        INSERT INTO int_sync_jobs(workspace_id, id, connection_id, sync_mode, direction, status, idempotency_key, ended_at)
        VALUES (:w, :i, :cid, :sm, :dir, 'completed', :ik, now())
    """), {"w": wid, "i": jid, "cid": body.connection_id, "sm": body.sync_mode, "dir": body.direction, "ik": body.idempotency_key})
    db.execute(text("UPDATE int_connections SET last_sync_at=now(), updated_at=now() WHERE workspace_id=:w AND id=:i"),
               {"w": wid, "i": body.connection_id})
    return {"duplicate": False, "id": str(jid), "status": "completed", "is_simulated": True}


@router.get("/sync-jobs")
def list_sync_jobs(access: Authorized, db: DB):
    access.require("workspace.read")
    rows = db.execute(text("""
        SELECT id, connection_id, sync_mode, direction, status, records_processed, records_failed, error_summary, started_at, ended_at
        FROM int_sync_jobs WHERE workspace_id=:w ORDER BY started_at DESC LIMIT 100
    """), {"w": access.workspace.id}).mappings().all()
    return {"items": [dict(r, id=str(r["id"]), connection_id=str(r["connection_id"])) for r in rows]}
