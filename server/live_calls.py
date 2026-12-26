"""PostgreSQL-backed, atomically consumed admission for employee calls."""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import select, update

from server.ai_employees import EmployeeConfig, find_employee
from server.employee_models import (
    Employee, EmployeeCallConsent, EmployeeCallRecord, EmployeeCallTicket, EmployeeKnowledge,
    EmployeeVersion, KnowledgeSource,
)
from server.models import BranchGrant, LoginSession, Membership, User, Workspace
from server.workspaces import Access, read_branch

TICKET_TTL_SECONDS = 60


@dataclass(frozen=True)
class CallTicket:
    user_id: UUID
    session_digest: str
    workspace_id: UUID
    branch_id: UUID | None
    employee_id: UUID
    version_id: UUID
    call_id: str
    direction: str
    config: dict
    recording_enabled: bool
    transcript_enabled: bool


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _published(db, access: Access, employee_id: UUID, branch_id: UUID | None):
    employee = find_employee(db, access, employee_id)
    if employee.archived or employee.status != "published" or not employee.current_version_id:
        raise HTTPException(409, "Selected AI employee is not published and active.")
    if branch_id:
        read_branch(db, access, branch_id)
    if employee.branch_id and employee.branch_id != branch_id:
        raise HTTPException(403, "Selected AI employee is not available for this branch.")
    version = db.scalar(select(EmployeeVersion).where(
        EmployeeVersion.workspace_id == access.workspace.id,
        EmployeeVersion.employee_id == employee.id,
        EmployeeVersion.id == employee.current_version_id,
    ))
    if not version:
        raise HTTPException(409, "Published AI employee version is unavailable.")
    try:
        config = EmployeeConfig.model_validate({k: v for k, v in version.config.items() if k != "knowledge_snapshots"})
    except Exception:
        raise HTTPException(409, "Published AI employee configuration is invalid.") from None
    if config.voice_provider != "gemini_live" or not config.voice_id:
        raise HTTPException(409, "Published employee has no supported voice configuration.")
    snapshots = version.config.get("knowledge_snapshots", [])
    pinned_ids = {UUID(item["id"]) for item in snapshots}
    assigned = set(db.scalars(select(EmployeeKnowledge.source_id).where(
        EmployeeKnowledge.workspace_id == access.workspace.id,
        EmployeeKnowledge.employee_id == employee.id,
    )))
    sources = list(db.scalars(select(KnowledgeSource).where(
        KnowledgeSource.workspace_id == access.workspace.id,
        KnowledgeSource.id.in_(pinned_ids) if pinned_ids else False,
        KnowledgeSource.enabled, KnowledgeSource.processing_state == "ready",
    ))) if pinned_ids else []
    if pinned_ids != assigned or len(sources) != len(pinned_ids):
        raise HTTPException(409, "Published knowledge assignment or availability changed; publish a new employee version.")
    for source in sources:
        if source.branch_id and source.branch_id != branch_id:
            raise HTTPException(403, "Published knowledge is outside the call branch.")
        if access.membership.role not in {"Owner", "Admin"} and source.branch_id:
            if not db.get(BranchGrant, (access.workspace.id, access.membership.user_id, source.branch_id)):
                raise HTTPException(403, "Published knowledge is outside your branch access.")
    return employee, version, config, snapshots


