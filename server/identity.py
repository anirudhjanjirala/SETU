"""Local credential verification and opaque, revocable browser sessions."""

import hashlib
import os
import secrets
import time
from datetime import datetime, timedelta, timezone
from typing import Annotated, Protocol
from uuid import UUID

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, EmailStr, Field, SecretStr
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from server.database import scope, transaction
from server.models import IdentityAudit, LoginSession, PlatformLoginAttempt, User
from server.security_crypto import (
    EncryptionKeyMissingError,
    build_otpauth_uri,
    decrypt_secret,
    encrypt_secret,
    generate_recovery_codes,
    generate_totp_secret,
    hash_recovery_code,
    parse_device_label,
    verify_totp,
)
from server.security_models import (
    AuthPolicy,
    DevEmailOutbox,
    UserAuthToken,
    UserMfa,
    UserMfaRecoveryCode,
)
from server.ws_registry import registry as ws_registry
from server.coordination import publish_revocation

DB = Annotated[Session, Depends(transaction, scope="function")]
SESSION_SECONDS = 8 * 3600
COOKIE = "voice_session"


class IdentityProvider(Protocol):
    def verify(self, db: Session, email: str, password: str) -> User | None: ...


class LocalCredentials:
    def __init__(self):
        self.hasher = PasswordHasher()
        self.dummy = self.hasher.hash(secrets.token_urlsafe())

    def verify(self, db: Session, email: str, password: str) -> User | None:
        user = db.scalar(select(User).where(User.email == email))
        try:
            self.hasher.verify(user.password_hash if user else self.dummy, password)
        except (InvalidHashError, VerificationError):
            return None
        return user if user and user.active else None


local = LocalCredentials()
provider: IdentityProvider = local


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: EmailStr
    password: SecretStr
    mfa_code: str | None = Field(default=None, max_length=32)


class PasswordChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    current_password: SecretStr
    new_password: SecretStr


class MfaReauthBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    current_password: SecretStr


class MfaCodeBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(min_length=6, max_length=32)


class EmailTokenBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(min_length=16, max_length=256)


class ForgotPasswordBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: EmailStr


class ResetPasswordBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(min_length=16, max_length=256)
    new_password: SecretStr


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _is_dev_or_test() -> bool:
    return os.getenv("APP_ENV", "development").strip().lower() in {"development", "testing"}


def _global_policy(db: Session) -> dict:
    row = db.get(AuthPolicy, "global")
    defaults = {
        "max_failed_attempts": 5,
        "lockout_seconds": 900,
        "session_ttl_minutes": 480,
        "idle_timeout_minutes": 120,
        "max_active_sessions": 10,
        "reauth_window_minutes": 15,
        "recovery_ttl_minutes": 30,
        "verify_ttl_minutes": 60,
        "resend_cooldown_seconds": 60,
        "require_platform_mfa": False,
    }
    if row and isinstance(row.config, dict):
        defaults.update(row.config)
    return defaults


def _verify_mfa_or_recovery(db: Session, user_id: UUID, mfa: UserMfa, code: str) -> bool:
    if not code:
        return False
    # Try TOTP first
    if mfa.totp_secret_enc:
        try:
            secret = decrypt_secret(mfa.totp_secret_enc)
            step = verify_totp(secret, code, last_used_step=mfa.last_used_step)
            if step is not None:
                mfa.last_used_step = step
                mfa.updated_at = _now()
                return True
        except (EncryptionKeyMissingError, ValueError):
            pass
    # Try single-use recovery code
    code_h = hash_recovery_code(code)
    rec = db.scalar(select(UserMfaRecoveryCode).where(
        UserMfaRecoveryCode.user_id == user_id,
        UserMfaRecoveryCode.code_hash == code_h,
        UserMfaRecoveryCode.used_at.is_(None),
    ))
    if rec:
        rec.used_at = _now()
        db.add(IdentityAudit(actor_id=user_id, event="mfa.recovery_code_used"))
        return True
    return False


