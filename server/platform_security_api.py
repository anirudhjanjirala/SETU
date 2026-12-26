"""Phase 24 Platform Super Admin security APIs: staff sessions, auth policies, support access, privacy/storage/retention summaries."""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import delete, func, select

from server.identity import DB, protect_write
from server.models import PlatformAudit, PlatformSession
from server.platform_admin import Admin, _audit, current_platform_session
from server.security_models import (
    AuthPolicy,
    EncryptedObject,
    PrivacyRequest,
    PrivacyRetentionPolicy,
    PrivacyRetentionRun,
    SupportAccessRequest,
)

router = APIRouter(prefix="/api/platform/v1/security", dependencies=[Depends(protect_write)])


def _now() -> datetime:
    return datetime.now(timezone.utc)


# --- Batch 1: Platform Staff Session Management ---

@router.get("/sessions")
def list_platform_sessions(admin: Admin, db: DB, session: Annotated[PlatformSession, Depends(current_platform_session)]):
    rows = db.scalars(
        select(PlatformSession)
        .where(PlatformSession.user_id == admin.user.id)
        .order_by(PlatformSession.last_active_at.desc())
        .limit(50)
    ).all()
    now = time.time()
    return {
        "sessions": [
            {
                "id": str(r.public_id),
                "is_current": r.digest == session.digest,
                "device_label": r.device_label or "Admin browser",
                "user_agent": r.user_agent,
                "created_at": r.created_at.isoformat() if r.created_at else None,
                "last_active_at": r.last_active_at.isoformat() if r.last_active_at else None,
                "expires_at": datetime.fromtimestamp(r.expires, tz=timezone.utc).isoformat(),
                "status": "revoked" if r.revoked_at else ("expired" if r.expires <= now else "active"),
                "revoked_at": r.revoked_at.isoformat() if r.revoked_at else None,
                "revoked_reason": r.revoked_reason,
            }
            for r in rows
        ]
    }


@router.post("/sessions/{public_id}/revoke")
def revoke_platform_session(public_id: UUID, admin: Admin, db: DB):
    target = db.scalar(select(PlatformSession).where(
        PlatformSession.public_id == public_id,
        PlatformSession.user_id == admin.user.id,
    ))
    if not target:
        raise HTTPException(404, "Platform session not found.")
    if target.revoked_at is None:
        target.revoked_at = _now()
        target.revoked_reason = "admin_revoked"
        target.expires = int(time.time())
        _audit(db, admin.user.id, "platform.session.revoked", target_type="session", target_id=public_id)
    return {"revoked": True, "id": str(public_id)}


@router.post("/sessions/revoke-others")
def revoke_other_platform_sessions(admin: Admin, db: DB, session: Annotated[PlatformSession, Depends(current_platform_session)]):
    db.execute(delete(PlatformSession).where(
        PlatformSession.user_id == admin.user.id,
        PlatformSession.digest != session.digest,
    ))
    _audit(db, admin.user.id, "platform.sessions.others_revoked", target_type="user", target_id=admin.user.id)
    return {"revoked": True}


# --- Batch 5: Global Authentication Policies ---

class AuthPolicyBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    max_failed_attempts: int = Field(default=5, ge=3, le=20)
    lockout_seconds: int = Field(default=900, ge=60, le=86400)
    session_ttl_minutes: int = Field(default=480, ge=15, le=10080)
    idle_timeout_minutes: int = Field(default=120, ge=5, le=1440)
    max_active_sessions: int = Field(default=10, ge=1, le=50)
    reauth_window_minutes: int = Field(default=15, ge=5, le=120)
    recovery_ttl_minutes: int = Field(default=30, ge=10, le=180)
    verify_ttl_minutes: int = Field(default=60, ge=15, le=1440)
    resend_cooldown_seconds: int = Field(default=60, ge=15, le=600)
    require_platform_mfa: StrictBool = False


@router.get("/policies")
def get_auth_policies(admin: Admin, db: DB):
    row = db.get(AuthPolicy, "global")
    return {
        "policy_key": "global",
        "config": row.config if row else AuthPolicyBody().model_dump(),
        "updated_at": row.updated_at.isoformat() if row and row.updated_at else None,
    }


@router.put("/policies")
def update_auth_policies(body: AuthPolicyBody, admin: Admin, db: DB):
    if admin.staff.role != "Super Admin":
        raise HTTPException(403, "Only Super Admin may modify global authentication policies.")
    row = db.get(AuthPolicy, "global")
    if not row:
        row = AuthPolicy(policy_key="global", scope_type="global")
        db.add(row)
    row.config = body.model_dump()
    row.updated_by = admin.user.id
    row.updated_at = _now()
    _audit(db, admin.user.id, "platform.auth_policy.updated", target_type="auth_policy")
    return {"saved": True, "config": row.config}


# --- Batch 12: Purpose-Limited Support Access ---

class SupportAccessCreateBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    workspace_id: UUID
    purpose: str = Field(min_length=4, max_length=120)
    reason: str = Field(default="", max_length=500)
    duration_minutes: int = Field(default=60, ge=15, le=480)


class SupportAccessTransitionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["approve", "activate", "revoke", "reject"]
    reason: str = Field(default="", max_length=300)


