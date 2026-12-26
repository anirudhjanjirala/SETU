"""Phase 11 — Platform Super Admin APIs under /api/platform/v1.

Uses a dedicated platform_session cookie, login throttling, explicit platform
role permissions, append-only platform_audit, and narrowly scoped
`app.platform_mode = 'true'` transaction context only after verifying an
active platform administrator session. Never exposes password hashes, tokens,
provider secrets, or unrestricted customer conversations.
"""

from __future__ import annotations

import hashlib
import os
import secrets
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, EmailStr, Field, SecretStr, StrictBool
from sqlalchemy import delete, func, or_, select, text
from sqlalchemy.orm import Session

from server.database import scope, transaction
from server.identity import DB, _global_policy, _verify_mfa_or_recovery, local, protect_write
from server.security_crypto import parse_device_label
from server.security_models import UserMfa
from server.models import (
    Branch, FeatureDefault, LoginSession, Membership, PlatformAudit,
    PlatformLoginAttempt, PlatformRole, PlatformRolePermission,
    PlatformSession, Staff, User, Workspace, WorkspaceAudit, WorkspaceFeature,
)
from server.employee_models import Employee, EmployeeCallHandoff, EmployeeCallRecord, EmployeeVersion
from server.crm_models import Contact
from server.telephony_models import BusinessPhoneNumber, OutboundCampaign, TelephonyCallAttempt

ROOT = Path(__file__).resolve().parents[1]
PLATFORM_COOKIE = "platform_session"
PLATFORM_SESSION_SECONDS = 4 * 3600
MAX_FAILED_ATTEMPTS = 5
LOCKOUT_SECONDS = 15 * 60
APP_VERSION = "0.12.0"

router = APIRouter(prefix="/api/platform/v1", dependencies=[Depends(protect_write)])


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _audit(db: Session, actor_id: UUID | None, event: str, *, target_type: str | None = None,
           target_id: UUID | None = None, workspace_id: UUID | None = None,
           reason: str | None = None, details: dict | None = None):
    db.add(PlatformAudit(
        actor_id=actor_id, event=event, target_type=target_type, target_id=target_id,
        workspace_id=workspace_id, reason=(reason or None), details=(details or {}),
    ))


@dataclass(frozen=True)
class PlatformAccess:
    user: User
    staff: Staff
    permissions: frozenset[str]

    def require(self, permission: str):
        if permission not in self.permissions:
            raise HTTPException(403, "Platform permission denied.")


def current_platform_session(request: Request, db: DB) -> PlatformSession:
    token = request.cookies.get(PLATFORM_COOKIE, "")
    if not token:
        raise HTTPException(401, "Platform administrator sign-in required.")
    session = db.get(PlatformSession, _digest(token))
    if not session or session.revoked_at is not None or session.expires <= int(time.time()):
        raise HTTPException(401, "Platform session expired or invalid.")
    pol = _global_policy(db)
    idle_seconds = max(300, int(pol.get("idle_timeout_minutes", 120)) * 60)
    if session.last_active_at and (datetime.now(timezone.utc) - session.last_active_at).total_seconds() > idle_seconds:
        session.revoked_at = datetime.now(timezone.utc)
        session.revoked_reason = "idle_timeout"
        session.expires = int(time.time())
        raise HTTPException(401, "Platform session expired due to inactivity.")
    session.last_active_at = datetime.now(timezone.utc)
    return session


def current_platform_admin(db: DB, session: Annotated[PlatformSession, Depends(current_platform_session)]) -> PlatformAccess:
    user = db.get(User, session.user_id)
    staff = db.get(Staff, session.user_id)
    if not user or not user.active or not staff or not staff.active:
        raise HTTPException(403, "Platform administrator access is disabled.")
    perms = frozenset(db.scalars(select(PlatformRolePermission.permission).where(PlatformRolePermission.role == staff.role)))
    if "platform.access" not in perms:
        raise HTTPException(403, "Platform permission required.")
    scope(db, "app.platform_mode", "true")
    return PlatformAccess(user=user, staff=staff, permissions=perms)


Admin = Annotated[PlatformAccess, Depends(current_platform_admin)]


