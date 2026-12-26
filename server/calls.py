"""Tenant-scoped employee call, consent, approval and retention APIs."""

from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, StrictBool
from sqlalchemy import or_, select

from server.crm_models import Contact
from server.crm_service import CRM
from server.database import scope
from server.employee_models import (
    EmployeeCallActionApproval, EmployeeCallConsent, EmployeeCallHandoff, EmployeeCallRecord,
)
from server.identity import DB, protect_write
from server.models import BranchGrant, WorkspaceAudit
from server.workspaces import Authorized, audit, read_branch

ROOT = Path(__file__).resolve().parents[1]
STORAGE_ROOT = ROOT / "data" / "employee-calls"
router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}/calls", dependencies=[Depends(protect_write)])


class CallSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    recording_enabled: StrictBool
    transcript_enabled: StrictBool
    retention_days: int


class IdentityUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    customer_id: UUID
    method: Literal["in_person", "document", "existing_account", "other"]


class ConsentUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["crm_access", "recording"]
    status: Literal["granted", "declined"]
    purpose_disclosed: StrictBool


class ActionConfirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    customer_confirmed: StrictBool


class HandoffTransition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["queued", "assigned", "connected", "declined", "timed_out", "failed"]
    next_step: str = ""


def call_or_404(db, access, call_id):
    row = db.get(EmployeeCallRecord, (access.workspace.id, call_id))
    if not row:
        raise HTTPException(404, "Call record unavailable.")
    if row.branch_id:
        read_branch(db, access, row.branch_id)
    return row


@router.get("")
def list_calls(access: Authorized, db: DB):
    access.require("calls.read")
    stmt = select(EmployeeCallRecord).where(EmployeeCallRecord.workspace_id == access.workspace.id)
    if access.membership.role not in {"Owner", "Admin"}:
        allowed = select(BranchGrant.branch_id).where(BranchGrant.workspace_id == access.workspace.id,
                                                       BranchGrant.user_id == access.membership.user_id)
        stmt = stmt.where((EmployeeCallRecord.branch_id.is_(None)) | EmployeeCallRecord.branch_id.in_(allowed))
    rows = db.scalars(stmt.order_by(EmployeeCallRecord.started_at.desc(), EmployeeCallRecord.call_id.desc()).limit(100))
    return [{"call_id": str(row.call_id), "branch_id": str(row.branch_id) if row.branch_id else None,
             "employee_id": str(row.employee_id), "employee_version_id": str(row.employee_version_id),
             "initiated_by": str(row.initiated_by), "direction": row.direction,
             "session_status": row.session_status, "started_at": row.started_at, "connected_at": row.connected_at,
             "ended_at": row.ended_at, "identity_status": row.identity_status,
             "crm_access_consent": row.crm_access_consent, "recording_consent": row.recording_consent,
             "recording_enabled": row.recording_enabled, "transcript_enabled": row.transcript_enabled,
             "error_category": row.error_category,
             "pending_actions": db.scalar(select(EmployeeCallActionApproval.id).where(
                 EmployeeCallActionApproval.workspace_id == access.workspace.id,
                 EmployeeCallActionApproval.call_id == row.call_id,
                 EmployeeCallActionApproval.status == "pending").limit(1)) is not None}
            for row in rows]


@router.get("/customers")
def call_customer_options(access: Authorized, db: DB, branch_id: UUID | None = None, q: str = ""):
    access.require("calls.manage")
    access.require("crm.read")
    if branch_id:
        read_branch(db, access, branch_id)
    crm = CRM(db, access)
    stmt = crm.query(Contact).where(Contact.name.ilike(f"%{q[:100]}%"))
    if branch_id:
        stmt = stmt.where(or_(Contact.branch_id.is_(None), Contact.branch_id == branch_id))
    elif access.membership.role not in {"Owner", "Admin"}:
        allowed = select(BranchGrant.branch_id).where(BranchGrant.workspace_id == access.workspace.id,
                                                       BranchGrant.user_id == access.membership.user_id)
        stmt = stmt.where((Contact.branch_id.is_(None)) | Contact.branch_id.in_(allowed))
    return [{"id": str(row.id), "name": row.name, "branch_id": str(row.branch_id) if row.branch_id else None}
            for row in db.scalars(stmt.order_by(Contact.name, Contact.id).limit(100))]


@router.get("/settings")
def read_call_settings(access: Authorized):
    access.require("calls.manage")
    return {"recording_enabled": access.workspace.call_recording_enabled,
            "transcript_enabled": access.workspace.call_transcript_enabled,
            "retention_days": access.workspace.call_retention_days}


@router.patch("/settings")
def update_call_settings(body: CallSettings, access: Authorized, db: DB):
    access.require("calls.manage")
    if not 1 <= body.retention_days <= 3650:
        raise HTTPException(422, "Retention must be between 1 and 3650 days.")
    if body.transcript_enabled and not body.recording_enabled:
        raise HTTPException(422, "Transcript retention requires recording policy to be enabled.")
    access.workspace.call_recording_enabled = body.recording_enabled
    access.workspace.call_transcript_enabled = body.transcript_enabled
    access.workspace.call_retention_days = body.retention_days
    audit(db, access, "calls.settings.updated", role=f"retention:{body.retention_days}")
    return read_call_settings(access)