@router.get("/support-access")
def list_support_access(admin: Admin, db: DB, status: str | None = Query(default=None)):
    q = select(SupportAccessRequest)
    if status:
        q = q.where(SupportAccessRequest.status == status)
    rows = db.scalars(q.order_by(SupportAccessRequest.created_at.desc()).limit(100)).all()
    now = _now()
    return {
        "requests": [
            {
                "id": str(r.id),
                "workspace_id": str(r.workspace_id),
                "requested_by": str(r.requested_by),
                "approved_by": str(r.approved_by) if r.approved_by else None,
                "purpose": r.purpose,
                "reason": r.reason,
                "status": "EXPIRED" if r.status in {"APPROVED", "ACTIVE"} and r.expires_at < now else r.status,
                "expires_at": r.expires_at.isoformat(),
                "revoked_at": r.revoked_at.isoformat() if r.revoked_at else None,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]
    }


@router.post("/support-access", status_code=201)
def create_support_access(body: SupportAccessCreateBody, admin: Admin, db: DB):
    if admin.staff.role not in {"Super Admin", "Operations Admin", "Support Admin"}:
        raise HTTPException(403, "Support access requests require Super, Operations, or Support Admin role.")
    req = SupportAccessRequest(
        workspace_id=body.workspace_id,
        requested_by=admin.user.id,
        purpose=body.purpose,
        reason=body.reason,
        status="REQUESTED",
        expires_at=_now() + timedelta(minutes=body.duration_minutes),
    )
    db.add(req)
    db.flush()
    _audit(db, admin.user.id, "platform.support_access.requested",
           target_type="support_access", target_id=req.id, workspace_id=body.workspace_id, reason=body.purpose)
    return {"id": str(req.id), "status": req.status, "expires_at": req.expires_at.isoformat()}


@router.post("/support-access/{req_id}/transition")
def transition_support_access(req_id: UUID, body: SupportAccessTransitionBody, admin: Admin, db: DB):
    req = db.get(SupportAccessRequest, req_id)
    if not req:
        raise HTTPException(404, "Support access request not found.")
    mapping = {
        "approve": ("REQUESTED", "APPROVED"),
        "reject": ("REQUESTED", "REJECTED"),
        "activate": ("APPROVED", "ACTIVE"),
        "revoke": ("ACTIVE", "REVOKED"),
    }
    if body.action in {"approve", "reject"} and admin.staff.role != "Super Admin":
        raise HTTPException(403, "Only Super Admin can approve or reject support access.")
    allowed_from, next_status = mapping[body.action]
    if req.status != allowed_from and not (body.action == "revoke" and req.status in {"REQUESTED", "APPROVED", "ACTIVE"}):
        raise HTTPException(409, f"Cannot {body.action} request in status {req.status}.")
    req.status = next_status
    if body.action in {"approve", "reject"}:
        req.approved_by = admin.user.id
    if body.action == "revoke":
        req.revoked_at = _now()
    req.updated_at = _now()
    _audit(db, admin.user.id, f"platform.support_access.{next_status.lower()}",
           target_type="support_access", target_id=req.id, workspace_id=req.workspace_id, reason=body.reason)
    return {"id": str(req.id), "status": req.status}


# --- Batch 12: Security Audit, Privacy, Storage & Retention Summaries ---

@router.get("/audit")
def list_security_audit(admin: Admin, db: DB):
    admin.require("platform.audit.read")
    rows = db.scalars(
        select(PlatformAudit).order_by(PlatformAudit.occurred_at.desc()).limit(100)
    ).all()
    return {
        "events": [
            {
                "id": str(r.id),
                "occurred_at": r.occurred_at.isoformat() if r.occurred_at else None,
                "actor_id": str(r.actor_id) if r.actor_id else None,
                "event": r.event,
                "target_type": r.target_type,
                "workspace_id": str(r.workspace_id) if r.workspace_id else None,
                "reason": r.reason,
            }
            for r in rows
        ]
    }


@router.get("/privacy-summary")
def platform_privacy_summary(admin: Admin, db: DB):
    total = db.scalar(select(func.count()).select_from(PrivacyRequest)) or 0
    open_cnt = db.scalar(select(func.count()).select_from(PrivacyRequest).where(
        PrivacyRequest.status.in_(("SUBMITTED", "UNDER_REVIEW", "APPROVED", "PROCESSING")))) or 0
    return {"total_requests": total, "open_requests": open_cnt}


@router.get("/storage-summary")
def platform_storage_summary(admin: Admin, db: DB):
    active_objs = db.scalar(select(func.count()).select_from(EncryptedObject).where(EncryptedObject.deleted_at.is_(None))) or 0
    deleted_objs = db.scalar(select(func.count()).select_from(EncryptedObject).where(EncryptedObject.deleted_at.is_not(None))) or 0
    total_bytes = db.scalar(select(func.coalesce(func.sum(EncryptedObject.size_bytes), 0)).where(EncryptedObject.deleted_at.is_(None))) or 0
    return {"active_objects": active_objs, "deleted_objects": deleted_objs, "total_bytes": int(total_bytes)}


@router.get("/retention-summary")
def platform_retention_summary(admin: Admin, db: DB):
    policies = db.scalar(select(func.count()).select_from(PrivacyRetentionPolicy)) or 0
    runs = db.scalar(select(func.count()).select_from(PrivacyRetentionRun)) or 0
    return {"configured_policies": policies, "total_runs": runs}
