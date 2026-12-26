"""Authenticated workspace telephony and outbound campaign APIs."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from server.crm_models import Activity, Contact, ContactTag, Lead, SourceReference
from server.crm_service import CRM, public
from server.database import scope
from server.employee_models import Employee, EmployeeVersion
from server.identity import DB, protect_write
from server.models import BranchGrant, Membership, RolePermission, User, Workspace, WorkspaceAudit
from server.telephony import (ProviderUnavailable, TelephonyError, calling_window_allows,
                              get_provider, webhook_digest)
from server.telephony_models import (BusinessPhoneNumber, CampaignRecipient, ContactCallingPreference,
                                     InstantLeadReceipt, OutboundCampaign, TelephonyCallAttempt,
                                     TelephonyCallbackReceipt)
from server.workspaces import Access, Authorized, audit, read_branch

router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}/telephony", dependencies=[Depends(protect_write)])
campaign_router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}/campaigns", dependencies=[Depends(protect_write)])
provider_router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}/telephony/provider")
instant_router = APIRouter(prefix="/api/v1/instant-leads")

E164 = re.compile(r"^\+[1-9][0-9]{7,14}$")
ACTIVE_CALL_STATES = ("requested", "queued", "ringing", "answered", "media_connected")
TERMINAL_CALL_STATES = {"transferred", "completed", "busy", "no_answer", "failed", "cancelled"}


class NumberInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    e164: str = Field(pattern=r"^\+[1-9][0-9]{7,14}$", max_length=16)
    employee_id: UUID
    branch_id: UUID | None = None
    timezone: str = Field(default="UTC", min_length=1, max_length=80)
    calling_hours: dict = Field(default_factory=dict, max_length=7)


class EnabledInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: StrictBool
    inbound_enabled: StrictBool
    outbound_enabled: StrictBool


class CallingPreferenceInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    voice_consent: Literal["granted", "declined", "unknown"]
    suppressed: StrictBool
    consent_source: str = Field(default="", max_length=120)


class OutboundInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    phone_number_id: UUID
    employee_id: UUID
    contact_id: UUID
    branch_id: UUID | None = None
    idempotency_key: str = Field(min_length=8, max_length=100, pattern=r"^[A-Za-z0-9_.:-]+$")


class CampaignInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=150)
    purpose: str = Field(min_length=1, max_length=1000)
    phone_number_id: UUID
    employee_id: UUID
    employee_version_id: UUID
    branch_id: UUID | None = None
    contact_ids: list[UUID] = Field(default_factory=list, max_length=1000)
    tag_ids: list[UUID] = Field(default_factory=list, max_length=100)
    start_at: datetime | None = None
    end_at: datetime | None = None
    timezone: str = Field(default="UTC", max_length=80)
    calling_hours: dict = Field(default_factory=dict, max_length=7)
    max_daily_attempts: int = Field(default=100, ge=1, le=100000)
    max_concurrent_calls: int = Field(default=1, ge=1, le=1000)
    max_attempts: int = Field(default=1, ge=1, le=20)
    retry_delay_seconds: int = Field(default=86400, ge=60, le=2592000)
    call_limit: int = Field(default=100, ge=1, le=1000000)
    instant_lead_enabled: StrictBool = False


class CampaignStateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    state: Literal["ready", "running", "paused", "cancelled"]


def _branch_scope(stmt, access: Access, column):
    if access.membership.role in {"Owner", "Admin"}:
        return stmt
    allowed = select(BranchGrant.branch_id).where(BranchGrant.workspace_id == access.workspace.id,
                                                   BranchGrant.user_id == access.membership.user_id)
    return stmt.where((column.is_(None)) | column.in_(allowed))


def _phone(db, access, number_id):
    row = db.get(BusinessPhoneNumber, (access.workspace.id, number_id))
    if not row:
        raise HTTPException(404, "Business number unavailable.")
    if row.branch_id:
        read_branch(db, access, row.branch_id)
    return row


def _contact(db, access, contact_id, branch_id=None):
    row = CRM(db, access).find(Contact, contact_id)
    if branch_id and row.branch_id not in {None, branch_id}:
        raise HTTPException(404, "Customer record unavailable in this branch.")
    return row


def _published_employee(db, access, employee_id, version_id=None, branch_id=None, *, require_current=True):
    employee = db.scalar(select(Employee).where(Employee.workspace_id == access.workspace.id,
        Employee.id == employee_id, Employee.archived.is_(False), Employee.status == "published"))
    if not employee or not employee.current_version_id:
        raise HTTPException(409, "Selected AI employee is not active and published.")
    if employee.branch_id and employee.branch_id != branch_id:
        raise HTTPException(403, "AI employee is not available for this branch.")
    if branch_id:
        read_branch(db, access, branch_id)
    version = db.get(EmployeeVersion, (access.workspace.id, version_id or employee.current_version_id))
    if not version or version.employee_id != employee.id or (require_current and version.id != employee.current_version_id):
        raise HTTPException(409, "Selected employee version is no longer published.")
    return employee, version


def _eligible_outbound(db, access, number_id, employee_id, contact_id, branch_id):
    phone = _phone(db, access, number_id)
    if not phone.enabled or phone.verification_status != "verified" or not phone.outbound_enabled:
        raise HTTPException(409, "Business number is not verified and enabled for outbound calls.")
    if phone.employee_id != employee_id or phone.branch_id not in {None, branch_id}:
        raise HTTPException(403, "Business number is not mapped to this employee and branch.")
    employee, version = _published_employee(db, access, employee_id, branch_id=branch_id)
    contact = _contact(db, access, contact_id, branch_id)
    if not contact.phone or not E164.fullmatch(contact.phone):
        raise HTTPException(422, "Customer record needs a valid E.164 phone number.")
    preference = db.get(ContactCallingPreference, (access.workspace.id, contact.id))
    if not preference or preference.voice_consent != "granted" or preference.suppressed:
        raise HTTPException(409, "Customer voice consent is missing, declined or suppressed.")
    hours = phone.calling_hours
    if not calling_window_allows(phone.timezone, hours):
        raise HTTPException(409, "Current time is outside the business calling hours.")
    try:
        provider = get_provider()
    except ProviderUnavailable as exc:
        raise HTTPException(503, str(exc)) from None
    return phone, employee, version, contact, provider


def _attempt_json(row, mock: bool | None = None):
    is_mock = (row.provider == "mock") if mock is None else bool(mock)
    return {"id": str(row.id), "workspace_id": str(row.workspace_id),
            "campaign_id": str(row.campaign_id) if row.campaign_id else None,
            "employee_id": str(row.employee_id), "employee_version_id": str(row.employee_version_id),
            "branch_id": str(row.branch_id) if row.branch_id else None,
            "direction": row.direction, "status": row.status, "provider": row.provider,
            "mock_provider": is_mock, "requested_at": row.requested_at, "answered_at": row.answered_at,
            "media_connected_at": row.media_connected_at, "ended_at": row.ended_at,
            "error_category": row.error_category}


@router.get("/numbers")
def list_numbers(access: Authorized, db: DB):
    access.require("telephony.manage")
    stmt = _branch_scope(select(BusinessPhoneNumber).where(BusinessPhoneNumber.workspace_id == access.workspace.id),
                         access, BusinessPhoneNumber.branch_id)
    return [{"id": str(row.id), "branch_id": str(row.branch_id) if row.branch_id else None,
             "employee_id": str(row.employee_id), "e164": row.e164, "provider": row.provider,
             "verification_status": row.verification_status, "enabled": row.enabled,
             "inbound_enabled": row.inbound_enabled, "outbound_enabled": row.outbound_enabled,
             "timezone": row.timezone, "calling_hours": row.calling_hours}
            for row in db.scalars(stmt.order_by(BusinessPhoneNumber.e164))]


@router.post("/numbers", status_code=201)
def register_number(body: NumberInput, access: Authorized, db: DB):
    access.require("telephony.manage")
    employee, _ = _published_employee(db, access, body.employee_id, branch_id=body.branch_id)
    if body.calling_hours:
        for day, window in body.calling_hours.items():
            if day not in {"mon", "tue", "wed", "thu", "fri", "sat", "sun"} or not isinstance(window, list) or len(window) != 2:
                raise HTTPException(422, "Calling hours must map weekday names to start/end local times.")
    try:
        from zoneinfo import ZoneInfo
        ZoneInfo(body.timezone)
    except Exception:
        raise HTTPException(422, "Select a valid IANA timezone.") from None
    row = BusinessPhoneNumber(workspace_id=access.workspace.id, branch_id=body.branch_id,
        employee_id=employee.id, provider="unconfigured", e164=body.e164,
        verification_status="unverified", enabled=False, inbound_enabled=False,
        outbound_enabled=False, timezone=body.timezone, calling_hours=body.calling_hours,
        created_by=access.membership.user_id)
    db.add(row)
    try:
        db.flush()
    except IntegrityError:
        raise HTTPException(409, "This number is already registered.") from None
    audit(db, access, "telephony.number.registered_unverified", target_id=row.id, branch_id=row.branch_id)
    return {"id": str(row.id), "e164": row.e164, "verification_status": row.verification_status,
            "enabled": False, "message": "A provider verification is required before routing or dialing."}


@router.patch("/numbers/{number_id}")
def configure_number(number_id: UUID, body: EnabledInput, access: Authorized, db: DB):
    access.require("telephony.manage")
    row = _phone(db, access, number_id)
    if body.enabled and row.verification_status != "verified":
        raise HTTPException(409, "Provider verification is required before enabling this number.")
    if (body.inbound_enabled or body.outbound_enabled) and not body.enabled:
        raise HTTPException(422, "Call directions require the number to be enabled.")
    row.enabled, row.inbound_enabled, row.outbound_enabled = body.enabled, body.inbound_enabled, body.outbound_enabled
    audit(db, access, "telephony.number.routing.updated", target_id=row.id, branch_id=row.branch_id)
    return {"enabled": row.enabled, "inbound_enabled": row.inbound_enabled, "outbound_enabled": row.outbound_enabled}


@router.put("/contacts/{contact_id}/calling-preference")
def update_calling_preference(contact_id: UUID, body: CallingPreferenceInput, access: Authorized, db: DB):
    access.require("calls.manage")
    contact = _contact(db, access, contact_id)
    row = db.get(ContactCallingPreference, (access.workspace.id, contact.id))
    if not row:
        row = ContactCallingPreference(workspace_id=access.workspace.id, contact_id=contact.id,
            updated_by=access.membership.user_id)
        db.add(row)
    row.voice_consent, row.suppressed, row.consent_source = body.voice_consent, body.suppressed, body.consent_source
    row.consent_at = datetime.now(timezone.utc) if body.voice_consent == "granted" else None
    row.updated_by = access.membership.user_id
    audit(db, access, "telephony.contact_preference.updated", target_id=contact.id,
          role=f"consent:{body.voice_consent};suppressed:{body.suppressed}")
    return {"voice_consent": row.voice_consent, "suppressed": row.suppressed, "consent_at": row.consent_at}


@router.get("/contacts/calling-preferences")
def list_calling_preferences(access: Authorized, db: DB):
    access.require("calls.manage")
    stmt = _branch_scope(select(Contact).where(Contact.workspace_id == access.workspace.id),
                         access, Contact.branch_id).order_by(Contact.name, Contact.id).limit(500)
    contacts = list(db.scalars(stmt))
    rows = {row.contact_id: row for row in db.scalars(select(ContactCallingPreference).where(
        ContactCallingPreference.workspace_id == access.workspace.id,
        ContactCallingPreference.contact_id.in_([contact.id for contact in contacts]) if contacts else False))}
    return [{"contact_id": str(contact.id), "name": contact.name, "phone": contact.phone,
             "voice_consent": rows[contact.id].voice_consent if contact.id in rows else "unknown",
             "suppressed": rows[contact.id].suppressed if contact.id in rows else False}
            for contact in contacts]


@router.get("/calls")
def list_telephony_calls(access: Authorized, db: DB):
    access.require("calls.read")
    stmt = _branch_scope(select(TelephonyCallAttempt).where(TelephonyCallAttempt.workspace_id == access.workspace.id),
                         access, TelephonyCallAttempt.branch_id)
    return [_attempt_json(row) for row in db.scalars(stmt.order_by(TelephonyCallAttempt.requested_at.desc()).limit(200))]


@router.post("/calls/outbound", status_code=202)
def request_individual_call(body: OutboundInput, access: Authorized, db: DB):
    access.require("calls.outbound")
    phone, employee, version, contact, provider = _eligible_outbound(
        db, access, body.phone_number_id, body.employee_id, body.contact_id, body.branch_id)
    row = db.scalar(select(TelephonyCallAttempt).where(TelephonyCallAttempt.workspace_id == access.workspace.id,
        TelephonyCallAttempt.idempotency_key == body.idempotency_key))
    if row:
        return _attempt_json(row, provider.mock)
    row = TelephonyCallAttempt(workspace_id=access.workspace.id, branch_id=body.branch_id or phone.branch_id,
        phone_number_id=phone.id, employee_id=employee.id, employee_version_id=version.id, contact_id=contact.id,
        direction="outbound", status="requested", provider=provider.provider_id,
        idempotency_key=body.idempotency_key, requested_by=access.membership.user_id)
    db.add(row)
    db.flush()
    result = provider.request_outbound(idempotency_key=body.idempotency_key, from_e164=phone.e164, to_e164=contact.phone)
    row.provider_call_id, row.status = result.provider_call_id, result.status
    _record_crm_call_activity(db, access, row, contact.id)
    audit(db, access, "telephony.outbound.requested", target_id=row.id, branch_id=row.branch_id,
          role=f"provider:{provider.provider_id};mock:{result.mock}")
    return _attempt_json(row, result.mock)


@router.post("/calls/{call_id}/terminate")
def terminate_call(call_id: UUID, access: Authorized, db: DB):
    access.require("calls.manage")
    row = db.get(TelephonyCallAttempt, (access.workspace.id, call_id))
    if not row:
        raise HTTPException(404, "Call unavailable.")
    if row.branch_id:
        read_branch(db, access, row.branch_id)
    if row.status in TERMINAL_CALL_STATES:
        return _attempt_json(row)
    try:
        provider = get_provider()
    except ProviderUnavailable as exc:
        raise HTTPException(503, str(exc)) from None
    if row.provider_call_id and not provider.terminate(provider_call_id=row.provider_call_id):
        raise HTTPException(502, "Provider did not confirm call termination.")
    row.status, row.ended_at = "cancelled", datetime.now(timezone.utc)
    audit(db, access, "telephony.call.cancelled", target_id=row.id, branch_id=row.branch_id)
    return _attempt_json(row, provider.mock)


def _record_crm_call_activity(db, access, call, contact_id):
    ref = SourceReference(workspace_id=access.workspace.id, branch_id=call.branch_id,
        contact_id=contact_id, kind="telephony", external_id=call.id)
    db.add(ref)
    db.flush()
    db.add(Activity(workspace_id=access.workspace.id, branch_id=call.branch_id, contact_id=contact_id,
        kind="call_reference", actor_id=access.membership.user_id, source_id=ref.id))


@provider_router.post("/inbound")
async def inbound_event(workspace_id: UUID, request: Request, db: DB):
    raw = await request.body()
    try:
        provider = get_provider()
    except ProviderUnavailable as exc:
        raise HTTPException(503, str(exc)) from None
    if not provider.verify_callback(workspace_id, raw, request.headers.get("X-Telephony-Signature", "")):
        raise HTTPException(401, "Provider callback authentication failed.")
    try:
        payload = json.loads(raw)
        event = provider.normalize_inbound(payload)
    except (ValueError, TelephonyError):
        raise HTTPException(422, "Provider event is invalid.") from None
    scope(db, "app.tenant_id", workspace_id)
    phone = db.scalar(select(BusinessPhoneNumber).where(BusinessPhoneNumber.workspace_id == workspace_id,
        BusinessPhoneNumber.e164 == event.called_e164))
    if not phone or not phone.enabled or phone.verification_status != "verified" or not phone.inbound_enabled:
        raise HTTPException(404, "No verified inbound route is available for this number.")
    workspace = db.get(Workspace, workspace_id)
    employee = db.get(Employee, (workspace_id, phone.employee_id))
    version = db.get(EmployeeVersion, (workspace_id, employee.current_version_id)) if employee and employee.current_version_id else None
    if not workspace or not workspace.active or not employee or employee.archived or employee.status != "published" or not version:
        raise HTTPException(409, "Inbound employee routing is not currently available.")
    if employee.branch_id and employee.branch_id != phone.branch_id:
        raise HTTPException(409, "Inbound employee routing is not currently available.")
    existing = db.scalar(select(TelephonyCallbackReceipt).where(
        TelephonyCallbackReceipt.workspace_id == workspace_id, TelephonyCallbackReceipt.provider == provider.provider_id,
        TelephonyCallbackReceipt.event_id == event.event_id))
    if existing:
        call = db.get(TelephonyCallAttempt, (workspace_id, existing.call_id))
        return {"accepted": True, "duplicate": True, "call_id": str(call.id), "status": call.status,
                "media_connected": False}
    prior_call = db.scalar(select(TelephonyCallAttempt).where(
        TelephonyCallAttempt.workspace_id == workspace_id,
        TelephonyCallAttempt.provider == provider.provider_id,
        TelephonyCallAttempt.provider_call_id == event.provider_call_id))
    if prior_call:
        db.add(TelephonyCallbackReceipt(workspace_id=workspace_id, provider=provider.provider_id,
            event_id=event.event_id, call_id=prior_call.id))
        return {"accepted": True, "duplicate": True, "call_id": str(prior_call.id),
                "status": prior_call.status, "media_connected": prior_call.media_connected_at is not None}
    call = TelephonyCallAttempt(workspace_id=workspace_id, branch_id=phone.branch_id, phone_number_id=phone.id,
        employee_id=employee.id, employee_version_id=version.id, direction="inbound", status="ringing",
        provider=provider.provider_id, provider_call_id=event.provider_call_id,
        idempotency_key=f"inbound:{provider.provider_id}:{event.provider_call_id}", requested_by=None)
    db.add(call)
    db.flush()
    db.add(TelephonyCallbackReceipt(workspace_id=workspace_id, provider=provider.provider_id,
        event_id=event.event_id, call_id=call.id))
    db.add(WorkspaceAudit(workspace_id=workspace_id, actor_id=None, event="telephony.inbound.routed",
        target_id=call.id, branch_id=phone.branch_id, role=f"employee:{employee.id};version:{version.id}"))
    # Provider callback has no business-user session. No authenticated employee ticket or AI media bridge exists here.
    return {"accepted": True, "call_id": str(call.id), "employee_id": str(employee.id),
            "employee_version_id": str(version.id), "status": "ringing", "media_connected": False,
            "provider_mock": provider.mock}


@provider_router.post("/callbacks")
async def status_callback(workspace_id: UUID, request: Request, db: DB):
    raw = await request.body()
    try:
        provider = get_provider()
    except ProviderUnavailable as exc:
        raise HTTPException(503, str(exc)) from None
    if not provider.verify_callback(workspace_id, raw, request.headers.get("X-Telephony-Signature", "")):
        raise HTTPException(401, "Provider callback authentication failed.")
    try:
        event = provider.normalize_status(json.loads(raw))
        event_id, provider_call_id, new_status = event.event_id, event.provider_call_id, event.status
    except (ValueError, TelephonyError):
        raise HTTPException(422, "Provider callback payload is invalid.") from None
    allowed = {"queued", "ringing", "answered", "media_connected", "transferred", "completed", "busy", "no_answer", "failed", "cancelled"}
    if new_status not in allowed:
        raise HTTPException(422, "Provider callback status is unsupported.")
    scope(db, "app.tenant_id", workspace_id)
    call = db.scalar(select(TelephonyCallAttempt).where(TelephonyCallAttempt.workspace_id == workspace_id,
        TelephonyCallAttempt.provider == provider.provider_id, TelephonyCallAttempt.provider_call_id == provider_call_id).with_for_update())
    if not call:
        raise HTTPException(404, "Call unavailable.")
    receipt = db.get(TelephonyCallbackReceipt, (workspace_id, provider.provider_id, event_id))
    if receipt:
        return {"accepted": True, "duplicate": True, "status": call.status}
    if call.status in TERMINAL_CALL_STATES:
        raise HTTPException(409, "Call is already in a terminal state.")
    allowed_next = {
        "requested": {"queued", "ringing", "failed", "cancelled", "busy", "no_answer"},
        "queued": {"ringing", "failed", "cancelled", "busy", "no_answer"},
        "ringing": {"answered", "failed", "cancelled", "busy", "no_answer"},
        "answered": {"media_connected", "transferred", "completed", "failed", "cancelled"},
        "media_connected": {"transferred", "completed", "failed", "cancelled"},
    }
    if new_status not in allowed_next.get(call.status, set()):
        raise HTTPException(409, "Provider callback is out of call-lifecycle order.")
    if new_status == "media_connected":
        if not provider.connect_media_stream(provider_call_id=provider_call_id, workspace_id=workspace_id,
                employee_id=call.employee_id, employee_version_id=call.employee_version_id):
            raise HTTPException(409, "Provider media stream is unavailable; the AI call was not connected.")
        call.media_connected_at = datetime.now(timezone.utc)
    elif new_status == "ringing":
        call.ringing_at = call.ringing_at or datetime.now(timezone.utc)
    elif new_status == "answered":
        call.answered_at = call.answered_at or datetime.now(timezone.utc)
    elif new_status in TERMINAL_CALL_STATES:
        call.ended_at = datetime.now(timezone.utc)
    call.status = new_status
    call.outcome = {"provider_status": new_status, "opt_out": event.opted_out,
                    "refused": event.refused, "failure_category": event.failure_category}
    db.add(TelephonyCallbackReceipt(workspace_id=workspace_id, provider=provider.provider_id,
        event_id=event_id, call_id=call.id))
    if (event.opted_out or event.refused) and call.contact_id:
        preference = db.get(ContactCallingPreference, (workspace_id, call.contact_id))
        source = "provider_opt_out" if event.opted_out else "provider_refusal"
        if not preference:
            actor_id = call.requested_by
            if not actor_id and call.campaign_id:
                parent_campaign = db.get(OutboundCampaign, (workspace_id, call.campaign_id))
                actor_id = parent_campaign.created_by if parent_campaign else None
            if not actor_id:
                actor_id = db.scalar(select(Membership.user_id).where(
                    Membership.workspace_id == workspace_id, Membership.active.is_(True)).limit(1))
            if actor_id:
                preference = ContactCallingPreference(
                    workspace_id=workspace_id, contact_id=call.contact_id,
                    voice_consent="declined", suppressed=True, consent_source=source,
                    consent_at=None, updated_by=actor_id,
                )
                db.add(preference)
        else:
            preference.voice_consent = "declined"
            preference.suppressed = True
            preference.consent_source = source
            preference.consent_at = None
        if call.campaign_id:
            recipient = db.get(CampaignRecipient, (workspace_id, call.campaign_id, call.contact_id))
            if recipient:
                recipient.status = "opted_out"
    if call.campaign_id and call.contact_id and new_status in TERMINAL_CALL_STATES:
        campaign = db.get(OutboundCampaign, (workspace_id, call.campaign_id))
        recipient = db.get(CampaignRecipient, (workspace_id, call.campaign_id, call.contact_id))
        if campaign and recipient and recipient.status != "opted_out":
            permanent_failure = event.failure_category in {"invalid_number", "customer_refusal", "opt_out", "consent_revoked"}
            retryable = new_status in {"busy", "no_answer"} or (new_status == "failed" and event.retryable and not permanent_failure)
            if retryable and not (event.opted_out or event.refused) and recipient.attempts < campaign.max_attempts:
                recipient.status = "queued"
                recipient.next_attempt_at = datetime.now(timezone.utc) + timedelta(seconds=campaign.retry_delay_seconds)
            else:
                recipient.status = "completed" if new_status in {"completed", "transferred"} else "failed"
    return {"accepted": True, "duplicate": False, "status": call.status,
            "media_connected": call.media_connected_at is not None}


@campaign_router.get("")
def list_campaigns(access: Authorized, db: DB):
    access.require("campaigns.read")
    stmt = _branch_scope(select(OutboundCampaign).where(OutboundCampaign.workspace_id == access.workspace.id),
                         access, OutboundCampaign.branch_id)
    return [_campaign_public(row, db) for row in db.scalars(stmt.order_by(OutboundCampaign.created_at.desc()).limit(200))]


def _campaign_public(row, db, include_secret=False, secret=None):
    totals = db.execute(select(CampaignRecipient.status, func.count()).where(
        CampaignRecipient.workspace_id == row.workspace_id, CampaignRecipient.campaign_id == row.id)
        .group_by(CampaignRecipient.status)).all()
    return {"id": str(row.id), "name": row.name, "purpose": row.purpose, "state": row.state,
            "branch_id": str(row.branch_id) if row.branch_id else None, "phone_number_id": str(row.phone_number_id),
            "employee_id": str(row.employee_id), "employee_version_id": str(row.employee_version_id),
            "start_at": row.start_at, "end_at": row.end_at, "timezone": row.timezone,
            "max_daily_attempts": row.max_daily_attempts, "max_concurrent_calls": row.max_concurrent_calls,
            "max_attempts": row.max_attempts, "call_limit": row.call_limit,
            "instant_lead_enabled": row.instant_lead_enabled,
            "recipient_counts": {key: count for key, count in totals},
            **({"instant_lead_secret": secret} if include_secret else {})}


@campaign_router.post("", status_code=201)
def create_campaign(body: CampaignInput, access: Authorized, db: DB):
    access.require("campaigns.manage")
    phone = _phone(db, access, body.phone_number_id)
    if not phone.enabled or phone.verification_status != "verified" or not phone.outbound_enabled:
        raise HTTPException(409, "Campaign requires a verified and enabled outbound business number.")
    employee, version = _published_employee(db, access, body.employee_id, body.employee_version_id, body.branch_id)
    if phone.employee_id != employee.id or phone.branch_id not in {None, body.branch_id}:
        raise HTTPException(403, "Phone number, employee and campaign branch do not match.")
    if body.start_at and body.end_at and body.end_at <= body.start_at:
        raise HTTPException(422, "Campaign end must be after its scheduled start.")
    if any(value is not None and (value.tzinfo is None or value.utcoffset() is None)
           for value in (body.start_at, body.end_at)):
        raise HTTPException(422, "Campaign schedule timestamps must include a timezone.")
    try:
        from zoneinfo import ZoneInfo
        ZoneInfo(body.timezone)
    except Exception:
        raise HTTPException(422, "Select a valid IANA timezone.") from None
    contact_stmt = select(Contact).where(Contact.workspace_id == access.workspace.id)
    if body.contact_ids:
        contact_stmt = contact_stmt.where(Contact.id.in_(body.contact_ids))
    elif body.tag_ids:
        contact_stmt = contact_stmt.join(ContactTag, (ContactTag.workspace_id == Contact.workspace_id) &
            (ContactTag.contact_id == Contact.id)).where(ContactTag.tag_id.in_(body.tag_ids))
    else:
        raise HTTPException(422, "Select contacts or at least one workspace tag segment.")
    if body.branch_id:
        contact_stmt = contact_stmt.where(or_(Contact.branch_id.is_(None), Contact.branch_id == body.branch_id))
    contacts = list(db.scalars(contact_stmt.distinct().limit(1001)))
    if not contacts or len(contacts) > 1000 or (body.contact_ids and len(contacts) != len(set(body.contact_ids))):
        raise HTTPException(422, "Campaign contact selection is empty, duplicated or outside the workspace scope.")
    secret = secrets.token_urlsafe(32) if body.instant_lead_enabled else None
    row = OutboundCampaign(workspace_id=access.workspace.id, branch_id=body.branch_id,
        phone_number_id=phone.id, employee_id=employee.id, employee_version_id=version.id,
        name=body.name, purpose=body.purpose, state="draft", start_at=body.start_at, end_at=body.end_at,
        timezone=body.timezone, calling_hours=body.calling_hours, max_daily_attempts=body.max_daily_attempts,
        max_concurrent_calls=body.max_concurrent_calls, max_attempts=body.max_attempts,
        retry_delay_seconds=body.retry_delay_seconds, call_limit=body.call_limit,
        segment={"contact_ids": [str(contact.id) for contact in contacts], "tag_ids": [str(t) for t in body.tag_ids]},
        instant_lead_enabled=body.instant_lead_enabled,
        webhook_secret_digest=webhook_digest(secret) if secret else None, created_by=access.membership.user_id)
    db.add(row)
    db.flush()
    for contact in contacts:
        if contact.branch_id and body.branch_id and contact.branch_id != body.branch_id:
            raise HTTPException(422, "A selected contact is outside the campaign branch.")
        db.add(CampaignRecipient(workspace_id=access.workspace.id, campaign_id=row.id, contact_id=contact.id,
                                 branch_id=contact.branch_id or body.branch_id, status="queued", attempts=0))
    audit(db, access, "campaign.created", target_id=row.id, branch_id=row.branch_id,
          role=f"recipients:{len(contacts)};instant:{body.instant_lead_enabled}")
    return _campaign_public(row, db, include_secret=bool(secret), secret=secret)


@campaign_router.patch("/{campaign_id}/state")
def set_campaign_state(campaign_id: UUID, body: CampaignStateInput, access: Authorized, db: DB):
    access.require("campaigns.manage")
    row = db.get(OutboundCampaign, (access.workspace.id, campaign_id))
    if not row:
        raise HTTPException(404, "Campaign unavailable.")
    if row.branch_id:
        read_branch(db, access, row.branch_id)
    if row.state in {"cancelled", "completed"} and body.state != row.state:
        raise HTTPException(409, "A cancelled or completed campaign cannot be restarted.")
    if body.state in {"ready", "running"}:
        try:
            get_provider()
        except ProviderUnavailable as exc:
            raise HTTPException(503, str(exc)) from None
        _published_employee(db, access, row.employee_id, row.employee_version_id, row.branch_id, require_current=False)
        if row.start_at and row.start_at > datetime.now(timezone.utc):
            row.state = "ready"
        else:
            row.state = body.state
    else:
        row.state = body.state
    audit(db, access, f"campaign.{row.state}", target_id=row.id, branch_id=row.branch_id)
    return _campaign_public(row, db)


@campaign_router.get("/{campaign_id}/analytics")
def campaign_analytics(campaign_id: UUID, access: Authorized, db: DB):
    access.require("campaigns.read")
    row = db.get(OutboundCampaign, (access.workspace.id, campaign_id))
    if not row:
        raise HTTPException(404, "Campaign unavailable.")
    if row.branch_id:
        read_branch(db, access, row.branch_id)
    counts = dict(db.execute(select(TelephonyCallAttempt.status, func.count()).where(
        TelephonyCallAttempt.workspace_id == access.workspace.id,
        TelephonyCallAttempt.campaign_id == campaign_id).group_by(TelephonyCallAttempt.status)).all())
    recipients = dict(db.execute(select(CampaignRecipient.status, func.count()).where(
        CampaignRecipient.workspace_id == access.workspace.id,
        CampaignRecipient.campaign_id == campaign_id).group_by(CampaignRecipient.status)).all())
    eligible = db.scalar(select(func.count()).select_from(CampaignRecipient).join(ContactCallingPreference,
        (ContactCallingPreference.workspace_id == CampaignRecipient.workspace_id) &
        (ContactCallingPreference.contact_id == CampaignRecipient.contact_id)).where(
            CampaignRecipient.workspace_id == access.workspace.id, CampaignRecipient.campaign_id == campaign_id,
            ContactCallingPreference.voice_consent == "granted", ContactCallingPreference.suppressed.is_(False))) or 0
    connected = db.scalar(select(func.count()).select_from(TelephonyCallAttempt).where(
        TelephonyCallAttempt.workspace_id == access.workspace.id,
        TelephonyCallAttempt.campaign_id == campaign_id,
        TelephonyCallAttempt.media_connected_at.is_not(None))) or 0
    attempted = sum(counts.get(s, 0) for s in ("ringing", "answered", "media_connected", "transferred", "completed", "busy", "no_answer", "failed", "cancelled"))
    return {"contacts_eligible": eligible, "recipients": recipients,
            "calls": counts, "queued": counts.get("requested", 0) + counts.get("queued", 0),
            "attempted": attempted,
            "connected": connected, "no_answer": counts.get("no_answer", 0),
            "busy": counts.get("busy", 0), "failed": counts.get("failed", 0),
            "opted_out": recipients.get("opted_out", 0),
            "connected_duration_seconds": db.scalar(select(func.coalesce(func.sum(
                func.extract("epoch", TelephonyCallAttempt.ended_at - TelephonyCallAttempt.media_connected_at)), 0)).where(
                    TelephonyCallAttempt.workspace_id == access.workspace.id,
                    TelephonyCallAttempt.campaign_id == campaign_id,
                    TelephonyCallAttempt.media_connected_at.is_not(None), TelephonyCallAttempt.ended_at.is_not(None))),
            "appointments_confirmed": None, "usage_estimate": None}


@campaign_router.post("/{campaign_id}/process-next")
def process_campaign_next(campaign_id: UUID, access: Authorized, db: DB):
    """Run one durable SKIP LOCKED campaign claim with the configured provider adapter."""
    access.require("campaigns.execute")
    campaign = db.scalar(select(OutboundCampaign).where(OutboundCampaign.workspace_id == access.workspace.id,
        OutboundCampaign.id == campaign_id).with_for_update())
    if not campaign:
        raise HTTPException(404, "Campaign unavailable.")
    if campaign.state not in {"ready", "running"}:
        raise HTTPException(409, "Campaign must be ready or running before processing.")
    now = datetime.now(timezone.utc)
    if campaign.end_at and campaign.end_at <= now:
        campaign.state = "completed"
        return {"processed": False, "state": campaign.state}
    if campaign.start_at and campaign.start_at > now:
        campaign.state = "ready"
        return {"processed": False, "state": campaign.state, "reason": "scheduled_start_pending"}
    hours = campaign.calling_hours
    phone = _phone(db, access, campaign.phone_number_id)
    if (not phone.enabled or phone.verification_status != "verified" or not phone.outbound_enabled
            or phone.employee_id != campaign.employee_id or phone.branch_id not in {None, campaign.branch_id}):
        campaign.state = "paused"
        audit(db, access, "campaign.number.unavailable.paused", target_id=campaign.id, branch_id=campaign.branch_id)
        return {"processed": False, "state": campaign.state, "reason": "verified_outbound_number_unavailable"}
    if not calling_window_allows(campaign.timezone, hours or phone.calling_hours):
        return {"processed": False, "state": campaign.state, "reason": "outside_calling_hours"}
    active = db.scalar(select(func.count()).select_from(TelephonyCallAttempt).where(
        TelephonyCallAttempt.workspace_id == access.workspace.id,
        TelephonyCallAttempt.campaign_id == campaign.id,
        TelephonyCallAttempt.status.in_(ACTIVE_CALL_STATES))) or 0
    if active >= campaign.max_concurrent_calls:
        return {"processed": False, "state": campaign.state, "reason": "concurrency_limit"}
    daily = db.scalar(select(func.count()).select_from(TelephonyCallAttempt).where(
        TelephonyCallAttempt.workspace_id == access.workspace.id,
        TelephonyCallAttempt.campaign_id == campaign.id,
        TelephonyCallAttempt.requested_at >= now - timedelta(hours=24))) or 0
    total = db.scalar(select(func.count()).select_from(TelephonyCallAttempt).where(
        TelephonyCallAttempt.workspace_id == access.workspace.id,
        TelephonyCallAttempt.campaign_id == campaign.id)) or 0
    if daily >= campaign.max_daily_attempts or total >= campaign.call_limit:
        campaign.state = "paused"
        audit(db, access, "campaign.limit.paused", target_id=campaign.id, branch_id=campaign.branch_id)
        return {"processed": False, "state": campaign.state, "reason": "campaign_limit"}
    recipient = db.scalar(select(CampaignRecipient).where(
        CampaignRecipient.workspace_id == access.workspace.id, CampaignRecipient.campaign_id == campaign.id,
        CampaignRecipient.status == "queued",
        or_(CampaignRecipient.next_attempt_at.is_(None), CampaignRecipient.next_attempt_at <= now))
        .order_by(CampaignRecipient.next_attempt_at, CampaignRecipient.contact_id).with_for_update(skip_locked=True).limit(1))
    if not recipient:
        pending = db.scalar(select(func.count()).select_from(CampaignRecipient).where(
            CampaignRecipient.workspace_id == access.workspace.id, CampaignRecipient.campaign_id == campaign.id,
            CampaignRecipient.status.in_(["queued", "claimed"]))) or 0
        active_calls = db.scalar(select(func.count()).select_from(TelephonyCallAttempt).where(
            TelephonyCallAttempt.workspace_id == access.workspace.id,
            TelephonyCallAttempt.campaign_id == campaign.id,
            TelephonyCallAttempt.status.in_(ACTIVE_CALL_STATES))) or 0
        if not pending and not active_calls:
            campaign.state = "completed"
        return {"processed": False, "state": campaign.state,
                "reason": "active_calls" if active_calls else "no_eligible_recipient"}
    contact = _contact(db, access, recipient.contact_id, campaign.branch_id)
    preference = db.get(ContactCallingPreference, (access.workspace.id, contact.id))
    if not contact.phone or not E164.fullmatch(contact.phone) or not preference or preference.voice_consent != "granted" or preference.suppressed:
        recipient.status = "opted_out" if preference and (preference.suppressed or preference.voice_consent == "declined") else "failed"
        return {"processed": True, "contact_id": str(contact.id), "status": recipient.status,
                "reason": "consent_suppressed_or_invalid_number"}
    employee, version = _published_employee(db, access, campaign.employee_id, campaign.employee_version_id,
                                             campaign.branch_id, require_current=False)
    provider = get_provider()
    recipient.status = "claimed"
    recipient.claim_token = uuid4()
    recipient.claimed_until = now + timedelta(minutes=2)
    recipient.attempts += 1
    recipient.last_attempt_at = now
    idempotency_key = f"campaign:{campaign.id}:{contact.id}:{recipient.attempts}"
    call = TelephonyCallAttempt(workspace_id=access.workspace.id, branch_id=campaign.branch_id or contact.branch_id,
        phone_number_id=phone.id, employee_id=employee.id, employee_version_id=version.id,
        contact_id=contact.id, campaign_id=campaign.id, direction="outbound", status="requested",
        provider=provider.provider_id, idempotency_key=idempotency_key, requested_by=access.membership.user_id)
    db.add(call)
    db.flush()
    result = provider.request_outbound(idempotency_key=idempotency_key, from_e164=phone.e164, to_e164=contact.phone)
    call.provider_call_id, call.status = result.provider_call_id, result.status
    recipient.last_call_id, recipient.status = call.id, "attempted"
    recipient.claimed_until, recipient.claim_token = None, None
    _record_crm_call_activity(db, access, call, contact.id)
    audit(db, access, "campaign.call.requested", target_id=call.id, branch_id=call.branch_id,
          role=f"campaign:{campaign.id};mock:{result.mock}")
    return {"processed": True, "call": _attempt_json(call, result.mock), "recipient_status": recipient.status}


def _verify_instant_secret(campaign, provided):
    if not campaign.webhook_secret_digest or not provided:
        return False
    return hmac.compare_digest(campaign.webhook_secret_digest, hashlib.sha256(provided.encode()).hexdigest())


@instant_router.post("/{workspace_id}/{campaign_id}", status_code=202)
def instant_lead(workspace_id: UUID, campaign_id: UUID, body: dict, request: Request, db: DB):
    """Tenant-scoped HMAC-like bearer endpoint; secret is stored only as a digest."""
    if len(json.dumps(body, separators=(",", ":"), ensure_ascii=False).encode()) > 12000:
        raise HTTPException(413, "Lead payload exceeds the allowed size.")
    if body.keys() - {"name", "phone", "email", "branch_id", "calling_consent"}:
        raise HTTPException(422, "Lead payload contains unsupported fields.")
    secret = request.headers.get("X-Instant-Lead-Secret", "")
    idempotency = request.headers.get("Idempotency-Key", "")
    if not 8 <= len(idempotency) <= 120:
        raise HTTPException(400, "A valid idempotency key is required.")
    scope(db, "app.tenant_id", workspace_id)
    campaign = db.get(OutboundCampaign, (workspace_id, campaign_id))
    if not campaign or not campaign.instant_lead_enabled or campaign.state not in {"ready", "running"} or not _verify_instant_secret(campaign, secret):
        raise HTTPException(401, "Instant lead endpoint is unavailable.")
    receipt = db.get(InstantLeadReceipt, (workspace_id, campaign_id, idempotency))
    if receipt:
        return {"accepted": True, "duplicate": True, "lead_id": str(receipt.lead_id),
                "campaign_queued": campaign.state == "running", "call_connected": False}
    name, phone_number = body.get("name"), body.get("phone")
    email = body.get("email")
    if not isinstance(name, str) or not name.strip() or len(name) > 150 or not isinstance(phone_number, str) or not E164.fullmatch(phone_number):
        raise HTTPException(422, "Lead name and E.164 phone are required.")
    if email is not None and (not isinstance(email, str) or len(email) > 320):
        raise HTTPException(422, "Lead email is invalid.")
    if body.get("calling_consent") is not True:
        raise HTTPException(409, "Explicit voice-call consent is required for instant lead calling.")
    contact = db.scalar(select(Contact).where(Contact.workspace_id == workspace_id,
        or_(Contact.phone == phone_number, Contact.email == email.casefold() if email else False)).with_for_update())
    if not contact:
        contact = Contact(workspace_id=workspace_id, name=name.strip(), phone=phone_number,
                          email=email.casefold() if email else None, branch_id=campaign.branch_id, custom={})
        db.add(contact)
        db.flush()
    else:
        if contact.archived:
            raise HTTPException(409, "Matching contact is archived.")
        if campaign.branch_id and contact.branch_id not in {None, campaign.branch_id}:
            raise HTTPException(404, "Contact unavailable for this campaign branch.")
        if email and not contact.email:
            contact.email = email.casefold()
    pref = db.get(ContactCallingPreference, (workspace_id, contact.id))
    if pref and (pref.suppressed or pref.voice_consent == "declined"):
        raise HTTPException(409, "Contact is suppressed or opted out.")
    if not pref:
        pref = ContactCallingPreference(workspace_id=workspace_id, contact_id=contact.id,
            voice_consent="granted", suppressed=False, consent_source="authenticated_instant_lead_webhook",
            consent_at=datetime.now(timezone.utc), updated_by=campaign.created_by)
        db.add(pref)
    else:
        pref.voice_consent, pref.consent_source, pref.consent_at = "granted", "authenticated_instant_lead_webhook", datetime.now(timezone.utc)
    lead = db.scalar(select(Lead).where(Lead.workspace_id == workspace_id, Lead.contact_id == contact.id,
                                       Lead.status.in_(["new", "qualified"])).with_for_update())
    if not lead:
        lead = Lead(workspace_id=workspace_id, name=name.strip(), contact_id=contact.id,
                    branch_id=campaign.branch_id, source="instant_lead", status="new", priority="normal",
                    assignee_id=None, custom={})
        db.add(lead)
        db.flush()
    existing_recipient = db.get(CampaignRecipient, (workspace_id, campaign.id, contact.id))
    already_in_campaign = existing_recipient is not None
    if existing_recipient:
        if existing_recipient.status == "opted_out":
            raise HTTPException(409, "Contact is suppressed or opted out.")
        recipient_status = existing_recipient.status
    else:
        db.add(CampaignRecipient(workspace_id=workspace_id, campaign_id=campaign.id,
            contact_id=contact.id, branch_id=campaign.branch_id, status="queued"))
        recipient_status = "queued"
    db.add(InstantLeadReceipt(workspace_id=workspace_id, campaign_id=campaign.id,
        idempotency_key=idempotency, contact_id=contact.id, lead_id=lead.id, call_id=None))
    if already_in_campaign:
        call_status = "already_queued" if recipient_status == "queued" else recipient_status
        campaign_queued = campaign.state == "running" and recipient_status == "queued"
    else:
        call_status = "queued" if campaign.state == "running" else "not_queued"
        campaign_queued = campaign.state == "running"
    return {"accepted": True, "duplicate": False, "already_in_campaign": already_in_campaign,
            "recipient_status": recipient_status, "lead_id": str(lead.id),
            "campaign_queued": campaign_queued, "call_connected": False,
            "call_status": call_status}


def bind_media_stream(db, access: Access, call_id: UUID, provider):
    access.require("calls.manage")
    row = db.get(TelephonyCallAttempt, (access.workspace.id, call_id))
    if not row:
        raise HTTPException(404, "Call unavailable.")
    if row.status != "answered" or not row.provider_call_id:
        raise HTTPException(409, "Call is not answered by the provider.")
    if not provider.connect_media_stream(provider_call_id=row.provider_call_id,
            workspace_id=access.workspace.id, employee_id=row.employee_id,
            employee_version_id=row.employee_version_id):
        raise HTTPException(409, "Provider media stream is unavailable; the AI call was not connected.")
    row.status, row.media_connected_at = "media_connected", datetime.now(timezone.utc)
    return row


def run_campaign_once(engine, workspace_id: UUID, user_id: UUID, campaign_id: UUID):
    """Worker entry point: one explicitly scoped tenant/user transaction, never an RLS bypass."""
    from server.models import Workspace
    with Session(engine, expire_on_commit=False) as db:
        with db.begin():
            scope(db, "app.user_id", user_id)
            user = db.get(User, user_id)
            membership = db.get(Membership, (workspace_id, user_id))
            if not user or not user.active or not membership or not membership.active:
                raise HTTPException(403, "Campaign worker identity is not an active workspace member.")
            scope(db, "app.tenant_id", workspace_id)
            workspace = db.get(Workspace, workspace_id)
            if not workspace or not workspace.active:
                raise HTTPException(403, "Campaign worker workspace is unavailable.")
            permissions = frozenset(db.scalars(select(RolePermission.permission).where(RolePermission.role == membership.role)))
            access = Access(workspace, membership, permissions)
            access.require("campaigns.execute")
            return process_campaign_next(campaign_id, access, db)