@router.put("/{call_id}/identity")
def verify_call_customer(call_id: UUID, body: IdentityUpdate, access: Authorized, db: DB):
    access.require("calls.manage")
    access.require("crm.read")
    call = call_or_404(db, access, call_id)
    if call.session_status not in {"admitted", "connecting", "connected"}:
        raise HTTPException(409, "Customer identity can only change during an active call.")
    contact = CRM(db, access).find(Contact, body.customer_id)
    if call.branch_id and contact.branch_id not in {None, call.branch_id}:
        raise HTTPException(404, "Customer record unavailable in this branch.")
    changed = call.customer_id != contact.id
    call.customer_id = contact.id
    call.identity_status = "verified"
    call.identity_method = body.method
    if changed:
        call.crm_access_consent = "pending"
    db.add(EmployeeCallConsent(workspace_id=access.workspace.id, call_id=call.call_id,
        actor_id=access.membership.user_id, kind="identity", status="verified",
        verification_method=body.method, purpose_disclosed=call.purpose_disclosed_at is not None))
    audit(db, access, "call.customer.verified", target_id=call.employee_id, branch_id=call.branch_id,
          role=f"method:{body.method}")
    return {"identity_status": call.identity_status, "crm_access_consent": call.crm_access_consent}


@router.post("/{call_id}/consent")
def set_call_consent(call_id: UUID, body: ConsentUpdate, access: Authorized, db: DB):
    access.require("calls.manage")
    call = call_or_404(db, access, call_id)
    allowed_statuses = {"admitted", "connecting", "connected"} if body.kind == "crm_access" else {"admitted"}
    if call.session_status not in allowed_statuses:
        raise HTTPException(409, "Recording consent must be attested before the call connects." if body.kind == "recording"
                            else "CRM access consent cannot change after the call ends.")
    if body.status == "granted" and not body.purpose_disclosed:
        raise HTTPException(422, "Disclose the call purpose before granting consent.")
    if body.kind == "crm_access" and body.status == "granted" and call.identity_status != "verified":
        raise HTTPException(409, "Verify the caller against a workspace customer record first.")
    if body.kind == "recording" and body.status == "granted" and not access.workspace.call_recording_enabled:
        raise HTTPException(409, "Call recording is disabled by workspace policy.")
    if body.purpose_disclosed and call.purpose_disclosed_at is None:
        call.purpose_disclosed_at = datetime.now(timezone.utc)
        db.add(EmployeeCallConsent(workspace_id=access.workspace.id, call_id=call.call_id,
            actor_id=access.membership.user_id, kind="purpose", status="disclosed", purpose_disclosed=True))
    if body.kind == "crm_access":
        call.crm_access_consent = body.status
    else:
        call.recording_consent = body.status
        call.recording_enabled = body.status == "granted" and access.workspace.call_recording_enabled
        call.transcript_enabled = call.recording_enabled and access.workspace.call_transcript_enabled
    db.add(EmployeeCallConsent(workspace_id=access.workspace.id, call_id=call.call_id,
        actor_id=access.membership.user_id, kind=body.kind, status=body.status,
        verification_method=call.identity_method, purpose_disclosed=body.purpose_disclosed))
    audit(db, access, f"call.consent.{body.kind}.{body.status}", target_id=call.employee_id,
          branch_id=call.branch_id)
    return {"kind": body.kind, "status": body.status,
            "recording_enabled": call.recording_enabled, "transcript_enabled": call.transcript_enabled}


@router.get("/{call_id}/actions")
def pending_call_actions(call_id: UUID, access: Authorized, db: DB):
    access.require("calls.manage")
    call_or_404(db, access, call_id)
    rows = db.scalars(select(EmployeeCallActionApproval).where(
        EmployeeCallActionApproval.workspace_id == access.workspace.id,
        EmployeeCallActionApproval.call_id == call_id,
        EmployeeCallActionApproval.status == "pending",
        EmployeeCallActionApproval.expires_at > datetime.now(timezone.utc),
    ).order_by(EmployeeCallActionApproval.created_at))
    return [{"id": str(row.id), "tool_id": row.tool_id, "arguments": row.arguments,
             "expires_at": row.expires_at} for row in rows]


