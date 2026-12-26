"""Phase 24 Business Workspace APIs: custom roles, workspace security policy, privacy consents, requests, retention, encrypted storage."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from server.encrypted_storage import (
    EncryptedLocalStorage,
    dry_run_legacy_media_scan,
    read_encrypted_object,
)
from server.identity import DB, protect_write
from server.models import Membership, WorkspaceAudit
from server.security_models import (
    CustomRole,
    EncryptedObject,
    PrivacyConsent,
    PrivacyRequest,
    PrivacyRetentionPolicy,
    PrivacyRetentionRun,
    StorageAccessAudit,
    WorkspaceRoleAssignment,
    WorkspaceSecurityPolicy,
)
from server.workspaces import Access, Authorized

router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}", dependencies=[Depends(protect_write)])
WS = Authorized

PERMISSION_GROUPS = {
    "CRM": ["crm.read", "crm.write", "crm.export", "crm.delete"],
    "AI Employees": ["employees.read", "employees.manage", "employees.publish"],
    "Calls & Media": ["calls.read", "calls.manage", "calls.recordings", "calls.transcripts"],
    "Campaigns": ["campaigns.read", "campaigns.manage"],
    "Knowledge": ["knowledge.read", "knowledge.manage"],
    "Privacy & Security": ["privacy.read", "privacy.manage", "security.manage"],
    "Workspace Admin": ["workspace.read", "workspace.manage", "members.manage"],
}
ALL_VALID_PERMS = {p for group in PERMISSION_GROUPS.values() for p in group}

CONSENT_PURPOSES = {
    "identity_verification",
    "recording",
    "transcript",
    "analysis",
    "persistent_ai_memory",
    "voice_outbound",
    "whatsapp",
    "sms",
    "email",
    "marketing",
    "transactional",
}
CONSENT_STATES = {"UNKNOWN", "PENDING", "GRANTED", "DECLINED", "WITHDRAWN", "EXPIRED"}

REQUEST_TRANSITIONS = {
    "SUBMITTED": {"UNDER_REVIEW", "APPROVED", "REJECTED", "CANCELLED"},
    "UNDER_REVIEW": {"APPROVED", "REJECTED", "CANCELLED"},
    "APPROVED": {"PROCESSING", "COMPLETED", "FAILED", "CANCELLED"},
    "PROCESSING": {"COMPLETED", "FAILED"},
    "REJECTED": set(),
    "COMPLETED": set(),
    "FAILED": {"PROCESSING", "CANCELLED"},
    "CANCELLED": set(),
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _require_owner_or_admin(access: Access) -> None:
    if access.membership.role not in {"Owner", "Admin"}:
        raise HTTPException(403, "Owner or Admin permission required.")


# --- Batch 6: Custom Roles ---

class CustomRoleBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=2, max_length=80)
    description: str = Field(default="", max_length=500)
    permissions: list[str] = Field(default_factory=list, max_length=50)
    branch_scoped: StrictBool = False


class AssignRoleBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user_id: UUID


@router.get("/roles/custom")
def list_custom_roles(access: WS, db: DB):
    rows = db.scalars(
        select(CustomRole)
        .where(CustomRole.workspace_id == access.workspace.id)
        .order_by(CustomRole.archived.asc(), CustomRole.name.asc())
    ).all()
    return {
        "permission_groups": PERMISSION_GROUPS,
        "roles": [
            {
                "id": str(r.id),
                "name": r.name,
                "description": r.description,
                "permissions": list(r.permissions or []),
                "branch_scoped": r.branch_scoped,
                "archived": r.archived,
                "updated_at": r.updated_at.isoformat() if r.updated_at else None,
            }
            for r in rows
        ],
    }


@router.post("/roles/custom", status_code=201)
def create_custom_role(body: CustomRoleBody, access: WS, db: DB):
    _require_owner_or_admin(access)
    invalid = set(body.permissions) - ALL_VALID_PERMS
    if invalid:
        raise HTTPException(422, f"Unknown permissions: {', '.join(sorted(invalid))}")
    role = CustomRole(
        workspace_id=access.workspace.id,
        name=body.name,
        description=body.description,
        permissions=sorted(set(body.permissions)),
        branch_scoped=body.branch_scoped,
    )
    db.add(role)
    try:
        db.flush()
    except IntegrityError:
        raise HTTPException(409, "A custom role with this name already exists.") from None
    db.add(WorkspaceAudit(
        workspace_id=access.workspace.id, event="custom_role.created",
        actor_id=access.membership.user_id, target_id=role.id, role=role.name,
    ))
    return {"id": str(role.id), "name": role.name, "permissions": role.permissions, "branch_scoped": role.branch_scoped}


@router.put("/roles/custom/{role_id}")
def update_custom_role(role_id: UUID, body: CustomRoleBody, access: WS, db: DB):
    _require_owner_or_admin(access)
    role = db.get(CustomRole, (access.workspace.id, role_id))
    if not role:
        raise HTTPException(404, "Custom role not found.")
    invalid = set(body.permissions) - ALL_VALID_PERMS
    if invalid:
        raise HTTPException(422, f"Unknown permissions: {', '.join(sorted(invalid))}")
    role.name = body.name
    role.description = body.description
    role.permissions = sorted(set(body.permissions))
    role.branch_scoped = body.branch_scoped
    role.updated_at = _now()
    db.add(WorkspaceAudit(
        workspace_id=access.workspace.id, event="custom_role.updated",
        actor_id=access.membership.user_id, target_id=role.id, role=role.name,
    ))
    return {"id": str(role.id), "name": role.name, "permissions": role.permissions, "branch_scoped": role.branch_scoped}


@router.post("/roles/custom/{role_id}/duplicate", status_code=201)
def duplicate_custom_role(role_id: UUID, access: WS, db: DB):
    _require_owner_or_admin(access)
    src = db.get(CustomRole, (access.workspace.id, role_id))
    if not src:
        raise HTTPException(404, "Custom role not found.")
    copy = CustomRole(
        workspace_id=access.workspace.id,
        name=f"{src.name} (Copy)"[:80],
        description=src.description,
        permissions=list(src.permissions or []),
        branch_scoped=src.branch_scoped,
    )
    db.add(copy)
    try:
        db.flush()
    except IntegrityError:
        copy.name = f"{src.name[:68]} ({str(copy.id)[:6]})"
        db.flush()
    return {"id": str(copy.id), "name": copy.name, "permissions": copy.permissions}


@router.post("/roles/custom/{role_id}/archive")
def archive_custom_role(role_id: UUID, access: WS, db: DB):
    _require_owner_or_admin(access)
    role = db.get(CustomRole, (access.workspace.id, role_id))
    if not role:
        raise HTTPException(404, "Custom role not found.")
    role.archived = True
    role.updated_at = _now()
    db.add(WorkspaceAudit(
        workspace_id=access.workspace.id, event="custom_role.archived",
        actor_id=access.membership.user_id, target_id=role.id, role=role.name,
    ))
    return {"archived": True, "id": str(role.id)}


@router.post("/roles/custom/{role_id}/assign")
def assign_custom_role(role_id: UUID, body: AssignRoleBody, access: WS, db: DB):
    _require_owner_or_admin(access)
    role = db.get(CustomRole, (access.workspace.id, role_id))
    if not role or role.archived:
        raise HTTPException(404, "Active custom role not found.")
    mem = db.get(Membership, (access.workspace.id, body.user_id))
    if not mem or not mem.active:
        raise HTTPException(404, "Active workspace member not found.")
    existing = db.get(WorkspaceRoleAssignment, (access.workspace.id, body.user_id, role_id))
    if not existing:
        db.add(WorkspaceRoleAssignment(
            workspace_id=access.workspace.id, user_id=body.user_id, custom_role_id=role_id,
        ))
        db.add(WorkspaceAudit(
            workspace_id=access.workspace.id, event="custom_role.assigned",
            actor_id=access.membership.user_id, target_id=body.user_id, role=role.name,
        ))
    return {"assigned": True, "role_id": str(role_id), "user_id": str(body.user_id)}


@router.get("/roles/permissions")
def effective_permissions(access: WS, db: DB):
    assigned_ids = list(db.scalars(select(WorkspaceRoleAssignment.custom_role_id).where(
        WorkspaceRoleAssignment.workspace_id == access.workspace.id,
        WorkspaceRoleAssignment.user_id == access.membership.user_id,
    )))
    custom_perms: set[str] = set()
    custom_names: list[str] = []
    if assigned_ids:
        roles = db.scalars(select(CustomRole).where(
            CustomRole.workspace_id == access.workspace.id,
            CustomRole.id.in_(assigned_ids),
            CustomRole.archived.is_(False),
        )).all()
        for r in roles:
            custom_names.append(r.name)
            custom_perms.update(r.permissions or [])
    return {
        "built_in_role": access.membership.role,
        "built_in_permissions": sorted(access.permissions),
        "custom_roles": custom_names,
        "custom_permissions": sorted(custom_perms),
        "effective_permissions": sorted(set(access.permissions) | custom_perms),
    }


# --- Batch 5: Workspace Security Policy ---

class SecurityPolicyBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    require_mfa: StrictBool = False
    session_ttl_minutes: int = Field(default=480, ge=15, le=10080)
    idle_timeout_minutes: int = Field(default=120, ge=5, le=1440)
    max_active_sessions: int = Field(default=10, ge=1, le=50)
    reauth_window_minutes: int = Field(default=15, ge=5, le=120)


@router.get("/security/policy")
def get_security_policy(access: WS, db: DB):
    row = db.get(WorkspaceSecurityPolicy, access.workspace.id)
    if not row:
        return {
            "require_mfa": False,
            "session_ttl_minutes": 480,
            "idle_timeout_minutes": 120,
            "max_active_sessions": 10,
            "reauth_window_minutes": 15,
        }
    return {
        "require_mfa": row.require_mfa,
        "session_ttl_minutes": row.session_ttl_minutes,
        "idle_timeout_minutes": row.idle_timeout_minutes,
        "max_active_sessions": row.max_active_sessions,
        "reauth_window_minutes": row.reauth_window_minutes,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


@router.put("/security/policy")
def update_security_policy(body: SecurityPolicyBody, access: WS, db: DB):
    _require_owner_or_admin(access)
    row = db.get(WorkspaceSecurityPolicy, access.workspace.id)
    if not row:
        row = WorkspaceSecurityPolicy(workspace_id=access.workspace.id)
        db.add(row)
    row.require_mfa = body.require_mfa
    row.session_ttl_minutes = body.session_ttl_minutes
    row.idle_timeout_minutes = body.idle_timeout_minutes
    row.max_active_sessions = body.max_active_sessions
    row.reauth_window_minutes = body.reauth_window_minutes
    row.updated_at = _now()
    db.add(WorkspaceAudit(
        workspace_id=access.workspace.id, event="security_policy.updated",
        actor_id=access.membership.user_id,
    ))
    return {"saved": True, **body.model_dump()}


# --- Batch 7: Centralized Customer Consents ---

class ConsentBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    contact_id: UUID | None = None
    call_id: str | None = Field(default=None, max_length=120)
    purpose: str
    state: str
    source: str = Field(default="staff", max_length=64)
    evidence: dict = Field(default_factory=dict)


@router.get("/privacy/consents")
def list_consents(
    access: WS,
    db: DB,
    purpose: str | None = Query(default=None),
    state: str | None = Query(default=None),
    call_id: str | None = Query(default=None),
    contact_id: UUID | None = Query(default=None),
):
    q = select(PrivacyConsent).where(PrivacyConsent.workspace_id == access.workspace.id)
    if purpose:
        q = q.where(PrivacyConsent.purpose == purpose)
    if state:
        q = q.where(PrivacyConsent.state == state)
    if call_id:
        q = q.where(PrivacyConsent.call_id == call_id)
    if contact_id:
        q = q.where(PrivacyConsent.contact_id == contact_id)
    rows = db.scalars(q.order_by(PrivacyConsent.recorded_at.desc()).limit(200)).all()
    return {
        "purposes": sorted(CONSENT_PURPOSES),
        "states": sorted(CONSENT_STATES),
        "consents": [
            {
                "id": str(r.id),
                "contact_id": str(r.contact_id) if r.contact_id else None,
                "call_id": r.call_id,
                "purpose": r.purpose,
                "state": r.state,
                "source": r.source,
                "evidence": r.evidence or {},
                "recorded_at": r.recorded_at.isoformat() if r.recorded_at else None,
            }
            for r in rows
        ],
    }


@router.post("/privacy/consents", status_code=201)
def record_consent(body: ConsentBody, access: WS, db: DB):
    if body.purpose not in CONSENT_PURPOSES:
        raise HTTPException(422, f"Unsupported consent purpose: {body.purpose}")
    if body.state not in CONSENT_STATES:
        raise HTTPException(422, f"Unsupported consent state: {body.state}")
    row = PrivacyConsent(
        workspace_id=access.workspace.id,
        contact_id=body.contact_id,
        call_id=body.call_id,
        purpose=body.purpose,
        state=body.state,
        source=body.source,
        evidence=body.evidence,
        recorded_by=access.membership.user_id,
    )
    db.add(row)
    db.flush()
    db.add(WorkspaceAudit(
        workspace_id=access.workspace.id, event=f"consent.{body.state.lower()}",
        actor_id=access.membership.user_id, target_id=row.id,
    ))
    return {"id": str(row.id), "purpose": row.purpose, "state": row.state}


# --- Batch 10: Privacy Overview & Requests ---

class PrivacyRequestBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    request_type: Literal["access", "correction", "export", "deletion"]
    contact_id: UUID | None = None
    subject_label: str = Field(min_length=2, max_length=200)
    reason: str = Field(default="", max_length=1000)
    legal_hold: StrictBool = False


class PrivacyRequestStatusBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    status: Literal["SUBMITTED", "UNDER_REVIEW", "APPROVED", "REJECTED", "PROCESSING", "COMPLETED", "FAILED", "CANCELLED"]
    note: str = Field(default="", max_length=500)


@router.get("/privacy/overview")
def privacy_overview(access: WS, db: DB):
    wid = access.workspace.id
    consents_total = db.scalar(select(func.count()).select_from(PrivacyConsent).where(PrivacyConsent.workspace_id == wid)) or 0
    withdrawn_total = db.scalar(select(func.count()).select_from(PrivacyConsent).where(
        PrivacyConsent.workspace_id == wid, PrivacyConsent.state == "WITHDRAWN")) or 0
    requests_open = db.scalar(select(func.count()).select_from(PrivacyRequest).where(
        PrivacyRequest.workspace_id == wid,
        PrivacyRequest.status.in_(("SUBMITTED", "UNDER_REVIEW", "APPROVED", "PROCESSING")),
    )) or 0
    encrypted_count = db.scalar(select(func.count()).select_from(EncryptedObject).where(
        EncryptedObject.workspace_id == wid, EncryptedObject.deleted_at.is_(None))) or 0
    policy = db.get(PrivacyRetentionPolicy, wid)
    return {
        "consents_total": consents_total,
        "consents_withdrawn": withdrawn_total,
        "requests_open": requests_open,
        "encrypted_objects_active": encrypted_count,
        "retention_policy": {
            "recordings_days": policy.recordings_days if policy else 30,
            "transcripts_days": policy.transcripts_days if policy else 90,
            "analyses_days": policy.analyses_days if policy else 180,
            "exports_days": policy.exports_days if policy else 14,
            "legal_hold_enabled": policy.legal_hold_enabled if policy else False,
        },
        "immutable_ledger_note": "Financial ledger and audit logs are preserved during deletion requests.",
    }


@router.get("/privacy/requests")
def list_privacy_requests(access: WS, db: DB):
    rows = db.scalars(
        select(PrivacyRequest)
        .where(PrivacyRequest.workspace_id == access.workspace.id)
        .order_by(PrivacyRequest.created_at.desc())
        .limit(100)
    ).all()
    return {
        "requests": [
            {
                "id": str(r.id),
                "request_type": r.request_type,
                "contact_id": str(r.contact_id) if r.contact_id else None,
                "subject_label": r.subject_label,
                "status": r.status,
                "reason": r.reason,
                "legal_hold": r.legal_hold,
                "result_summary": r.result_summary or {},
                "created_at": r.created_at.isoformat() if r.created_at else None,
                "updated_at": r.updated_at.isoformat() if r.updated_at else None,
            }
            for r in rows
        ]
    }


@router.post("/privacy/requests", status_code=201)
def create_privacy_request(body: PrivacyRequestBody, access: WS, db: DB):
    req = PrivacyRequest(
        workspace_id=access.workspace.id,
        request_type=body.request_type,
        contact_id=body.contact_id,
        subject_label=body.subject_label,
        reason=body.reason,
        legal_hold=body.legal_hold,
        status="SUBMITTED",
        requested_by=access.membership.user_id,
    )
    db.add(req)
    db.flush()
    db.add(WorkspaceAudit(
        workspace_id=access.workspace.id, event=f"privacy_request.{body.request_type}.submitted",
        actor_id=access.membership.user_id, target_id=req.id,
    ))
    return {"id": str(req.id), "status": req.status, "request_type": req.request_type}


@router.post("/privacy/requests/{request_id}/status")
def transition_privacy_request(request_id: UUID, body: PrivacyRequestStatusBody, access: WS, db: DB):
    _require_owner_or_admin(access)
    req = db.get(PrivacyRequest, (access.workspace.id, request_id))
    if not req:
        raise HTTPException(404, "Privacy request not found.")
    allowed = REQUEST_TRANSITIONS.get(req.status, set())
    if body.status not in allowed:
        raise HTTPException(409, f"Cannot transition from {req.status} to {body.status}.")
    if req.legal_hold and req.request_type == "deletion" and body.status == "COMPLETED":
        raise HTTPException(409, "Deletion blocked while legal hold is active.")
    req.status = body.status
    req.reviewed_by = access.membership.user_id
    req.updated_at = _now()
    summary = dict(req.result_summary or {})
    if body.note:
        summary["last_note"] = body.note
    if body.status == "COMPLETED" and req.request_type == "deletion":
        summary["preserved"] = ["wallet_ledger", "workspace_audit", "identity_audit"]
    req.result_summary = summary
    db.add(WorkspaceAudit(
        workspace_id=access.workspace.id, event=f"privacy_request.{body.status.lower()}",
        actor_id=access.membership.user_id, target_id=req.id,
    ))
    return {"id": str(req.id), "status": req.status, "result_summary": req.result_summary}


# --- Batch 11: Retention Automation ---

class RetentionPolicyBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    recordings_days: int = Field(default=30, ge=1, le=3650)
    transcripts_days: int = Field(default=90, ge=1, le=3650)
    analyses_days: int = Field(default=180, ge=1, le=3650)
    exports_days: int = Field(default=14, ge=1, le=365)
    legal_hold_enabled: StrictBool = False


class RetentionRunBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["dry_run", "execute"] = "dry_run"


@router.get("/privacy/retention/policy")
def get_retention_policy(access: WS, db: DB):
    row = db.get(PrivacyRetentionPolicy, access.workspace.id)
    if not row:
        return {
            "recordings_days": 30, "transcripts_days": 90,
            "analyses_days": 180, "exports_days": 14, "legal_hold_enabled": False,
        }
    return {
        "recordings_days": row.recordings_days,
        "transcripts_days": row.transcripts_days,
        "analyses_days": row.analyses_days,
        "exports_days": row.exports_days,
        "legal_hold_enabled": row.legal_hold_enabled,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


@router.put("/privacy/retention/policy")
def update_retention_policy(body: RetentionPolicyBody, access: WS, db: DB):
    _require_owner_or_admin(access)
    row = db.get(PrivacyRetentionPolicy, access.workspace.id)
    if not row:
        row = PrivacyRetentionPolicy(workspace_id=access.workspace.id)
        db.add(row)
    row.recordings_days = body.recordings_days
    row.transcripts_days = body.transcripts_days
    row.analyses_days = body.analyses_days
    row.exports_days = body.exports_days
    row.legal_hold_enabled = body.legal_hold_enabled
    row.updated_by = access.membership.user_id
    row.updated_at = _now()
    db.add(WorkspaceAudit(
        workspace_id=access.workspace.id, event="retention_policy.updated",
        actor_id=access.membership.user_id,
    ))
    return {"saved": True, **body.model_dump()}


@router.post("/privacy/retention/run")
def run_retention(body: RetentionRunBody, access: WS, db: DB):
    _require_owner_or_admin(access)
    wid = access.workspace.id
    policy = db.get(PrivacyRetentionPolicy, wid)
    legal_hold_global = bool(policy and policy.legal_hold_enabled)
    now = _now()
    expired = db.scalars(select(EncryptedObject).where(
        EncryptedObject.workspace_id == wid,
        EncryptedObject.deleted_at.is_(None),
        EncryptedObject.retention_expires_at.is_not(None),
        EncryptedObject.retention_expires_at <= now,
    )).all()
    eligible = [o for o in expired if not o.legal_hold and not legal_hold_global]
    held = len(expired) - len(eligible)
    preview = {"expired_total": len(expired), "eligible_for_delete": len(eligible), "blocked_by_legal_hold": held}
    deleted_count = 0
    errors: list[str] = []
    if body.mode == "execute" and eligible:
        store = EncryptedLocalStorage()
        for obj in eligible:
            try:
                store.delete_key(obj.storage_key)
            except Exception as exc:
                errors.append(f"{obj.id}: {type(exc).__name__}")
                db.add(StorageAccessAudit(
                    workspace_id=wid, object_id=obj.id, actor_id=access.membership.user_id,
                    action="retention_delete", allowed=False, reason=f"delete_failed:{type(exc).__name__}"[:120],
                ))
                continue
            obj.deleted_at = now
            deleted_count += 1
            db.add(StorageAccessAudit(
                workspace_id=wid, object_id=obj.id, actor_id=access.membership.user_id,
                action="retention_delete", allowed=True, reason="retention_expired",
            ))
    run = PrivacyRetentionRun(
        workspace_id=wid,
        mode=body.mode,
        status="partial_failure" if errors else "completed",
        preview_counts=preview,
        deleted_counts={"encrypted_objects": deleted_count},
        error_summary="; ".join(errors)[:1000],
        actor_id=access.membership.user_id,
        started_at=now,
        completed_at=_now(),
    )
    db.add(run)
    db.flush()
    return {
        "id": str(run.id),
        "mode": run.mode,
        "status": run.status,
        "preview_counts": preview,
        "deleted_counts": run.deleted_counts,
    }


@router.get("/privacy/retention/runs")
def list_retention_runs(access: WS, db: DB):
    rows = db.scalars(
        select(PrivacyRetentionRun)
        .where(PrivacyRetentionRun.workspace_id == access.workspace.id)
        .order_by(PrivacyRetentionRun.started_at.desc())
        .limit(50)
    ).all()
    return {
        "runs": [
            {
                "id": str(r.id),
                "mode": r.mode,
                "status": r.status,
                "preview_counts": r.preview_counts or {},
                "deleted_counts": r.deleted_counts or {},
                "started_at": r.started_at.isoformat() if r.started_at else None,
            }
            for r in rows
        ]
    }


# --- Batch 9: Encrypted Private Storage ---

@router.get("/privacy/storage/objects")
def list_encrypted_objects(access: WS, db: DB):
    rows = db.scalars(
        select(EncryptedObject)
        .where(EncryptedObject.workspace_id == access.workspace.id)
        .order_by(EncryptedObject.created_at.desc())
        .limit(100)
    ).all()
    return {
        "objects": [
            {
                "id": str(r.id),
                "object_kind": r.object_kind,
                "object_ref": r.object_ref,
                "storage_backend": r.storage_backend,
                "key_version": r.key_version,
                "size_bytes": r.size_bytes,
                "content_type": r.content_type,
                "legal_hold": r.legal_hold,
                "deleted_at": r.deleted_at.isoformat() if r.deleted_at else None,
                "retention_expires_at": r.retention_expires_at.isoformat() if r.retention_expires_at else None,
            }
            for r in rows
        ]
    }


@router.get("/privacy/storage/audit")
def list_storage_audit(access: WS, db: DB):
    _require_owner_or_admin(access)
    rows = db.scalars(
        select(StorageAccessAudit)
        .where(StorageAccessAudit.workspace_id == access.workspace.id)
        .order_by(StorageAccessAudit.occurred_at.desc())
        .limit(100)
    ).all()
    return {
        "events": [
            {
                "id": str(r.id),
                "object_id": str(r.object_id) if r.object_id else None,
                "actor_id": str(r.actor_id) if r.actor_id else None,
                "action": r.action,
                "allowed": r.allowed,
                "reason": r.reason,
                "occurred_at": r.occurred_at.isoformat() if r.occurred_at else None,
            }
            for r in rows
        ]
    }


@router.post("/privacy/storage/legacy-scan")
def scan_legacy_media(access: WS):
    _require_owner_or_admin(access)
    return dry_run_legacy_media_scan()


@router.get("/privacy/storage/objects/{object_id}/download")
def download_encrypted_object(object_id: UUID, access: WS, db: DB):
    _require_owner_or_admin(access)
    row = db.get(EncryptedObject, (access.workspace.id, object_id))
    if not row:
        raise HTTPException(404, "Encrypted object not found.")
    try:
        data = read_encrypted_object(db, row, actor_id=access.membership.user_id)
    except FileNotFoundError:
        raise HTTPException(410, "Encrypted object deleted or missing.") from None
    except Exception:
        raise HTTPException(503, "Unable to decrypt object. Verify encryption key configuration.") from None
    return Response(content=data, media_type=row.content_type)