def issue_call_ticket(db, access: Access, employee_id: UUID, branch_id: UUID | None, direction: str,
                      session_digest: str, model_id: str, *, customer_id: UUID | None = None,
                      identity_method: str | None = None, purpose_disclosed: bool = False,
                      crm_access_consent: str = "pending", recording_consent: str = "pending"):
    access.require("calls.manage")
    if direction not in {"inbound", "outbound"}:
        raise HTTPException(422, "Call direction must be inbound or outbound.")
    if crm_access_consent not in {"pending", "granted", "declined"} or recording_consent not in {"pending", "granted", "declined"}:
        raise HTTPException(422, "Consent state is invalid.")
    if customer_id and identity_method not in {"in_person", "document", "existing_account", "other"}:
        raise HTTPException(422, "Select a supported staff identity-verification method.")
    if not customer_id and identity_method:
        raise HTTPException(422, "A verified customer record is required with the verification method.")
    if (crm_access_consent == "granted" or recording_consent == "granted") and not purpose_disclosed:
        raise HTTPException(422, "Disclose the call purpose before recording or CRM access consent.")
    if crm_access_consent == "granted" and not customer_id:
        raise HTTPException(422, "Verify the customer before granting CRM access.")
    if recording_consent == "granted" and not access.workspace.call_recording_enabled:
        raise HTTPException(409, "Call recording is disabled by workspace policy.")
    if customer_id:
        access.require("crm.read")
        from server.crm_models import Contact
        from server.crm_service import CRM
        contact = CRM(db, access).find(Contact, customer_id)
        if branch_id and contact.branch_id not in {None, branch_id}:
            raise HTTPException(404, "Customer record unavailable in this branch.")
    employee, version, config, snapshots = _published(db, access, employee_id, branch_id)
    token = secrets.token_urlsafe(32)
    call_id = uuid4()
    now = datetime.now(timezone.utc)
    recording_enabled = recording_consent == "granted" and access.workspace.call_recording_enabled
    transcript_enabled = recording_enabled and access.workspace.call_transcript_enabled
    record = EmployeeCallRecord(
        workspace_id=access.workspace.id, call_id=call_id, branch_id=branch_id,
        employee_id=employee.id, employee_version_id=version.id,
        initiated_by=access.membership.user_id, customer_id=customer_id,
        direction=direction, session_status="admitted", provider="gemini_live",
        model_id=model_id[:100], voice_id=config.voice_id,
        identity_status="verified" if customer_id else "unknown", identity_method=identity_method,
        purpose_disclosed_at=now if purpose_disclosed else None,
        crm_access_consent=crm_access_consent, recording_consent=recording_consent,
        recording_enabled=recording_enabled, transcript_enabled=transcript_enabled,
        retention_expires_at=now + timedelta(days=access.workspace.call_retention_days),
    )
    db.add(record)
    db.flush()
    if customer_id:
        db.add(EmployeeCallConsent(workspace_id=access.workspace.id, call_id=call_id,
            actor_id=access.membership.user_id, kind="identity", status="verified", verification_method=identity_method,
            purpose_disclosed=purpose_disclosed))
    if purpose_disclosed:
        db.add(EmployeeCallConsent(workspace_id=access.workspace.id, call_id=call_id,
            actor_id=access.membership.user_id, kind="purpose", status="disclosed", purpose_disclosed=True))
    if crm_access_consent != "pending":
        db.add(EmployeeCallConsent(workspace_id=access.workspace.id, call_id=call_id,
            actor_id=access.membership.user_id, kind="crm_access", status=crm_access_consent,
            verification_method=identity_method, purpose_disclosed=purpose_disclosed))
    if recording_consent != "pending":
        db.add(EmployeeCallConsent(workspace_id=access.workspace.id, call_id=call_id,
            actor_id=access.membership.user_id, kind="recording", status=recording_consent,
            verification_method=identity_method, purpose_disclosed=purpose_disclosed))
    db.flush()
    db.add(EmployeeCallTicket(token_digest=token_digest(token), workspace_id=access.workspace.id,
        call_id=call_id, user_id=access.membership.user_id, session_digest=session_digest, branch_id=branch_id,
        employee_id=employee.id, employee_version_id=version.id, direction=direction,
        expires_at=now + timedelta(seconds=TICKET_TTL_SECONDS)))
    db.flush()
    from server.workspaces import audit
    audit(db, access, "call.ticket.issued", target_id=employee.id, branch_id=branch_id,
          role=f"version:{version.version}")
    return {"ticket": token, "call_id": str(call_id), "employee_id": str(employee.id),
            "employee_name": employee.name, "version_id": str(version.id), "version": version.version,
            "voice_id": config.voice_id, "enabled_tool_ids": config.enabled_tools,
            "direction": direction, "workspace_name": access.workspace.name,
            "recording_enabled": recording_enabled}