@router.post("/{call_id}/actions/{approval_id}/confirm")
def confirm_call_action(call_id: UUID, approval_id: UUID, body: ActionConfirmation,
                        access: Authorized, db: DB):
    access.require("calls.manage")
    call = call_or_404(db, access, call_id)
    if call.session_status != "connected" or call.identity_status != "verified" or call.crm_access_consent != "granted":
        raise HTTPException(409, "Verify the caller and obtain CRM access consent before confirming a write.")
    row = db.scalar(select(EmployeeCallActionApproval).where(
        EmployeeCallActionApproval.workspace_id == access.workspace.id,
        EmployeeCallActionApproval.call_id == call_id,
        EmployeeCallActionApproval.id == approval_id,
    ).with_for_update())
    if not row or row.status != "pending" or row.expires_at <= datetime.now(timezone.utc):
        raise HTTPException(409, "Write confirmation is expired or unavailable.")
    row.status = "authorized" if body.customer_confirmed else "denied"
    row.authorized_by = access.membership.user_id
    row.authorized_at = datetime.now(timezone.utc)
    audit(db, access, f"call.write_confirmation.{row.status}", target_id=call.employee_id,
          branch_id=call.branch_id, role=row.tool_id)
    return {"status": row.status}


@router.get("/{call_id}/transcript")
def read_transcript(call_id: UUID, access: Authorized, db: DB):
    access.require("calls.read")
    call = call_or_404(db, access, call_id)
    if call.content_deleted_at or not call.transcript_enabled or call.recording_consent != "granted":
        raise HTTPException(404, "Transcript unavailable.")
    if call.retention_expires_at and call.retention_expires_at <= datetime.now(timezone.utc):
        raise HTTPException(410, "Transcript retention expired.")
    audit(db, access, "call.transcript.read", target_id=call.employee_id, branch_id=call.branch_id)
    return {"call_id": str(call.call_id), "transcript": call.transcript or []}


@router.get("/{call_id}/recording")
def read_recording(call_id: UUID, access: Authorized, db: DB):
    access.require("recordings.access")
    call = call_or_404(db, access, call_id)
    if call.content_deleted_at or not call.recording_ref or not call.recording_enabled or call.recording_consent != "granted":
        raise HTTPException(404, "Recording unavailable.")
    if call.retention_expires_at and call.retention_expires_at <= datetime.now(timezone.utc):
        raise HTTPException(410, "Recording retention expired.")
    path = (STORAGE_ROOT / call.recording_ref).resolve()
    try:
        path.relative_to(STORAGE_ROOT.resolve())
    except ValueError:
        raise HTTPException(404, "Recording unavailable.") from None
    if not path.is_file():
        raise HTTPException(404, "Recording unavailable.")
    audit(db, access, "call.recording.read", target_id=call.employee_id, branch_id=call.branch_id)
    wav = path.suffix.lower() == ".wav"
    return FileResponse(path, media_type="audio/wav" if wav else "audio/mpeg",
                        filename=f"call-{call.call_id}{path.suffix.lower()}",
                        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


@router.post("/retention/run")
def cleanup_expired_calls(access: Authorized, db: DB):
    access.require("calls.manage")
    rows = list(db.scalars(select(EmployeeCallRecord).where(
        EmployeeCallRecord.workspace_id == access.workspace.id,
        EmployeeCallRecord.retention_expires_at <= datetime.now(timezone.utc),
        EmployeeCallRecord.content_deleted_at.is_(None),
    ).with_for_update()))
    removed = 0
    failed = 0
    for call in rows:
        if call.recording_ref:
            path = (STORAGE_ROOT / call.recording_ref).resolve()
            try:
                path.relative_to(STORAGE_ROOT.resolve())
                path.unlink(missing_ok=True)
            except (ValueError, OSError):
                failed += 1
                continue
        call.recording_ref = None
        call.transcript = None
        call.content_deleted_at = datetime.now(timezone.utc)
        removed += 1
    audit(db, access, "call.retention.cleaned", role=f"records:{removed},failed:{failed}")
    return {"records_cleaned": removed, "records_failed": failed}


@router.get("/{call_id}/handoff")
def read_handoff(call_id: UUID, access: Authorized, db: DB):
    access.require("calls.read")
    call_or_404(db, access, call_id)
    row = db.scalar(select(EmployeeCallHandoff).where(
        EmployeeCallHandoff.workspace_id == access.workspace.id,
        EmployeeCallHandoff.call_id == call_id))
    if not row:
        raise HTTPException(404, "Handoff unavailable.")
    return {"status": row.status, "next_step": row.next_step, "requested_at": row.requested_at,
            "updated_at": row.updated_at}


@router.patch("/{call_id}/handoff")
def transition_handoff(call_id: UUID, body: HandoffTransition, access: Authorized, db: DB):
    access.require("calls.manage")
    call = call_or_404(db, access, call_id)
    row = db.scalar(select(EmployeeCallHandoff).where(
        EmployeeCallHandoff.workspace_id == access.workspace.id,
        EmployeeCallHandoff.call_id == call_id).with_for_update())
    if not row:
        raise HTTPException(404, "Handoff unavailable.")
    if body.status == "connected":
        raise HTTPException(409, "No handoff provider is configured; connection cannot be marked complete.")
    if row.status == "connected":
        raise HTTPException(409, "Connected handoff state is provider-owned and immutable here.")
    row.status = body.status
    row.next_step = body.next_step[:500]
    audit(db, access, f"call.handoff.{body.status}", target_id=call.employee_id, branch_id=call.branch_id)
    return {"status": row.status, "next_step": row.next_step}
