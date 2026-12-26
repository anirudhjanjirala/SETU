"""Phase 21 — Advanced Telephony Operations API (extends Phase 9–10 architecture without duplicating it)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import text

from server.identity import DB, protect_write
from server.workspaces import Authorized, audit, read_branch

router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}/telephony-ops", dependencies=[Depends(protect_write)])

TRANSFER_TRANSITIONS: dict[str, set[str]] = {
    "NOT_REQUESTED": {"REQUESTED"},
    "REQUESTED": {"VALIDATING", "CANCELLED", "FAILED"},
    "VALIDATING": {"QUEUED", "FAILED", "CANCELLED"},
    "QUEUED": {"RINGING", "CANCELLED", "FALLBACK"},
    "RINGING": {"ACCEPTED", "FAILED", "FALLBACK", "CANCELLED"},
    "ACCEPTED": {"BRIDGING", "FAILED", "CANCELLED"},
    "BRIDGING": {"CONNECTED", "FAILED", "FALLBACK"},
    "CONNECTED": {"COMPLETED", "FAILED"},
    "FALLBACK": {"COMPLETED", "CANCELLED"},
    "FAILED": set(),
    "CANCELLED": set(),
    "COMPLETED": set(),
}

PROVIDER_CAPABILITIES = [
    {"key": "mock", "name": "Local Mock Simulator", "status": "MOCK",
     "inbound": True, "outbound": True, "streaming": False, "sip": False, "transfer": True, "recording": False},
    {"key": "exotel", "name": "Exotel", "status": "UNCONFIGURED",
     "inbound": True, "outbound": True, "streaming": True, "sip": True, "transfer": True, "recording": True},
    {"key": "twilio", "name": "Twilio", "status": "UNCONFIGURED",
     "inbound": True, "outbound": True, "streaming": True, "sip": True, "transfer": True, "recording": True},
    {"key": "plivo", "name": "Plivo", "status": "UNCONFIGURED",
     "inbound": True, "outbound": True, "streaming": True, "sip": True, "transfer": True, "recording": True},
    {"key": "generic_sip", "name": "Generic SIP Carrier", "status": "UNCONFIGURED",
     "inbound": True, "outbound": True, "streaming": True, "sip": True, "transfer": True, "recording": False},
]


class RoutingRuleInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=150)
    branch_id: UUID | None = None
    phone_number_id: UUID | None = None
    language: str = Field(default="any", max_length=16)
    schedule_kind: Literal["business_hours", "after_hours", "holiday", "always"] = "business_hours"
    target_kind: Literal["ai_employee", "human_team", "queue", "voicemail"] = "ai_employee"
    target_employee_id: UUID | None = None
    target_team: str | None = Field(default=None, max_length=80)
    overflow_rule: str | None = Field(default=None, max_length=80)
    priority: int = Field(default=100, ge=1, le=9999)


class TransferCreateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    call_id: UUID | None = None
    mode: Literal["warm", "cold"] = "warm"
    target_team: str = Field(default="reception", max_length=100)
    reason: str = Field(default="", max_length=300)
    context_summary: str = Field(default="", max_length=2000)


class TransferTransitionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target_state: Literal[
        "REQUESTED", "VALIDATING", "QUEUED", "RINGING", "ACCEPTED",
        "BRIDGING", "CONNECTED", "FAILED", "CANCELLED", "FALLBACK", "COMPLETED"
    ]
    bridge_verified: StrictBool = False


class CapacityReserveInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scope_key: str = Field(min_length=2, max_length=120)
    call_ref: str = Field(min_length=2, max_length=120)
    max_concurrent: int = Field(ge=1, le=1000)
    ttl_seconds: int = Field(default=300, ge=10, le=7200)


class DispositionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    contact_id: UUID | None = None
    disposition: Literal[
        "connected", "no_answer", "busy", "failed", "interested", "not_interested",
        "followup_requested", "appointment_requested", "appointment_confirmed",
        "wrong_number", "do_not_contact", "human_assistance_requested",
    ]
    notes: str = Field(default="", max_length=1000)


@router.get("/providers")
def list_providers(access: Authorized):
    access.require("workspace.read")
    return {"items": PROVIDER_CAPABILITIES, "active_mode": "MOCK"}


@router.get("/routing")
def list_routing_rules(access: Authorized, db: DB):
    access.require("workspace.read")
    rows = db.execute(text("""
        SELECT id, branch_id, phone_number_id, name, language, schedule_kind, target_kind,
               target_employee_id, target_team, overflow_rule, priority, active
        FROM tel_routing_rules WHERE workspace_id=:w AND active=true ORDER BY priority ASC, name
    """), {"w": access.workspace.id}).mappings().all()
    return {"items": [dict(r, id=str(r["id"]), branch_id=str(r["branch_id"]) if r["branch_id"] else None,
                           phone_number_id=str(r["phone_number_id"]) if r["phone_number_id"] else None,
                           target_employee_id=str(r["target_employee_id"]) if r["target_employee_id"] else None) for r in rows]}


@router.post("/routing", status_code=201)
def create_routing_rule(body: RoutingRuleInput, access: Authorized, db: DB):
    access.require("agents.manage")
    if body.branch_id:
        read_branch(db, access, body.branch_id)
    rid = uuid4()
    db.execute(text("""
        INSERT INTO tel_routing_rules(
            workspace_id, id, branch_id, phone_number_id, name, language, schedule_kind,
            target_kind, target_employee_id, target_team, overflow_rule, priority
        ) VALUES (:w, :i, :b, :p, :n, :l, :sk, :tk, :te, :tt, :ov, :pr)
    """), {
        "w": access.workspace.id, "i": rid, "b": body.branch_id, "p": body.phone_number_id,
        "n": body.name, "l": body.language, "sk": body.schedule_kind, "tk": body.target_kind,
        "te": body.target_employee_id, "tt": body.target_team, "ov": body.overflow_rule, "pr": body.priority,
    })
    return {"id": str(rid), "name": body.name}


@router.get("/live")
def live_operations(access: Authorized, db: DB):
    access.require("calls.read")
    wid = access.workspace.id
    # Expire stale leases automatically before reporting utilisation
    db.execute(text("""
        UPDATE tel_capacity_leases SET status='expired', released_at=now()
        WHERE workspace_id=:w AND status='active' AND lease_expires_at <= now()
    """), {"w": wid})
    active_calls = db.execute(text("""
        SELECT id, direction, status, provider, requested_at, employee_id, branch_id
        FROM telephony_call_attempts
        WHERE workspace_id=:w AND status IN ('requested','queued','ringing','answered','media_connected')
        ORDER BY requested_at DESC LIMIT 50
    """), {"w": wid}).mappings().all()
    leases = db.execute(text("""
        SELECT scope_key, count(*) AS used FROM tel_capacity_leases
        WHERE workspace_id=:w AND status='active' GROUP BY scope_key
    """), {"w": wid}).mappings().all()
    transfers = db.execute(text("""
        SELECT id, call_id, mode, state, target_team, bridge_verified, is_simulated, updated_at
        FROM tel_call_transfers WHERE workspace_id=:w AND state NOT IN ('COMPLETED','FAILED','CANCELLED')
        ORDER BY updated_at DESC LIMIT 30
    """), {"w": wid}).mappings().all()
    return {
        "active_calls": [dict(r, id=str(r["id"]), employee_id=str(r["employee_id"]),
                              branch_id=str(r["branch_id"]) if r["branch_id"] else None,
                              is_simulated=(r["provider"] == "mock")) for r in active_calls],
        "capacity_usage": [dict(r) for r in leases],
        "active_transfers": [dict(r, id=str(r["id"]), call_id=str(r["call_id"]) if r["call_id"] else None) for r in transfers],
        "provider_mode": "MOCK",
    }


@router.post("/transfers", status_code=201)
def create_transfer(body: TransferCreateInput, access: Authorized, db: DB):
    access.require("calls.manage")
    tid = uuid4()
    db.execute(text("""
        INSERT INTO tel_call_transfers(workspace_id, id, call_id, mode, state, target_team, reason, context_summary, bridge_verified, is_simulated)
        VALUES (:w, :i, :cid, :m, 'REQUESTED', :tt, :r, :cs, false, true)
    """), {"w": access.workspace.id, "i": tid, "cid": body.call_id, "m": body.mode,
           "tt": body.target_team, "r": body.reason, "cs": body.context_summary})
    return {"id": str(tid), "state": "REQUESTED", "bridge_verified": False, "is_simulated": True}


@router.post("/transfers/{transfer_id}/transition")
def transition_transfer(transfer_id: UUID, body: TransferTransitionInput, access: Authorized, db: DB):
    access.require("calls.manage")
    wid = access.workspace.id
    tr = db.execute(text("SELECT state FROM tel_call_transfers WHERE workspace_id=:w AND id=:i FOR UPDATE"),
                    {"w": wid, "i": transfer_id}).mappings().first()
    if not tr:
        raise HTTPException(404, "Transfer not found.")
    allowed = TRANSFER_TRANSITIONS.get(tr["state"], set())
    if body.target_state not in allowed:
        raise HTTPException(409, f"Invalid transfer transition: {tr['state']} -> {body.target_state}")
    if body.target_state == "CONNECTED" and not body.bridge_verified:
        raise HTTPException(409, "Cannot report CONNECTED without verified bridge event.")
    db.execute(text("""
        UPDATE tel_call_transfers SET state=:st, bridge_verified=(bridge_verified OR :bv), updated_at=now()
        WHERE workspace_id=:w AND id=:i
    """), {"w": wid, "i": transfer_id, "st": body.target_state, "bv": body.bridge_verified})
    return {"id": str(transfer_id), "from": tr["state"], "state": body.target_state, "bridge_verified": body.bridge_verified}


@router.post("/capacity/reserve", status_code=201)
def reserve_capacity(body: CapacityReserveInput, access: Authorized, db: DB):
    access.require("calls.manage")
    wid = access.workspace.id
    # Serialize per workspace to prevent oversubscription across concurrent workers
    db.execute(text("SELECT id FROM workspaces WHERE id=:w FOR UPDATE"), {"w": wid})
    db.execute(text("""
        UPDATE tel_capacity_leases SET status='expired', released_at=now()
        WHERE workspace_id=:w AND status='active' AND lease_expires_at <= now()
    """), {"w": wid})
    dup = db.execute(text("SELECT id, status FROM tel_capacity_leases WHERE workspace_id=:w AND call_ref=:cr"),
                     {"w": wid, "cr": body.call_ref}).mappings().first()
    if dup:
        return {"duplicate": True, "id": str(dup["id"]), "status": dup["status"]}
    used = int(db.scalar(text("""
        SELECT count(*) FROM tel_capacity_leases WHERE workspace_id=:w AND scope_key=:sk AND status='active'
    """), {"w": wid, "sk": body.scope_key}) or 0)
    if used >= body.max_concurrent:
        raise HTTPException(429, f"Concurrency limit reached ({used}/{body.max_concurrent}).")
    lid = uuid4()
    exp = datetime.now(timezone.utc) + timedelta(seconds=body.ttl_seconds)
    db.execute(text("""
        INSERT INTO tel_capacity_leases(workspace_id, id, scope_key, call_ref, status, lease_expires_at)
        VALUES (:w, :i, :sk, :cr, 'active', :exp)
    """), {"w": wid, "i": lid, "sk": body.scope_key, "cr": body.call_ref, "exp": exp})
    return {"duplicate": False, "id": str(lid), "status": "active", "used": used + 1, "limit": body.max_concurrent}


@router.post("/capacity/{lease_id}/release")
def release_capacity(lease_id: UUID, access: Authorized, db: DB):
    access.require("calls.manage")
    db.execute(text("""
        UPDATE tel_capacity_leases SET status='released', released_at=now()
        WHERE workspace_id=:w AND id=:i AND status='active'
    """), {"w": access.workspace.id, "i": lease_id})
    return {"released": True}


@router.post("/campaigns/{campaign_id}/clone", status_code=201)
def clone_campaign(campaign_id: UUID, access: Authorized, db: DB):
    access.require("campaigns.manage")
    wid = access.workspace.id
    src = db.execute(text("SELECT * FROM outbound_campaigns WHERE workspace_id=:w AND id=:i"),
                     {"w": wid, "i": campaign_id}).mappings().first()
    if not src:
        raise HTTPException(404, "Campaign not found.")
    new_id = uuid4()
    new_name = (src["name"] + " (Copy)")[:150]
    db.execute(text("""
        INSERT INTO outbound_campaigns(
            workspace_id, id, branch_id, phone_number_id, employee_id, employee_version_id,
            name, purpose, state, timezone, calling_hours, max_daily_attempts,
            max_concurrent_calls, max_attempts, retry_delay_seconds, call_limit, segment, created_by
        ) VALUES (
            :w, :i, :b, :pn, :emp, :ev,
            :n, :pur, 'draft', :tz, CAST(:ch AS jsonb), :mda,
            :mcc, :ma, :rds, :cl, CAST(:seg AS jsonb), :cb
        )
    """), {
        "w": wid, "i": new_id, "b": src["branch_id"], "pn": src["phone_number_id"],
        "emp": src["employee_id"], "ev": src["employee_version_id"], "n": new_name,
        "pur": src["purpose"], "tz": src["timezone"], "ch": json.dumps(src["calling_hours"] or {}),
        "mda": src["max_daily_attempts"], "mcc": src["max_concurrent_calls"],
        "ma": src["max_attempts"], "rds": src["retry_delay_seconds"],
        "cl": src["call_limit"], "seg": json.dumps(src["segment"] or {}),
        "cb": access.membership.user_id,
    })
    audit(db, access, "campaign.cloned", target_id=new_id)
    return {"id": str(new_id), "name": new_name, "state": "draft"}


@router.post("/calls/{call_id}/disposition", status_code=201)
def record_disposition(call_id: UUID, body: DispositionInput, access: Authorized, db: DB):
    access.require("calls.manage")
    wid = access.workspace.id
    did = uuid4()
    db.execute(text("""
        INSERT INTO tel_call_dispositions(workspace_id, id, call_id, contact_id, disposition, notes, recorded_by)
        VALUES (:w, :i, :cid, :ct, :d, :n, :u)
    """), {"w": wid, "i": did, "cid": call_id, "ct": body.contact_id,
           "d": body.disposition, "n": body.notes, "u": access.membership.user_id})
    if body.disposition == "do_not_contact" and body.contact_id:
        db.execute(text("""
            INSERT INTO contact_calling_preferences(workspace_id, contact_id, voice_consent, suppressed, consent_source, updated_by)
            VALUES (:w, :c, 'declined', true, 'call_disposition', :u)
            ON CONFLICT (workspace_id, contact_id) DO UPDATE SET
                voice_consent='declined', suppressed=true, consent_source='call_disposition', updated_by=:u, updated_at=now()
        """), {"w": wid, "c": body.contact_id, "u": access.membership.user_id})
        db.execute(text("""
            INSERT INTO comm_suppression_records(workspace_id, id, contact_id, channel, reason, source)
            VALUES (:w, :i, :c, 'voice', 'Disposition: do_not_contact', 'telephony')
        """), {"w": wid, "i": uuid4(), "c": body.contact_id})
    return {"id": str(did), "disposition": body.disposition}