def consume_call_ticket(db, token: str) -> CallTicket:
    """Validate first, then one UPDATE ... WHERE consumed_at IS NULL wins across workers."""
    from server.database import scope
    digest = token_digest(token)
    scope(db, "app.call_ticket_digest", digest)
    row = db.scalar(select(EmployeeCallTicket).where(EmployeeCallTicket.token_digest == digest))
    if not row or row.consumed_at or row.expires_at <= datetime.now(timezone.utc):
        raise HTTPException(401, "Call ticket is invalid, expired or already used.")
    ticket_user = db.get(User, row.user_id)
    session = db.get(LoginSession, row.session_digest)
    if (
        not ticket_user
        or not ticket_user.active
        or not session
        or session.user_id != row.user_id
        or session.revoked_at is not None
        or session.expires <= int(datetime.now(timezone.utc).timestamp())
    ):
        raise HTTPException(403, "Workspace call access is no longer active.")
    scope(db, "app.user_id", row.user_id)
    membership = db.get(Membership, (row.workspace_id, row.user_id))
    if not membership or not membership.active:
        raise HTTPException(403, "Workspace call access is no longer active.")
    scope(db, "app.tenant_id", row.workspace_id)
    from server.models import RolePermission
    effective_perms = set(db.scalars(select(RolePermission.permission).where(RolePermission.role == membership.role)))
    from server.security_models import CustomRole, WorkspaceRoleAssignment
    c_ids = list(db.scalars(select(WorkspaceRoleAssignment.custom_role_id).where(
        WorkspaceRoleAssignment.workspace_id == row.workspace_id,
        WorkspaceRoleAssignment.user_id == row.user_id,
    )))
    if c_ids:
        for cr in db.scalars(select(CustomRole).where(
            CustomRole.workspace_id == row.workspace_id,
            CustomRole.id.in_(c_ids),
            CustomRole.archived.is_(False),
        )):
            effective_perms.update(p for p in (cr.permissions or []) if isinstance(p, str))
    if "calls.manage" not in effective_perms:
        raise HTTPException(403, "Call permission is no longer granted.")
    workspace = db.get(Workspace, row.workspace_id)
    employee = db.get(Employee, (row.workspace_id, row.employee_id))
    version = db.get(EmployeeVersion, (row.workspace_id, row.employee_version_id))
    call = db.get(EmployeeCallRecord, (row.workspace_id, row.call_id))
    if (not workspace or not workspace.active or not employee or employee.archived or employee.status != "published"
            or employee.branch_id and employee.branch_id != row.branch_id or not version
            or version.employee_id != employee.id or not call or call.session_status != "admitted"):
        raise HTTPException(409, "AI employee or call admission changed before connection. Start again.")
    if row.branch_id:
        access = Access(workspace, membership, frozenset())
        read_branch(db, access, row.branch_id)
    snapshots = version.config.get("knowledge_snapshots", [])
    pinned_ids = {UUID(item["id"]) for item in snapshots}
    assigned = set(db.scalars(select(EmployeeKnowledge.source_id).where(
        EmployeeKnowledge.workspace_id == row.workspace_id, EmployeeKnowledge.employee_id == employee.id)))
    sources = list(db.scalars(select(KnowledgeSource).where(
        KnowledgeSource.workspace_id == row.workspace_id,
        KnowledgeSource.id.in_(pinned_ids) if pinned_ids else False,
        KnowledgeSource.enabled, KnowledgeSource.processing_state == "ready"))) if pinned_ids else []
    if pinned_ids != assigned or len(sources) != len(pinned_ids):
        raise HTTPException(409, "Published knowledge changed before connection. Start again.")
    if any(source.branch_id and source.branch_id != row.branch_id for source in sources):
        raise HTTPException(403, "Published knowledge is outside this call branch.")
    try:
        config = EmployeeConfig.model_validate({k: v for k, v in version.config.items() if k != "knowledge_snapshots"})
    except Exception:
        raise HTTPException(409, "Published AI employee configuration is invalid.") from None
    # Load ONLY published voice profile (never drafts) and active pronunciation dictionary for pinning
    from sqlalchemy import text
    voice_profile = None
    voice_profile_version = None
    prof_row = db.execute(text("""
        SELECT published_settings, version FROM employee_voice_profiles
        WHERE workspace_id=:w AND employee_id=:e AND published_settings IS NOT NULL
    """), {"w": row.workspace_id, "e": employee.id}).mappings().first()
    if prof_row and prof_row["published_settings"]:
        voice_profile = dict(prof_row["published_settings"])
        voice_profile_version = int(prof_row["version"])
    pron_rows = db.execute(text("""
        SELECT original_term, spoken_term, language, category
        FROM pronunciation_entries
        WHERE workspace_id=:w AND active=true AND (employee_id IS NULL OR employee_id=:e)
        ORDER BY original_term LIMIT 100
    """), {"w": row.workspace_id, "e": employee.id}).mappings().all()
    pronunciation = [dict(r) for r in pron_rows]

    # The bearer policy exposes exactly one digest row. This conditional update is the race-safe consume.
    consumed = db.execute(update(EmployeeCallTicket).where(
        EmployeeCallTicket.token_digest == digest,
        EmployeeCallTicket.consumed_at.is_(None),
        EmployeeCallTicket.expires_at > datetime.now(timezone.utc),
    ).values(consumed_at=datetime.now(timezone.utc)).returning(EmployeeCallTicket.call_id)).scalar_one_or_none()
    if consumed is None:
        raise HTTPException(401, "Call ticket is invalid, expired or already used.")
    call.session_status = "connecting"
    return CallTicket(row.user_id, row.session_digest, row.workspace_id, row.branch_id, row.employee_id,
                      row.employee_version_id, str(row.call_id), row.direction,
                      {**config.model_dump(mode="json"), "knowledge_snapshots": snapshots,
                       "workspace_name": workspace.name,
                       "voice_profile": voice_profile,
                       "voice_profile_version": voice_profile_version,
                       "pronunciation": pronunciation}, call.recording_enabled, call.transcript_enabled)