def protect_write(request: Request):
    if request.method not in {"GET", "HEAD"} and request.headers.get("X-Workspace-Request") != "1":
        raise HTTPException(403, "Missing application request header.")


router = APIRouter(prefix="/api/v1/auth", dependencies=[Depends(protect_write)])


def digest(token: str):
    return hashlib.sha256(token.encode()).hexdigest()


def current_session(request: Request, db: DB):
    session = db.get(LoginSession, digest(request.cookies.get(COOKIE, "")))
    if not session or session.revoked_at is not None or session.expires <= time.time():
        raise HTTPException(401, "Sign in required.")
    pol = _global_policy(db)
    idle_seconds = max(300, int(pol.get("idle_timeout_minutes", 120)) * 60)
    if session.last_active_at and (_now() - session.last_active_at).total_seconds() > idle_seconds:
        session.revoked_at = _now()
        session.revoked_reason = "idle_timeout"
        session.expires = int(time.time())
        raise HTTPException(401, "Session expired due to inactivity.")
    user = db.get(User, session.user_id)
    if not user or not user.active:
        raise HTTPException(401, "Sign in required.")
    session.last_active_at = _now()
    scope(db, "app.user_id", user.id)
    return session


def current_user(db: DB, session: Annotated[LoginSession, Depends(current_session)]):
    return db.get(User, session.user_id)


Actor = Annotated[User, Depends(current_user)]


@router.post("/register", status_code=201)
def register(body: Credentials, db: DB):
    password = body.password.get_secret_value()
    if not 12 <= len(password) <= 256:
        raise HTTPException(422, "Password must have 12 to 256 characters.")
    user = User(email=body.email.casefold(), password_hash=local.hasher.hash(password))
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        raise HTTPException(409, "Unable to register this account.") from None
    return {"id": user.id}


@router.post("/login")
def login(body: Credentials, db: DB, request: Request, response: Response):
    email = body.email.casefold()
    pol = _global_policy(db)
    max_attempts = max(3, int(pol.get("max_failed_attempts", 5)))
    lockout_secs = max(60, int(pol.get("lockout_seconds", 900)))
    now_ts = int(time.time())
    throttle_key = f"biz:{email}"[:320]
    throttle = db.get(PlatformLoginAttempt, throttle_key)
    if throttle and throttle.locked_until and throttle.locked_until > now_ts:
        db.add(IdentityAudit(event="login.throttled"))
        raise HTTPException(429, "Too many failed attempts. Try again later.")

    def _record_failure(actor_id: UUID | None = None, event_name: str = "login.failed") -> None:
        nonlocal throttle
        if not throttle:
            throttle = PlatformLoginAttempt(key=throttle_key, failed_count=0)
            db.add(throttle)
        throttle.failed_count = (throttle.failed_count or 0) + 1
        throttle.updated_at = _now()
        if throttle.failed_count >= max_attempts:
            throttle.locked_until = now_ts + lockout_secs
        db.add(IdentityAudit(actor_id=actor_id, event=event_name))

    password = body.password.get_secret_value()
    user = provider.verify(db, email, password) if len(password) <= 256 else None
    if not user:
        _record_failure(None, "login.failed")
        return JSONResponse({"detail": "Invalid credentials or inactive account."}, status_code=401)
    # MFA challenge check if enabled
    mfa = db.get(UserMfa, user.id)
    if mfa and mfa.status == "enabled":
        if not body.mfa_code:
            db.add(IdentityAudit(actor_id=user.id, event="mfa.challenge_required"))
            return JSONResponse({"detail": "MFA code required.", "mfa_required": True}, status_code=401)
        if not _verify_mfa_or_recovery(db, user.id, mfa, body.mfa_code):
            _record_failure(user.id, "mfa.challenge_failed")
            return JSONResponse({"detail": "Invalid MFA or recovery code.", "mfa_required": True}, status_code=401)
    if throttle:
        db.delete(throttle)
    previous = db.get(LoginSession, digest(request.cookies.get(COOKIE, "")))
    if previous:
        db.delete(previous)
    ttl = max(60, int(pol.get("session_ttl_minutes", 480)) * 60)
    max_sessions = max(1, int(pol.get("max_active_sessions", 10)))
    active_sessions = db.scalars(
        select(LoginSession)
        .where(LoginSession.user_id == user.id, LoginSession.revoked_at.is_(None), LoginSession.expires > now_ts)
        .order_by(LoginSession.last_active_at.desc())
    ).all()
    if len(active_sessions) >= max_sessions:
        for old_sess in active_sessions[max_sessions - 1 :]:
            old_sess.revoked_at = _now()
            old_sess.revoked_reason = "max_sessions_exceeded"
            old_sess.expires = now_ts
            publish_revocation(db, scope="session", session_digest=old_sess.digest, reason="max_sessions_exceeded")
            ws_registry.revoke_session(old_sess.digest, "max_sessions_exceeded")
    ua = (request.headers.get("User-Agent") or "")[:256]
    token = secrets.token_urlsafe(32)
    sess = LoginSession(
        digest=digest(token),
        user_id=user.id,
        expires=now_ts + ttl,
        created_at=_now(),
        last_active_at=_now(),
        device_label=parse_device_label(ua),
        user_agent=ua,
    )
    db.add(sess)
    db.add(IdentityAudit(actor_id=user.id, event="login.success"))
    response.set_cookie(COOKIE, token, httponly=True, samesite="strict", path="/api",
                        secure=os.getenv("APP_ENV", "development").strip().lower() == "production",
                        max_age=ttl)
    return {"id": user.id, "session_id": str(sess.public_id)}