class AdminCredentials(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: EmailStr
    password: SecretStr
    mfa_code: str | None = Field(default=None, max_length=32)


class BusinessStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    status: Literal["active", "suspended"]
    reason: str = Field(default="", max_length=500)


class NotesUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    notes: str = Field(max_length=5000)


class UserStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    active: StrictBool
    reason: str = Field(default="", max_length=500)


class EmployeeSuspendUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    reason: str = Field(min_length=1, max_length=500)


class FeatureUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    enabled: StrictBool
    reason: str = Field(default="", max_length=500)


@router.post("/auth/login")
def platform_login(body: AdminCredentials, db: DB, request: Request, response: Response):
    email = body.email.casefold()
    now = int(time.time())
    throttle = db.get(PlatformLoginAttempt, email)
    if throttle and throttle.locked_until and throttle.locked_until > now:
        _audit(db, None, "platform.auth.throttled", details={"email_hash": _digest(email)[:16]})
        raise HTTPException(429, "Too many failed attempts. Try again later.")

    password = body.password.get_secret_value()
    user = local.verify(db, email, password) if len(password) <= 256 else None
    staff = db.get(Staff, user.id) if user else None
    if not user or not staff or not staff.active:
        if not throttle:
            throttle = PlatformLoginAttempt(key=email, failed_count=0)
            db.add(throttle)
        throttle.failed_count = (throttle.failed_count or 0) + 1
        throttle.updated_at = datetime.now(timezone.utc)
        if throttle.failed_count >= MAX_FAILED_ATTEMPTS:
            throttle.locked_until = now + LOCKOUT_SECONDS
        _audit(db, user.id if user else None, "platform.auth.failed",
               reason="Invalid credentials or not an active platform administrator")
        return JSONResponse({"detail": "Invalid platform administrator credentials."}, status_code=401)

    pol = _global_policy(db)
    mfa = db.get(UserMfa, user.id)
    if mfa and mfa.status == "enabled":
        if not body.mfa_code:
            _audit(db, user.id, "platform.mfa.challenge_required")
            return JSONResponse({"detail": "MFA code required.", "mfa_required": True}, status_code=401)
        if not _verify_mfa_or_recovery(db, user.id, mfa, body.mfa_code):
            if not throttle:
                throttle = PlatformLoginAttempt(key=email, failed_count=0)
                db.add(throttle)
            throttle.failed_count = (throttle.failed_count or 0) + 1
            throttle.updated_at = datetime.now(timezone.utc)
            if throttle.failed_count >= MAX_FAILED_ATTEMPTS:
                throttle.locked_until = now + LOCKOUT_SECONDS
            _audit(db, user.id, "platform.mfa.challenge_failed")
            return JSONResponse({"detail": "Invalid MFA or recovery code.", "mfa_required": True}, status_code=401)
    elif pol.get("require_platform_mfa"):
        _audit(db, user.id, "platform.mfa.required_not_enrolled")
        return JSONResponse({"detail": "MFA enrollment is required by platform policy.", "mfa_enrollment_required": True}, status_code=403)

    if throttle:
        db.delete(throttle)
    prev = db.get(PlatformSession, _digest(request.cookies.get(PLATFORM_COOKIE, "")))
    if prev:
        db.delete(prev)
    ua = (request.headers.get("User-Agent") or "")[:256]
    token = secrets.token_urlsafe(32)
    db.add(PlatformSession(
        digest=_digest(token), user_id=user.id, expires=now + PLATFORM_SESSION_SECONDS,
        device_label=parse_device_label(ua), user_agent=ua,
    ))
    _audit(db, user.id, "platform.auth.login", target_type="user", target_id=user.id)
    response.set_cookie(
        PLATFORM_COOKIE, token, httponly=True, samesite="strict", path="/api/platform",
        secure=os.getenv("APP_ENV", "development").strip().lower() == "production",
        max_age=PLATFORM_SESSION_SECONDS,
    )
    perms = sorted(db.scalars(select(PlatformRolePermission.permission).where(PlatformRolePermission.role == staff.role)))
    return {"id": str(user.id), "email": user.email, "role": staff.role, "permissions": perms}


@router.post("/auth/logout")
def platform_logout(db: DB, response: Response, session: Annotated[PlatformSession, Depends(current_platform_session)]):
    _audit(db, session.user_id, "platform.auth.logout", target_type="user", target_id=session.user_id)
    db.delete(session)
    response.delete_cookie(PLATFORM_COOKIE, path="/api/platform")
    return {"signed_out": True}


@router.get("/auth/me")
def platform_me(admin: Admin):
    return {
        "id": str(admin.user.id),
        "email": admin.user.email,
        "role": admin.staff.role,
        "permissions": sorted(admin.permissions),
    }


def _provider_status() -> dict:
    selected = os.getenv("TELEPHONY_PROVIDER", "").strip().lower()
    if not selected:
        return {"telephony": "not_configured", "mock": False, "live_calling_enabled": False}
    if selected == "mock":
        return {"telephony": "mock", "mock": True, "live_calling_enabled": False}
    return {"telephony": "unavailable", "mock": False, "live_calling_enabled": False}


def _storage_bytes() -> int | None:
    target = ROOT / "data" / "employee-calls"
    if not target.is_dir():
        return 0
    try:
        return sum(f.stat().st_size for f in target.rglob("*") if f.is_file())
    except OSError:
        return None


@router.get("/dashboard")
def platform_dashboard(admin: Admin, db: DB):
    admin.require("platform.dashboard")
    total_businesses = db.scalar(select(func.count()).select_from(Workspace)) or 0
    active_businesses = db.scalar(select(func.count()).select_from(Workspace).where(Workspace.active.is_(True))) or 0
    suspended_businesses = total_businesses - active_businesses
    registered_users = db.scalar(select(func.count()).select_from(User)) or 0
    total_employees = db.scalar(select(func.count()).select_from(Employee).where(Employee.archived.is_(False))) or 0
    published_employees = db.scalar(select(func.count()).select_from(Employee).where(
        Employee.archived.is_(False), Employee.status == "published")) or 0
    crm_contacts = db.scalar(select(func.count()).select_from(Contact).where(Contact.archived.is_(False))) or 0
    employee_calls = db.scalar(select(func.count()).select_from(EmployeeCallRecord)) or 0
    campaigns = db.scalar(select(func.count()).select_from(OutboundCampaign)) or 0
    mock_attempts = db.scalar(select(func.count()).select_from(TelephonyCallAttempt).where(
        TelephonyCallAttempt.provider == "mock")) or 0
    real_attempts = db.scalar(select(func.count()).select_from(TelephonyCallAttempt).where(
        TelephonyCallAttempt.provider != "mock")) or 0
    queued_attempts = db.scalar(select(func.count()).select_from(TelephonyCallAttempt).where(
        TelephonyCallAttempt.status.in_(("requested", "queued")))) or 0
    failed_attempts = db.scalar(select(func.count()).select_from(TelephonyCallAttempt).where(
        TelephonyCallAttempt.status == "failed")) or 0
    pending_handoffs = db.scalar(select(func.count()).select_from(EmployeeCallHandoff).where(
        EmployeeCallHandoff.status.in_(("requested", "queued")))) or 0
    failed_employee_calls = db.scalar(select(func.count()).select_from(EmployeeCallRecord).where(
        EmployeeCallRecord.session_status == "failed")) or 0
    recent_audit = [
        {"id": str(r.id), "occurred_at": r.occurred_at, "actor_id": str(r.actor_id) if r.actor_id else None,
         "event": r.event, "target_type": r.target_type, "workspace_id": str(r.workspace_id) if r.workspace_id else None,
         "reason": r.reason}
        for r in db.scalars(select(PlatformAudit).order_by(PlatformAudit.occurred_at.desc()).limit(10))
    ]
    return {
        "businesses": {"total": total_businesses, "active": active_businesses, "suspended": suspended_businesses},
        "users": {"registered": registered_users},
        "ai_employees": {"total": total_employees, "published": published_employees},
        "crm_contacts": crm_contacts,
        "calls": {
            "employee_calls": employee_calls,
            "failed_employee_calls": failed_employee_calls,
            "telephony_mock_attempts": mock_attempts,
            "telephony_real_attempts": real_attempts,
            "queued_attempts": queued_attempts,
            "failed_attempts": failed_attempts,
            "pending_handoffs": pending_handoffs,
        },
        "campaigns": {"total": campaigns},
        "revenue": None,
        "provider": _provider_status(),
        "database_health": "ok",
        "recent_audit": recent_audit,
        "error_summary": {
            "failed_telephony_attempts": failed_attempts,
            "failed_employee_calls": failed_employee_calls,
        },
    }


@router.get("/businesses")
def list_businesses(
    admin: Admin, db: DB,
    q: str = "", industry: str = "", status: str = "",
    limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
):
    admin.require("platform.businesses.read")
    stmt = select(Workspace)
    if q.strip():
        stmt = stmt.where(Workspace.name.ilike(f"%{q.strip()[:100]}%"))
    if industry.strip():
        stmt = stmt.where(Workspace.industry == industry.strip()[:80])
    if status == "active":
        stmt = stmt.where(Workspace.active.is_(True))
    elif status == "suspended":
        stmt = stmt.where(Workspace.active.is_(False))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = list(db.scalars(stmt.order_by(Workspace.name, Workspace.id).limit(limit).offset(offset)))
    items = []
    for ws in rows:
        owners = list(db.scalars(select(User.email).join(Membership, Membership.user_id == User.id).where(
            Membership.workspace_id == ws.id, Membership.role == "Owner", Membership.active.is_(True)).limit(3)))
        branch_count = db.scalar(select(func.count()).select_from(Branch).where(Branch.workspace_id == ws.id)) or 0
        member_count = db.scalar(select(func.count()).select_from(Membership).where(
            Membership.workspace_id == ws.id, Membership.active.is_(True))) or 0
        emp_count = db.scalar(select(func.count()).select_from(Employee).where(
            Employee.workspace_id == ws.id, Employee.archived.is_(False))) or 0
        items.append({
            "id": str(ws.id), "name": ws.name, "industry": ws.industry,
            "active": ws.active, "status": "active" if ws.active else "suspended",
            "suspension_reason": ws.suspension_reason, "suspended_at": ws.suspended_at,
            "owners": owners, "branches": branch_count, "members": member_count, "ai_employees": emp_count,
        })
    return {"total": total, "limit": limit, "offset": offset, "items": items}


@router.get("/businesses/{workspace_id}")
def business_detail(workspace_id: UUID, admin: Admin, db: DB):
    admin.require("platform.businesses.read")
    ws = db.get(Workspace, workspace_id)
    if not ws:
        raise HTTPException(404, "Business not found.")
    owners = list(db.scalars(select(User.email).join(Membership, Membership.user_id == User.id).where(
        Membership.workspace_id == ws.id, Membership.role == "Owner", Membership.active.is_(True))))
    branches = db.scalar(select(func.count()).select_from(Branch).where(Branch.workspace_id == ws.id)) or 0
    members = db.scalar(select(func.count()).select_from(Membership).where(Membership.workspace_id == ws.id, Membership.active.is_(True))) or 0
    employees = db.scalar(select(func.count()).select_from(Employee).where(Employee.workspace_id == ws.id, Employee.archived.is_(False))) or 0
    contacts = db.scalar(select(func.count()).select_from(Contact).where(Contact.workspace_id == ws.id, Contact.archived.is_(False))) or 0
    calls = db.scalar(select(func.count()).select_from(EmployeeCallRecord).where(EmployeeCallRecord.workspace_id == ws.id)) or 0
    history = [
        {"id": str(a.id), "occurred_at": a.occurred_at, "event": a.event, "reason": a.reason,
         "actor_id": str(a.actor_id) if a.actor_id else None}
        for a in db.scalars(select(PlatformAudit).where(PlatformAudit.workspace_id == ws.id)
                            .order_by(PlatformAudit.occurred_at.desc()).limit(30))
    ]
    return {
        "id": str(ws.id), "name": ws.name, "industry": ws.industry,
        "active": ws.active, "status": "active" if ws.active else "suspended",
        "suspension_reason": ws.suspension_reason, "suspended_at": ws.suspended_at,
        "admin_notes": ws.admin_notes, "owners": owners,
        "counts": {"branches": branches, "members": members, "ai_employees": employees,
                   "contacts": contacts, "employee_calls": calls},
        "usage": {"revenue": None, "provider_cost": None},
        "history": history,
    }


@router.patch("/businesses/{workspace_id}/status")
def update_business_status(workspace_id: UUID, body: BusinessStatusUpdate, admin: Admin, db: DB):
    admin.require("platform.businesses.manage")
    ws = db.get(Workspace, workspace_id)
    if not ws:
        raise HTTPException(404, "Business not found.")
    if body.status == "suspended" and not body.reason.strip():
        raise HTTPException(422, "Provide a suspension reason.")
    was_active = ws.active
    if body.status == "suspended":
        ws.active = False
        ws.suspension_reason = body.reason.strip()
        ws.suspended_at = datetime.now(timezone.utc)
        event = "business.suspended"
    else:
        ws.active = True
        ws.suspension_reason = None
        ws.suspended_at = None
        event = "business.reactivated" if not was_active else "business.activated"
    _audit(db, admin.user.id, event, target_type="workspace", target_id=ws.id,
           workspace_id=ws.id, reason=body.reason.strip() or None)
    return {"id": str(ws.id), "active": ws.active, "status": body.status,
            "suspension_reason": ws.suspension_reason, "suspended_at": ws.suspended_at}


@router.patch("/businesses/{workspace_id}/notes")
def update_business_notes(workspace_id: UUID, body: NotesUpdate, admin: Admin, db: DB):
    admin.require("platform.businesses.manage")
    ws = db.get(Workspace, workspace_id)
    if not ws:
        raise HTTPException(404, "Business not found.")
    ws.admin_notes = body.notes
    _audit(db, admin.user.id, "business.notes.updated", target_type="workspace",
           target_id=ws.id, workspace_id=ws.id)
    return {"id": str(ws.id), "admin_notes": ws.admin_notes}


@router.get("/users")
def list_users(
    admin: Admin, db: DB,
    q: str = "", active: bool | None = None,
    limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
):
    admin.require("platform.users.read")
    stmt = select(User)
    if q.strip():
        stmt = stmt.where(User.email.ilike(f"%{q.strip()[:100]}%"))
    if active is not None:
        stmt = stmt.where(User.active.is_(active))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = list(db.scalars(stmt.order_by(User.email, User.id).limit(limit).offset(offset)))
    items = []
    for u in rows:
        memberships = [
            {"workspace_id": str(m.workspace_id), "role": m.role, "active": m.active}
            for m in db.scalars(select(Membership).where(Membership.user_id == u.id))
        ]
        staff = db.get(Staff, u.id)
        items.append({
            "id": str(u.id), "email": u.email, "active": u.active,
            "platform_role": staff.role if (staff and staff.active) else None,
            "memberships": memberships,
        })
    return {"total": total, "limit": limit, "offset": offset, "items": items}


@router.patch("/users/{user_id}/status")
def update_user_status(user_id: UUID, body: UserStatusUpdate, admin: Admin, db: DB):
    admin.require("platform.users.manage")
    if user_id == admin.user.id and not body.active:
        raise HTTPException(403, "Administrators cannot disable their own account.")
    u = db.get(User, user_id)
    if not u:
        raise HTTPException(404, "User not found.")
    u.active = body.active
    if not body.active:
        db.execute(delete(LoginSession).where(LoginSession.user_id == user_id))
        db.execute(delete(PlatformSession).where(PlatformSession.user_id == user_id))
    _audit(db, admin.user.id, "user.enabled" if body.active else "user.disabled",
           target_type="user", target_id=u.id, reason=body.reason or None)
    return {"id": str(u.id), "active": u.active}


@router.post("/users/{user_id}/revoke-sessions")
def revoke_user_sessions(user_id: UUID, admin: Admin, db: DB):
    admin.require("platform.users.manage")
    u = db.get(User, user_id)
    if not u:
        raise HTTPException(404, "User not found.")
    biz_deleted = db.execute(delete(LoginSession).where(LoginSession.user_id == user_id)).rowcount or 0
    plat_deleted = db.execute(delete(PlatformSession).where(PlatformSession.user_id == user_id)).rowcount or 0
    _audit(db, admin.user.id, "user.sessions.revoked", target_type="user", target_id=u.id,
           details={"business_sessions": biz_deleted, "platform_sessions": plat_deleted})
    return {"revoked": True, "business_sessions": biz_deleted, "platform_sessions": plat_deleted}


@router.get("/employees")
def list_platform_employees(admin: Admin, db: DB, limit: int = Query(100, ge=1, le=200)):
    admin.require("platform.employees.read")
    rows = db.execute(select(Employee, Workspace.name).join(
        Workspace, Workspace.id == Employee.workspace_id
    ).where(Employee.archived.is_(False)).order_by(Employee.updated_at.desc()).limit(limit)).all()
    items = []
    for emp, ws_name in rows:
        cfg = emp.draft_config or {}
        call_count = db.scalar(select(func.count()).select_from(EmployeeCallRecord).where(
            EmployeeCallRecord.workspace_id == emp.workspace_id,
            EmployeeCallRecord.employee_id == emp.id)) or 0
        fail_count = db.scalar(select(func.count()).select_from(EmployeeCallRecord).where(
            EmployeeCallRecord.workspace_id == emp.workspace_id,
            EmployeeCallRecord.employee_id == emp.id,
            EmployeeCallRecord.session_status == "failed")) or 0
        ver = db.get(EmployeeVersion, (emp.workspace_id, emp.current_version_id)) if emp.current_version_id else None
        items.append({
            "id": str(emp.id), "workspace_id": str(emp.workspace_id), "workspace_name": ws_name,
            "name": emp.name, "status": emp.status,
            "published_version": ver.version if ver else None,
            "voice_provider": cfg.get("voice_provider"), "voice_id": cfg.get("voice_id"),
            "languages": cfg.get("supported_languages", []),
            "call_volume": call_count, "failures": fail_count,
        })
    return {"items": items}


@router.patch("/employees/{workspace_id}/{employee_id}/suspend")
def suspend_platform_employee(workspace_id: UUID, employee_id: UUID, body: EmployeeSuspendUpdate, admin: Admin, db: DB):
    admin.require("platform.employees.manage")
    emp = db.get(Employee, (workspace_id, employee_id))
    if not emp or emp.archived:
        raise HTTPException(404, "AI employee not found.")
    emp.status = "paused"
    _audit(db, admin.user.id, "employee.suspended", target_type="ai_employee",
           target_id=emp.id, workspace_id=workspace_id, reason=body.reason)
    return {"id": str(emp.id), "status": emp.status}


@router.get("/telephony")
def telephony_operations(admin: Admin, db: DB):
    admin.require("platform.telephony.read")
    numbers = [
        {"id": str(n.id), "workspace_id": str(n.workspace_id), "e164": n.e164,
         "provider": n.provider, "verification_status": n.verification_status,
         "enabled": n.enabled, "inbound": n.inbound_enabled, "outbound": n.outbound_enabled}
        for n in db.scalars(select(BusinessPhoneNumber).order_by(BusinessPhoneNumber.created_at.desc()).limit(100))
    ]
    attempts = [
        {"id": str(a.id), "workspace_id": str(a.workspace_id), "direction": a.direction,
         "status": a.status, "provider": a.provider, "mock": a.provider == "mock",
         "requested_at": a.requested_at, "error_category": a.error_category}
        for a in db.scalars(select(TelephonyCallAttempt).order_by(TelephonyCallAttempt.requested_at.desc()).limit(100))
    ]
    campaigns = [
        {"id": str(c.id), "workspace_id": str(c.workspace_id), "name": c.name,
         "state": c.state, "max_attempts": c.max_attempts, "created_at": c.created_at}
        for c in db.scalars(select(OutboundCampaign).order_by(OutboundCampaign.created_at.desc()).limit(100))
    ]
    handoffs = [
        {"id": str(h.id), "workspace_id": str(h.workspace_id), "call_id": str(h.call_id),
         "status": h.status, "requested_at": h.requested_at}
        for h in db.scalars(select(EmployeeCallHandoff).order_by(EmployeeCallHandoff.requested_at.desc()).limit(100))
    ]
    return {
        "provider": _provider_status(),
        "numbers": numbers,
        "call_attempts": attempts,
        "campaigns": campaigns,
        "handoffs": handoffs,
    }


@router.get("/health")
def system_health(admin: Admin, db: DB):
    admin.require("platform.health.read")
    revision = db.scalar(text("SELECT version_num FROM alembic_version"))
    failed_calls = db.scalar(select(func.count()).select_from(TelephonyCallAttempt).where(
        TelephonyCallAttempt.status == "failed")) or 0
    queued_calls = db.scalar(select(func.count()).select_from(TelephonyCallAttempt).where(
        TelephonyCallAttempt.status.in_(("requested", "queued")))) or 0
    return {
        "app_status": "ok",
        "app_version": APP_VERSION,
        "database_connectivity": "ok",
        "migration_revision": revision,
        **_worker_health_summary(db, queued_calls, failed_calls),
        "storage_bytes": _storage_bytes(),
        "provider": _provider_status(),
        "recent_errors": [],
    }


@router.get("/features")
def list_features(admin: Admin, db: DB, workspace_id: UUID | None = None):
    admin.require("platform.features.read")
    defaults = [
        {"feature_key": f.feature_key, "enabled": f.enabled, "description": f.description, "updated_at": f.updated_at}
        for f in db.scalars(select(FeatureDefault).order_by(FeatureDefault.feature_key))
    ]
    stmt = select(WorkspaceFeature)
    if workspace_id:
        stmt = stmt.where(WorkspaceFeature.workspace_id == workspace_id)
    overrides = [
        {"workspace_id": str(o.workspace_id), "feature_key": o.feature_key,
         "enabled": o.enabled, "updated_at": o.updated_at}
        for o in db.scalars(stmt.order_by(WorkspaceFeature.workspace_id, WorkspaceFeature.feature_key))
    ]
    return {"defaults": defaults, "overrides": overrides}


@router.patch("/features/defaults/{feature_key}")
def update_feature_default(feature_key: str, body: FeatureUpdate, admin: Admin, db: DB):
    admin.require("platform.features.manage")
    feat = db.get(FeatureDefault, feature_key)
    if not feat:
        raise HTTPException(404, "Feature not found.")
    if feature_key == "future_integrations" and body.enabled:
        raise HTTPException(409, "External integrations are not implemented and cannot be enabled.")
    feat.enabled = body.enabled
    feat.updated_at = datetime.now(timezone.utc)
    _audit(db, admin.user.id, "feature.default.updated", target_type="feature",
           reason=body.reason or None, details={"feature_key": feature_key, "enabled": body.enabled})
    return {"feature_key": feat.feature_key, "enabled": feat.enabled}


@router.put("/features/workspaces/{workspace_id}/{feature_key}")
def set_workspace_feature(workspace_id: UUID, feature_key: str, body: FeatureUpdate, admin: Admin, db: DB):
    admin.require("platform.features.manage")
    if not db.get(Workspace, workspace_id):
        raise HTTPException(404, "Business not found.")
    if not db.get(FeatureDefault, feature_key):
        raise HTTPException(404, "Feature not found.")
    if feature_key == "future_integrations" and body.enabled:
        raise HTTPException(409, "External integrations are not implemented and cannot be enabled.")
    override = db.get(WorkspaceFeature, (workspace_id, feature_key))
    if not override:
        override = WorkspaceFeature(workspace_id=workspace_id, feature_key=feature_key,
                                    enabled=body.enabled, updated_by=admin.user.id)
        db.add(override)
    else:
        override.enabled = body.enabled
        override.updated_by = admin.user.id
        override.updated_at = datetime.now(timezone.utc)
    _audit(db, admin.user.id, "feature.override.updated", target_type="feature",
           workspace_id=workspace_id, reason=body.reason or None,
           details={"feature_key": feature_key, "enabled": body.enabled})
    return {"workspace_id": str(workspace_id), "feature_key": feature_key, "enabled": override.enabled}


@router.get("/audit")
def list_audit(
    admin: Admin, db: DB,
    actor_id: UUID | None = None, workspace_id: UUID | None = None,
    event: str = "", limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
):
    admin.require("platform.audit.read")
    stmt = select(PlatformAudit)
    if actor_id:
        stmt = stmt.where(PlatformAudit.actor_id == actor_id)
    if workspace_id:
        stmt = stmt.where(PlatformAudit.workspace_id == workspace_id)
    if event.strip():
        stmt = stmt.where(PlatformAudit.event.ilike(f"%{event.strip()[:80]}%"))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = list(db.scalars(stmt.order_by(PlatformAudit.occurred_at.desc()).limit(limit).offset(offset)))
    return {
        "total": total, "limit": limit, "offset": offset,
        "items": [
            {"id": str(r.id), "occurred_at": r.occurred_at,
             "actor_id": str(r.actor_id) if r.actor_id else None,
             "event": r.event, "target_type": r.target_type,
             "target_id": str(r.target_id) if r.target_id else None,
             "workspace_id": str(r.workspace_id) if r.workspace_id else None,
             "reason": r.reason, "details": r.details}
            for r in rows
        ],
    }


@router.get("/settings")
def platform_settings(admin: Admin, db: DB):
    admin.require("platform.settings.read")
    roles = {}
    for row in db.scalars(select(PlatformRolePermission)):
        roles.setdefault(row.role, []).append(row.permission)
    return {
        "app_env": os.getenv("APP_ENV", "development"),
        "database_mode": os.getenv("DATABASE_MODE", "local"),
        "default_voice": "te-in-csagent-5",
        "provider": _provider_status(),
        "roles": {k: sorted(v) for k, v in sorted(roles.items())},
    }


def _worker_health_summary(db: Session, queued_calls: int, failed_calls: int) -> dict:
    """Derive honest aggregate worker health from worker_heartbeats (no tenant payload leakage)."""
    rows = db.execute(text("""
        SELECT health_status, active_jobs, failed_jobs, queue_depth,
               EXTRACT(EPOCH FROM (now() - last_heartbeat)) AS age_seconds
        FROM worker_heartbeats
        ORDER BY last_heartbeat DESC LIMIT 50
    """)).mappings().all()
    wf_queued = int(db.scalar(text("SELECT count(*) FROM wf_jobs WHERE status='queued'")) or 0)
    wf_failed = int(db.scalar(text("SELECT count(*) FROM wf_jobs WHERE status IN ('failed','dead_letter')")) or 0)
    if not rows:
        return {
            "worker_heartbeat": "unavailable",
            "workers_online": 0,
            "workers_stale": 0,
            "pending_jobs": queued_calls + wf_queued,
            "failed_jobs": failed_calls + wf_failed,
        }
    online = 0
    stale = 0
    overall = "OFFLINE"
    for r in rows:
        age = float(r["age_seconds"] or 9999)
        hs = r["health_status"]
        if hs == "OFFLINE" or age > 120:
            continue
        if age > 30:
            stale += 1
            if overall == "OFFLINE":
                overall = "STALE"
        else:
            online += 1
            if hs == "DEGRADED":
                overall = "DEGRADED"
            elif hs == "BUSY" and overall not in {"DEGRADED"}:
                overall = "BUSY"
            elif overall in {"OFFLINE", "STALE"}:
                overall = hs
    return {
        "worker_heartbeat": overall,
        "workers_online": online,
        "workers_stale": stale,
        "pending_jobs": queued_calls + wf_queued,
        "failed_jobs": failed_calls + wf_failed,
    }


def is_feature_enabled(db: Session, workspace_id: UUID, feature_key: str) -> bool:
    """Reusable server-side entitlement check (override > default)."""
    override = db.get(WorkspaceFeature, (workspace_id, feature_key))
    if override is not None:
        return bool(override.enabled)
    default = db.get(FeatureDefault, feature_key)
    return True if default is None else bool(default.enabled)


@router.get("/operations/summary")
def operations_summary(admin: Admin, db: DB):
    """Aggregate knowledge & operations metrics (no sensitive customer or medical content)."""
    admin.require("platform.health.read")
    knowledge_bytes = db.scalar(text("SELECT coalesce(sum(file_size_bytes), 0) FROM ai_knowledge_sources")) or 0
    knowledge_failed = db.scalar(text("SELECT count(*) FROM ai_knowledge_sources WHERE status IN ('FAILED','PARTIALLY_PROCESSED')")) or 0
    catalog_count = db.scalar(text("SELECT count(*) FROM ops_catalog_items WHERE archived=false")) or 0
    resource_count = db.scalar(text("SELECT count(*) FROM ops_resources WHERE archived=false")) or 0
    appt_total = db.scalar(text("SELECT count(*) FROM ops_appointments")) or 0
    appt_failed = db.scalar(text("SELECT count(*) FROM ops_appointments WHERE status IN ('FAILED','EXPIRED')")) or 0
    wf_total = db.scalar(text("SELECT count(*) FROM wf_definitions WHERE archived=false")) or 0
    wf_runs_total = db.scalar(text("SELECT count(*) FROM wf_runs")) or 0
    wf_blocked = db.scalar(text("SELECT count(*) FROM wf_runs WHERE status='provider_blocked'")) or 0
    voice_profiles = db.scalar(text("SELECT count(*) FROM employee_voice_profiles")) or 0
    return {
        "knowledge_storage_bytes": int(knowledge_bytes),
        "knowledge_processing_issues": int(knowledge_failed),
        "catalog_items": int(catalog_count),
        "resources": int(resource_count),
        "appointments_total": int(appt_total),
        "appointments_failed_or_expired": int(appt_failed),
        "workflows_total": int(wf_total),
        "workflow_runs_total": int(wf_runs_total),
        "workflow_runs_provider_blocked": int(wf_blocked),
        "voice_profiles_configured": int(voice_profiles),
        "comm_channels": int(db.scalar(text("SELECT count(*) FROM comm_channel_accounts")) or 0),
        "comm_conversations": int(db.scalar(text("SELECT count(*) FROM comm_conversations")) or 0),
        "comm_messages_total": int(db.scalar(text("SELECT count(*) FROM comm_messages")) or 0),
        "comm_messages_failed": int(db.scalar(text("SELECT count(*) FROM comm_messages WHERE delivery_status IN ('failed','provider_blocked')")) or 0),
        "integration_connections": int(db.scalar(text("SELECT count(*) FROM int_connections")) or 0),
        "integration_webhooks": int(db.scalar(text("SELECT count(*) FROM int_webhooks")) or 0),
        "integration_sync_jobs": int(db.scalar(text("SELECT count(*) FROM int_sync_jobs")) or 0),
        "telephony_active_leases": int(db.scalar(text("SELECT count(*) FROM tel_capacity_leases WHERE status='active'")) or 0),
        "telephony_active_transfers": int(db.scalar(text("SELECT count(*) FROM tel_call_transfers WHERE state NOT IN ('COMPLETED','FAILED','CANCELLED')")) or 0),
        "bi_saved_reports": int(db.scalar(text("SELECT count(*) FROM bi_saved_reports WHERE archived=false")) or 0),
        "intel_analyses": int(db.scalar(text("SELECT count(*) FROM intel_analyses")) or 0),
        "intel_knowledge_gaps": int(db.scalar(text("SELECT count(*) FROM intel_knowledge_gaps WHERE status='open'")) or 0),
        "intel_experiments": int(db.scalar(text("SELECT count(*) FROM intel_experiments")) or 0),
    }