@router.get("/me")
def me(actor: Actor):
    return {"id": actor.id, "email": actor.email}


@router.get("/security/status")
def security_status(actor: Actor, db: DB):
    mfa = db.get(UserMfa, actor.id)
    return {
        "email": actor.email,
        "email_verified": bool(actor.email_verified),
        "email_verified_at": actor.email_verified_at.isoformat() if actor.email_verified_at else None,
        "password_changed_at": actor.password_changed_at.isoformat() if actor.password_changed_at else None,
        "mfa_status": mfa.status if mfa else "disabled",
    }


@router.get("/sessions")
def list_sessions(db: DB, session: Annotated[LoginSession, Depends(current_session)]):
    rows = db.scalars(
        select(LoginSession)
        .where(LoginSession.user_id == session.user_id)
        .order_by(LoginSession.last_active_at.desc())
        .limit(50)
    ).all()
    now = time.time()
    return {
        "sessions": [
            {
                "id": str(r.public_id),
                "is_current": r.digest == session.digest,
                "device_label": r.device_label or "Unknown device",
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
def revoke_single_session(public_id: UUID, db: DB, session: Annotated[LoginSession, Depends(current_session)]):
    target = db.scalar(select(LoginSession).where(
        LoginSession.public_id == public_id,
        LoginSession.user_id == session.user_id,
    ))
    if not target:
        raise HTTPException(404, "Session not found.")
    if target.revoked_at is None:
        target.revoked_at = _now()
        target.revoked_reason = "user_revoked"
        target.expires = int(time.time())
        db.add(IdentityAudit(actor_id=session.user_id, event="session.revoked"))
        publish_revocation(db, scope="session", session_digest=target.digest, reason="session_revoked")
        ws_registry.revoke_session(target.digest, "session_revoked")
    return {"revoked": True, "id": str(public_id), "is_current": target.digest == session.digest}


@router.post("/sessions/revoke-all")
def revoke_all_sessions(db: DB, response: Response, session: Annotated[LoginSession, Depends(current_session)]):
    now = _now()
    now_ts = int(time.time())
    rows = db.scalars(select(LoginSession).where(LoginSession.user_id == session.user_id)).all()
    for r in rows:
        if r.revoked_at is None:
            r.revoked_at = now
            r.revoked_reason = "logout_all"
            r.expires = now_ts
    db.add(IdentityAudit(actor_id=session.user_id, event="sessions.all_revoked"))
    publish_revocation(db, scope="user", user_id=session.user_id, reason="logout_all")
    ws_registry.revoke_user(session.user_id, reason="logout_all")
    response.delete_cookie(COOKIE, path="/api")
    return {"revoked": True, "count": len(rows)}


@router.post("/logout")
def logout(db: DB, response: Response, session: Annotated[LoginSession, Depends(current_session)]):
    publish_revocation(db, scope="session", session_digest=session.digest, reason="logout")
    ws_registry.revoke_session(session.digest, "logout")
    db.delete(session)
    response.delete_cookie(COOKIE, path="/api")
    return {"signed_out": True}


@router.post("/sessions/revoke-others")
def revoke_other_sessions(db: DB, session: Annotated[LoginSession, Depends(current_session)]):
    """Revoke this user's other business sessions without exposing session identifiers."""
    db.execute(delete(LoginSession).where(
        LoginSession.user_id == session.user_id,
        LoginSession.digest != session.digest,
    ))
    db.add(IdentityAudit(actor_id=session.user_id, event="sessions.others_revoked"))
    publish_revocation(db, scope="user", user_id=session.user_id, keep_session_digest=session.digest, reason="others_revoked")
    ws_registry.revoke_user(session.user_id, keep_session_digest=session.digest, reason="others_revoked")
    return {"revoked": True}


@router.post("/password/change")
def change_password(body: PasswordChange, db: DB,
                    session: Annotated[LoginSession, Depends(current_session)]):
    new_password = body.new_password.get_secret_value()
    if not 12 <= len(new_password) <= 256:
        raise HTTPException(422, "Password must have 12 to 256 characters.")
    user = db.get(User, session.user_id)
    try:
        local.hasher.verify(user.password_hash, body.current_password.get_secret_value())
    except (InvalidHashError, VerificationError):
        raise HTTPException(401, "Current password is incorrect.") from None
    user.password_hash = local.hasher.hash(new_password)
    user.password_changed_at = _now()
    db.execute(delete(LoginSession).where(LoginSession.user_id == user.id,
                                          LoginSession.digest != session.digest))
    db.add(IdentityAudit(actor_id=user.id, event="password.changed"))
    publish_revocation(db, scope="user", user_id=user.id, keep_session_digest=session.digest, reason="password_changed")
    ws_registry.revoke_user(user.id, keep_session_digest=session.digest, reason="password_changed")
    return {"changed": True}


# --- MFA (RFC 6238 TOTP + single-use recovery codes) ---

@router.get("/mfa/status")
def mfa_status(db: DB, actor: Actor):
    mfa = db.get(UserMfa, actor.id)
    remaining_codes = db.query(UserMfaRecoveryCode).filter(
        UserMfaRecoveryCode.user_id == actor.id,
        UserMfaRecoveryCode.used_at.is_(None),
    ).count()
    return {
        "status": mfa.status if mfa else "disabled",
        "enrolled_at": mfa.enrolled_at.isoformat() if mfa and mfa.enrolled_at else None,
        "verified_at": mfa.verified_at.isoformat() if mfa and mfa.verified_at else None,
        "remaining_recovery_codes": remaining_codes,
    }


@router.post("/mfa/enroll")
def mfa_enroll(body: MfaReauthBody, db: DB, actor: Actor):
    try:
        local.hasher.verify(actor.password_hash, body.current_password.get_secret_value())
    except (InvalidHashError, VerificationError):
        raise HTTPException(401, "Current password is incorrect.") from None
    secret = generate_totp_secret()
    try:
        secret_enc = encrypt_secret(secret)
    except EncryptionKeyMissingError as exc:
        raise HTTPException(503, str(exc)) from None
    mfa = db.get(UserMfa, actor.id)
    if not mfa:
        mfa = UserMfa(user_id=actor.id)
        db.add(mfa)
    mfa.status = "pending"
    mfa.totp_secret_enc = secret_enc
    mfa.enrolled_at = _now()
    mfa.pending_expires_at = _now() + timedelta(minutes=15)
    mfa.updated_at = _now()
    db.add(IdentityAudit(actor_id=actor.id, event="mfa.enroll_started"))
    return {
        "status": "pending",
        "manual_secret": secret,
        "otpauth_uri": build_otpauth_uri(secret, actor.email),
        "expires_at": mfa.pending_expires_at.isoformat(),
    }


@router.post("/mfa/verify")
def mfa_verify(body: MfaCodeBody, db: DB, actor: Actor):
    mfa = db.get(UserMfa, actor.id)
    if not mfa or mfa.status != "pending" or not mfa.totp_secret_enc:
        raise HTTPException(409, "No pending MFA enrollment.")
    if mfa.pending_expires_at and mfa.pending_expires_at < _now():
        mfa.status = "expired"
        raise HTTPException(410, "MFA enrollment expired. Start again.")
    try:
        secret = decrypt_secret(mfa.totp_secret_enc)
    except EncryptionKeyMissingError as exc:
        raise HTTPException(503, str(exc)) from None
    step = verify_totp(secret, body.code)
    if step is None:
        raise HTTPException(422, "Invalid verification code.")
    mfa.status = "enabled"
    mfa.verified_at = _now()
    mfa.last_used_step = step
    mfa.pending_expires_at = None
    mfa.updated_at = _now()
    db.execute(delete(UserMfaRecoveryCode).where(UserMfaRecoveryCode.user_id == actor.id))
    plain_codes = generate_recovery_codes(8)
    for code in plain_codes:
        db.add(UserMfaRecoveryCode(user_id=actor.id, code_hash=hash_recovery_code(code)))
    db.add(IdentityAudit(actor_id=actor.id, event="mfa.enabled"))
    return {"status": "enabled", "recovery_codes": plain_codes, "shown_once": True}


@router.post("/mfa/recovery-codes/regenerate")
def mfa_regenerate_codes(body: MfaReauthBody, db: DB, actor: Actor):
    try:
        local.hasher.verify(actor.password_hash, body.current_password.get_secret_value())
    except (InvalidHashError, VerificationError):
        raise HTTPException(401, "Current password is incorrect.") from None
    mfa = db.get(UserMfa, actor.id)
    if not mfa or mfa.status != "enabled":
        raise HTTPException(409, "MFA is not enabled.")
    db.execute(delete(UserMfaRecoveryCode).where(UserMfaRecoveryCode.user_id == actor.id))
    plain_codes = generate_recovery_codes(8)
    for code in plain_codes:
        db.add(UserMfaRecoveryCode(user_id=actor.id, code_hash=hash_recovery_code(code)))
    db.add(IdentityAudit(actor_id=actor.id, event="mfa.recovery_codes_regenerated"))
    return {"recovery_codes": plain_codes, "shown_once": True}


@router.post("/mfa/disable")
def mfa_disable(body: MfaReauthBody, db: DB, actor: Actor):
    try:
        local.hasher.verify(actor.password_hash, body.current_password.get_secret_value())
    except (InvalidHashError, VerificationError):
        raise HTTPException(401, "Current password is incorrect.") from None
    mfa = db.get(UserMfa, actor.id)
    if not mfa:
        return {"status": "disabled"}
    mfa.status = "disabled"
    mfa.totp_secret_enc = None
    mfa.verified_at = None
    mfa.last_used_step = None
    mfa.updated_at = _now()
    db.execute(delete(UserMfaRecoveryCode).where(UserMfaRecoveryCode.user_id == actor.id))
    db.add(IdentityAudit(actor_id=actor.id, event="mfa.disabled"))
    return {"status": "disabled"}


# --- Email verification & password recovery (local simulator only in dev/test) ---

def _issue_auth_token(db: Session, user: User, purpose: str, ttl_minutes: int) -> str:
    raw = secrets.token_urlsafe(32)
    db.add(UserAuthToken(
        user_id=user.id,
        purpose=purpose,
        token_hash=digest(raw),
        expires_at=_now() + timedelta(minutes=ttl_minutes),
    ))
    if _is_dev_or_test():
        subject = "Verify your email" if purpose == "email_verify" else "Reset your password"
        db.add(DevEmailOutbox(
            recipient=user.email,
            purpose=purpose,
            subject=subject,
            body_preview=f"Local simulator token issued for {purpose} (expires in {ttl_minutes}m).",
            token_ref=raw,
        ))
    return raw


@router.post("/email/verify/request")
def request_email_verification(db: DB, actor: Actor):
    if actor.email_verified:
        return {"verified": True, "sent": False}
    pol = _global_policy(db)
    ttl = int(pol.get("verify_ttl_minutes", 60))
    _issue_auth_token(db, actor, "email_verify", ttl)
    db.add(IdentityAudit(actor_id=actor.id, event="email.verify_requested"))
    return {
        "sent": True,
        "delivery_mode": "local_simulator" if _is_dev_or_test() else "provider_blocked",
    }


@router.post("/email/verify/confirm")
def confirm_email_verification(body: EmailTokenBody, db: DB):
    tok = db.scalar(select(UserAuthToken).where(
        UserAuthToken.token_hash == digest(body.token),
        UserAuthToken.purpose == "email_verify",
    ))
    if not tok or tok.used_at is not None or tok.expires_at < _now():
        raise HTTPException(400, "Invalid or expired verification token.")
    user = db.get(User, tok.user_id)
    if not user:
        raise HTTPException(400, "Invalid token.")
    tok.used_at = _now()
    user.email_verified = True
    user.email_verified_at = _now()
    db.add(IdentityAudit(actor_id=user.id, event="email.verified"))
    return {"verified": True}


@router.post("/password/forgot")
def forgot_password(body: ForgotPasswordBody, db: DB):
    email = body.email.casefold()
    user = db.scalar(select(User).where(User.email == email))
    if user and user.active:
        pol = _global_policy(db)
        ttl = int(pol.get("recovery_ttl_minutes", 30))
        _issue_auth_token(db, user, "password_reset", ttl)
        db.add(IdentityAudit(actor_id=user.id, event="password.reset_requested"))
    return {
        "accepted": True,
        "delivery_mode": "local_simulator" if _is_dev_or_test() else "provider_blocked",
    }


@router.post("/password/reset")
def reset_password(body: ResetPasswordBody, db: DB):
    new_pw = body.new_password.get_secret_value()
    if not 12 <= len(new_pw) <= 256:
        raise HTTPException(422, "Password must have 12 to 256 characters.")
    tok = db.scalar(select(UserAuthToken).where(
        UserAuthToken.token_hash == digest(body.token),
        UserAuthToken.purpose == "password_reset",
    ))
    if not tok or tok.used_at is not None or tok.expires_at < _now():
        raise HTTPException(400, "Invalid or expired reset token.")
    user = db.get(User, tok.user_id)
    if not user or not user.active:
        raise HTTPException(400, "Invalid token.")
    tok.used_at = _now()
    user.password_hash = local.hasher.hash(new_pw)
    user.password_changed_at = _now()
    db.execute(delete(LoginSession).where(LoginSession.user_id == user.id))
    db.add(IdentityAudit(actor_id=user.id, event="password.reset_completed"))
    publish_revocation(db, scope="user", user_id=user.id, reason="password_reset")
    ws_registry.revoke_user(user.id, reason="password_reset")
    return {"reset": True}


@router.get("/dev-outbox")
def dev_outbox(db: DB, email: str = Query(..., max_length=320)):
    if not _is_dev_or_test():
        raise HTTPException(404, "Not available in production.")
    rows = db.scalars(
        select(DevEmailOutbox)
        .where(DevEmailOutbox.recipient == email.casefold())
        .order_by(DevEmailOutbox.created_at.desc())
        .limit(10)
    ).all()
    return {
        "mode": "local_simulator",
        "messages": [
            {
                "id": str(r.id),
                "purpose": r.purpose,
                "subject": r.subject,
                "body_preview": r.body_preview,
                "token_ref": r.token_ref,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ],
    }

