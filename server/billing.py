"""Phase 13 — Plans, subscriptions, wallets, immutable ledger, rate versions, and usage metering."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from server.billing_models import (
    RateVersion, SubscriptionHistory, SubscriptionPlan,
    UsageEvent, WalletLedger, WalletReservation,
    WorkspaceSubscription, WorkspaceWallet,
)
from server.crm_models import Contact
from server.employee_models import Employee
from server.identity import DB, protect_write
from server.models import Branch, Membership, PlatformAudit, Workspace
from server.platform_admin import Admin
from server.workspaces import Authorized

user_router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}/billing", dependencies=[Depends(protect_write)])
admin_router = APIRouter(prefix="/api/platform/v1/finance", dependencies=[Depends(protect_write)])


def _dec(value: str | Decimal | int) -> Decimal:
    try:
        d = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        raise HTTPException(422, "Invalid fixed-precision decimal amount.") from None
    if not d.is_finite():
        raise HTTPException(422, "Amount must be finite.")
    return d.quantize(Decimal("0.0001"))


def _get_or_create_wallet(db: Session, workspace_id: UUID, currency: str = "INR") -> WorkspaceWallet:
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    db.execute(
        pg_insert(WorkspaceWallet)
        .values(workspace_id=workspace_id, currency=currency)
        .on_conflict_do_nothing(index_elements=["workspace_id"])
    )
    w = db.scalar(select(WorkspaceWallet).where(WorkspaceWallet.workspace_id == workspace_id).with_for_update())
    return w


def _audit_fin(db: Session, actor_id: UUID | None, event: str, workspace_id: UUID | None = None,
               reason: str | None = None, details: dict | None = None):
    db.add(PlatformAudit(
        actor_id=actor_id, event=event, target_type="finance",
        workspace_id=workspace_id, reason=reason, details=details or {},
    ))


# --- Atomic ledger & reservation helpers ---

def apply_wallet_credit(
    db: Session, workspace_id: UUID, amount: Decimal, entry_type: str,
    idempotency_key: str, *, actor_id: UUID | None, reason: str,
    source_ref: str = "", currency: str = "INR",
) -> dict:
    if entry_type not in {"credit_grant", "promo_credit", "adjustment", "refund", "reversal"}:
        raise HTTPException(422, "Unsupported ledger entry type.")
    if amount == 0:
        raise HTTPException(422, "Amount must be non-zero.")
    if entry_type in {"credit_grant", "promo_credit", "refund"} and amount < 0:
        raise HTTPException(422, "Grant/refund amounts must be positive.")
    existing = db.scalar(select(WalletLedger).where(
        WalletLedger.workspace_id == workspace_id, WalletLedger.idempotency_key == idempotency_key))
    if existing:
        return {"duplicate": True, "transaction_id": str(existing.id), "amount": str(existing.amount)}
    wallet = _get_or_create_wallet(db, workspace_id, currency)
    new_avail = wallet.available_credits + amount
    if new_avail < 0:
        raise HTTPException(409, "Adjustment would make available balance negative.")
    wallet.available_credits = new_avail
    if amount > 0:
        wallet.total_added += amount
        if entry_type == "promo_credit":
            wallet.promo_credits += amount
    wallet.updated_at = datetime.now(timezone.utc)
    entry = WalletLedger(
        workspace_id=workspace_id, entry_type=entry_type, amount=amount,
        currency=wallet.currency, unit="credits", source_ref=source_ref,
        idempotency_key=idempotency_key, actor_id=actor_id, reason=reason,
        billable=False,
    )
    db.add(entry)
    db.flush()
    return {"duplicate": False, "transaction_id": str(entry.id), "amount": str(entry.amount),
            "available_credits": str(wallet.available_credits)}


def reserve_credits(
    db: Session, workspace_id: UUID, call_ref: str, amount: Decimal,
    idempotency_key: str, *, ttl_seconds: int = 900, actor_id: UUID | None = None,
) -> dict:
    if amount <= 0:
        raise HTTPException(422, "Reservation amount must be positive.")
    existing = db.scalar(select(WalletReservation).where(
        WalletReservation.workspace_id == workspace_id,
        WalletReservation.idempotency_key == idempotency_key))
    if existing:
        return {"duplicate": True, "reservation_id": str(existing.id), "status": existing.status,
                "amount": str(existing.amount)}
    wallet = _get_or_create_wallet(db, workspace_id)
    now_utc = datetime.now(timezone.utc)
    if wallet.daily_spend_limit is not None:
        day_start = now_utc.replace(hour=0, minute=0, second=0, microsecond=0)
        today_spent = db.scalar(
            select(func.coalesce(func.sum(-WalletLedger.amount), Decimal("0.0000"))).where(
                WalletLedger.workspace_id == workspace_id,
                WalletLedger.entry_type == "settlement",
                WalletLedger.occurred_at >= day_start,
            )
        ) or Decimal("0.0000")
        if today_spent + wallet.reserved_credits + amount > wallet.daily_spend_limit:
            raise HTTPException(409, "Workspace daily spend limit reached.")
    if wallet.monthly_spend_limit is not None:
        month_start = now_utc.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        month_spent = db.scalar(
            select(func.coalesce(func.sum(-WalletLedger.amount), Decimal("0.0000"))).where(
                WalletLedger.workspace_id == workspace_id,
                WalletLedger.entry_type == "settlement",
                WalletLedger.occurred_at >= month_start,
            )
        ) or Decimal("0.0000")
        if month_spent + wallet.reserved_credits + amount > wallet.monthly_spend_limit:
            raise HTTPException(409, "Workspace monthly spend limit reached.")
    if wallet.available_credits < amount:
        raise HTTPException(409, "Insufficient available credits.")
    wallet.available_credits -= amount
    wallet.reserved_credits += amount
    wallet.updated_at = datetime.now(timezone.utc)
    res = WalletReservation(
        workspace_id=workspace_id, call_ref=call_ref, amount=amount,
        status="reserved", idempotency_key=idempotency_key,
        expires_at=datetime.now(timezone.utc) + timedelta(seconds=ttl_seconds),
    )
    db.add(res)
    db.flush()
    db.add(WalletLedger(
        workspace_id=workspace_id, entry_type="reservation", amount=-amount,
        currency=wallet.currency, unit="credits", source_ref=call_ref,
        idempotency_key=f"res:{idempotency_key}", actor_id=actor_id,
        reason="Atomic balance reservation", billable=False,
    ))
    return {"duplicate": False, "reservation_id": str(res.id), "status": res.status,
            "available_credits": str(wallet.available_credits),
            "reserved_credits": str(wallet.reserved_credits)}


def release_reservation(
    db: Session, workspace_id: UUID, reservation_id: UUID,
    idempotency_key: str, *, reason: str = "Call failed before billable", actor_id: UUID | None = None,
) -> dict:
    res = db.scalar(select(WalletReservation).where(
        WalletReservation.workspace_id == workspace_id, WalletReservation.id == reservation_id).with_for_update())
    if not res:
        raise HTTPException(404, "Reservation not found.")
    if res.status == "released":
        return {"duplicate": True, "status": "released"}
    if res.status != "reserved":
        raise HTTPException(409, f"Cannot release reservation in status {res.status}.")
    wallet = _get_or_create_wallet(db, workspace_id)
    wallet.reserved_credits -= res.amount
    wallet.available_credits += res.amount
    wallet.updated_at = datetime.now(timezone.utc)
    res.status = "released"
    res.settled_amount = Decimal("0.0000")
    res.resolved_at = datetime.now(timezone.utc)
    db.add(WalletLedger(
        workspace_id=workspace_id, entry_type="release", amount=res.amount,
        currency=wallet.currency, unit="credits", source_ref=res.call_ref,
        idempotency_key=f"rel:{idempotency_key}", actor_id=actor_id,
        reason=reason, billable=False,
    ))
    return {"duplicate": False, "status": "released", "available_credits": str(wallet.available_credits)}


def settle_reservation(
    db: Session, workspace_id: UUID, reservation_id: UUID, actual_amount: Decimal,
    idempotency_key: str, *, actor_id: UUID | None = None, reason: str = "Usage settlement",
) -> dict:
    if actual_amount < 0:
        raise HTTPException(422, "Settled amount cannot be negative.")
    res = db.scalar(select(WalletReservation).where(
        WalletReservation.workspace_id == workspace_id, WalletReservation.id == reservation_id).with_for_update())
    if not res:
        raise HTTPException(404, "Reservation not found.")
    if res.status == "settled":
        return {"duplicate": True, "status": "settled", "settled_amount": str(res.settled_amount)}
    if res.status != "reserved":
        raise HTTPException(409, f"Cannot settle reservation in status {res.status}.")
    wallet = _get_or_create_wallet(db, workspace_id)
    charge = min(actual_amount, res.amount)
    refund = res.amount - charge
    wallet.reserved_credits -= res.amount
    wallet.available_credits += refund
    wallet.total_consumed += charge
    wallet.updated_at = datetime.now(timezone.utc)
    res.status = "settled"
    res.settled_amount = charge
    res.resolved_at = datetime.now(timezone.utc)
    db.add(WalletLedger(
        workspace_id=workspace_id, entry_type="settlement", amount=-charge,
        currency=wallet.currency, unit="credits", source_ref=res.call_ref,
        idempotency_key=f"set:{idempotency_key}", actor_id=actor_id,
        reason=reason, billable=True,
    ))
    if refund > 0:
        db.add(WalletLedger(
            workspace_id=workspace_id, entry_type="release", amount=refund,
            currency=wallet.currency, unit="credits", source_ref=res.call_ref,
            idempotency_key=f"set-rel:{idempotency_key}", actor_id=actor_id,
            reason="Unused reservation released", billable=False,
        ))
    return {"duplicate": False, "status": "settled", "settled_amount": str(charge), "released": str(refund)}


def record_usage_event(
    db: Session, workspace_id: UUID, metric_key: str, quantity: Decimal, unit: str,
    source: str, idempotency_key: str, *, branch_id: UUID | None = None,
    employee_id: UUID | None = None, resource_ref: str = "",
    pricing_version_id: UUID | None = None, billable: bool = False,
    provider_cost_minor: int | None = None, provider_cost_currency: str | None = None,
) -> dict:
    if source not in {"measured", "estimated", "mock", "provider_confirmed"}:
        raise HTTPException(422, "Invalid usage source.")
    existing = db.scalar(select(UsageEvent).where(
        UsageEvent.workspace_id == workspace_id, UsageEvent.idempotency_key == idempotency_key))
    if existing:
        return {"duplicate": True, "event_id": str(existing.id), "billable": existing.billable}
    # Mock calls NEVER generate billable charges
    is_billable = False if source == "mock" else bool(billable)
    event = UsageEvent(
        workspace_id=workspace_id, branch_id=branch_id, employee_id=employee_id,
        resource_ref=resource_ref, metric_key=metric_key, quantity=quantity, unit=unit,
        source=source, pricing_version_id=pricing_version_id, billable=is_billable,
        provider_cost_minor=(None if source == "mock" else provider_cost_minor),
        provider_cost_currency=(None if source == "mock" else provider_cost_currency),
        idempotency_key=idempotency_key,
    )
    db.add(event)
    db.flush()
    return {"duplicate": False, "event_id": str(event.id), "billable": event.billable}


# --- Pydantic Schemas ---

class PlanInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    plan_key: str = Field(min_length=2, max_length=64, pattern=r"^[a-z][a-z0-9_-]*$")
    name: str = Field(min_length=1, max_length=120)
    category: Literal["free", "starter", "growth", "professional", "enterprise", "custom"]
    description: str = Field(default="", max_length=2000)
    currency: str = Field(default="INR", pattern=r"^[A-Z]{3}$")
    monthly_price_minor: int = Field(ge=0)
    annual_price_minor: int = Field(ge=0)
    included_credits: str = "0"
    limits: dict = Field(default_factory=dict)
    entitlements: dict = Field(default_factory=dict)
    trial_days: int = Field(default=0, ge=0, le=365)


class SubscriptionAssignInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    plan_id: UUID
    status: Literal["TRIAL", "ACTIVE", "PAST_DUE", "GRACE_PERIOD", "SUSPENDED", "CANCELLED", "EXPIRED"] = "ACTIVE"
    billing_cycle: Literal["monthly", "annual"] = "monthly"
    reason: str = Field(default="Admin assignment", max_length=500)


class WalletGrantInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    entry_type: Literal["credit_grant", "promo_credit", "adjustment", "refund", "reversal"]
    amount: str
    reason: str = Field(min_length=1, max_length=500)
    idempotency_key: str = Field(min_length=4, max_length=160)
    source_ref: str = Field(default="", max_length=160)


class WalletLimitsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    low_balance_threshold: str | None = None
    daily_spend_limit: str | None = None
    monthly_spend_limit: str | None = None
    credit_expiry_days: int | None = Field(default=None, ge=1, le=3650)


class RateInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    version_key: str = Field(min_length=2, max_length=64)
    provider: str = Field(default="gemini_live", max_length=40)
    model_id: str = Field(default="", max_length=100)
    voice_id: str = Field(default="te-in-csagent-5", max_length=100)
    per_minute_rate: str = "0"
    per_second_rate: str = "0"
    min_billable_seconds: int = Field(default=0, ge=0)
    increment_seconds: int = Field(default=1, ge=1)
    storage_rate_per_gb: str = "0"
    currency: str = Field(default="INR", pattern=r"^[A-Z]{3}$")


def _plan_json(p: SubscriptionPlan) -> dict:
    return {
        "id": str(p.id), "plan_key": p.plan_key, "version": p.version,
        "name": p.name, "category": p.category, "description": p.description,
        "currency": p.currency, "monthly_price_minor": p.monthly_price_minor,
        "annual_price_minor": p.annual_price_minor, "included_credits": str(p.included_credits),
        "limits": p.limits or {}, "entitlements": p.entitlements or {},
        "trial_days": p.trial_days, "active": p.active, "archived": p.archived,
        "created_at": p.created_at,
    }


def _wallet_json(w: WorkspaceWallet) -> dict:
    return {
        "workspace_id": str(w.workspace_id), "currency": w.currency,
        "available_credits": str(w.available_credits),
        "reserved_credits": str(w.reserved_credits),
        "total_added": str(w.total_added),
        "total_consumed": str(w.total_consumed),
        "promo_credits": str(w.promo_credits),
        "low_balance_threshold": str(w.low_balance_threshold),
        "low_balance_alert": w.available_credits <= w.low_balance_threshold and w.low_balance_threshold > 0,
        "credit_expiry_days": w.credit_expiry_days,
        "daily_spend_limit": str(w.daily_spend_limit) if w.daily_spend_limit is not None else None,
        "monthly_spend_limit": str(w.monthly_spend_limit) if w.monthly_spend_limit is not None else None,
    }


# --- Business User Billing APIs (/api/v1/workspaces/{wid}/billing) ---

@user_router.get("/summary")
def billing_summary(access: Authorized, db: DB):
    wid = access.workspace.id
    sub = db.get(WorkspaceSubscription, wid)
    plan = db.get(SubscriptionPlan, sub.plan_id) if sub else None
    wallet = _get_or_create_wallet(db, wid)
    contacts = db.scalar(select(func.count()).select_from(Contact).where(
        Contact.workspace_id == wid, Contact.archived.is_(False))) or 0
    employees = db.scalar(select(func.count()).select_from(Employee).where(
        Employee.workspace_id == wid, Employee.archived.is_(False))) or 0
    members = db.scalar(select(func.count()).select_from(Membership).where(
        Membership.workspace_id == wid, Membership.active.is_(True))) or 0
    branches = db.scalar(select(func.count()).select_from(Branch).where(Branch.workspace_id == wid)) or 0
    return {
        "payment_gateway": "unavailable",
        "subscription": {
            "status": sub.status, "plan_name": plan.name if plan else None,
            "plan_version": sub.plan_version, "billing_cycle": sub.billing_cycle,
            "agreed_price_minor": sub.agreed_price_minor, "currency": sub.currency,
            "trial_ends_at": sub.trial_ends_at, "current_period_end": sub.current_period_end,
            "limits": plan.limits if plan else {},
        } if sub else None,
        "wallet": _wallet_json(wallet),
        "usage_snapshot": {"contacts": contacts, "ai_employees": employees,
                           "team_members": members, "branches": branches},
    }


@user_router.get("/plans")
def user_list_plans(access: Authorized, db: DB):
    return {"items": [_plan_json(p) for p in db.scalars(
        select(SubscriptionPlan).where(SubscriptionPlan.active.is_(True), SubscriptionPlan.archived.is_(False))
        .order_by(SubscriptionPlan.category, SubscriptionPlan.plan_key, SubscriptionPlan.version.desc()))]}


@user_router.get("/subscription/history")
def user_subscription_history(access: Authorized, db: DB):
    rows = db.scalars(select(SubscriptionHistory).where(
        SubscriptionHistory.workspace_id == access.workspace.id)
        .order_by(SubscriptionHistory.occurred_at.desc()).limit(50))
    return {"items": [
        {"id": str(r.id), "from_status": r.from_status, "to_status": r.to_status,
         "plan_version": r.plan_version, "reason": r.reason, "occurred_at": r.occurred_at}
        for r in rows
    ]}


@user_router.get("/wallet")
def user_wallet(access: Authorized, db: DB):
    return _wallet_json(_get_or_create_wallet(db, access.workspace.id))


@user_router.get("/transactions")
def user_transactions(access: Authorized, db: DB, limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)):
    rows = db.scalars(select(WalletLedger).where(WalletLedger.workspace_id == access.workspace.id)
                      .order_by(WalletLedger.occurred_at.desc()).limit(limit).offset(offset))
    return {"items": [
        {"id": str(r.id), "entry_type": r.entry_type, "amount": str(r.amount),
         "currency": r.currency, "unit": r.unit, "source_ref": r.source_ref,
         "reason": r.reason, "billable": r.billable, "occurred_at": r.occurred_at}
        for r in rows
    ]}


@user_router.get("/usage")
def user_usage(access: Authorized, db: DB, limit: int = Query(100, ge=1, le=200)):
    rows = db.scalars(select(UsageEvent).where(UsageEvent.workspace_id == access.workspace.id)
                      .order_by(UsageEvent.measured_at.desc()).limit(limit))
    return {"items": [
        {"id": str(r.id), "metric_key": r.metric_key, "quantity": str(r.quantity),
         "unit": r.unit, "source": r.source, "billable": r.billable,
         "provider_cost_minor": r.provider_cost_minor, "measured_at": r.measured_at}
        for r in rows
    ]}


@user_router.get("/invoices")
def user_invoices(access: Authorized, db: DB):
    return {"payment_gateway": "unavailable", "items": []}


# --- Platform Admin Finance APIs (/api/platform/v1/finance) ---

@admin_router.get("/plans")
def admin_list_plans(admin: Admin, db: DB):
    admin.require("platform.finance.read")
    return {"items": [_plan_json(p) for p in db.scalars(
        select(SubscriptionPlan).order_by(SubscriptionPlan.plan_key, SubscriptionPlan.version.desc()))]}


@admin_router.post("/plans", status_code=201)
def admin_create_plan(body: PlanInput, admin: Admin, db: DB):
    admin.require("platform.finance.manage")
    latest = db.scalar(select(func.coalesce(func.max(SubscriptionPlan.version), 0)).where(
        SubscriptionPlan.plan_key == body.plan_key)) or 0
    plan = SubscriptionPlan(
        plan_key=body.plan_key, version=latest + 1, name=body.name,
        category=body.category, description=body.description, currency=body.currency,
        monthly_price_minor=body.monthly_price_minor, annual_price_minor=body.annual_price_minor,
        included_credits=_dec(body.included_credits), limits=body.limits,
        entitlements=body.entitlements, trial_days=body.trial_days,
    )
    db.add(plan)
    db.flush()
    _audit_fin(db, admin.user.id, "finance.plan.created", details={"plan_key": plan.plan_key, "version": plan.version})
    return _plan_json(plan)


@admin_router.patch("/plans/{plan_id}/archive")
def admin_archive_plan(plan_id: UUID, admin: Admin, db: DB):
    admin.require("platform.finance.manage")
    plan = db.get(SubscriptionPlan, plan_id)
    if not plan:
        raise HTTPException(404, "Plan not found.")
    plan.archived = True
    plan.active = False
    _audit_fin(db, admin.user.id, "finance.plan.archived", details={"plan_key": plan.plan_key, "version": plan.version})
    return _plan_json(plan)


@admin_router.get("/subscriptions")
def admin_list_subscriptions(admin: Admin, db: DB):
    admin.require("platform.finance.read")
    rows = db.execute(select(WorkspaceSubscription, Workspace.name, SubscriptionPlan.name).join(
        Workspace, Workspace.id == WorkspaceSubscription.workspace_id
    ).join(SubscriptionPlan, SubscriptionPlan.id == WorkspaceSubscription.plan_id)).all()
    return {"items": [
        {"workspace_id": str(s.workspace_id), "workspace_name": wname, "plan_name": pname,
         "plan_version": s.plan_version, "status": s.status, "billing_cycle": s.billing_cycle,
         "agreed_price_minor": s.agreed_price_minor, "currency": s.currency,
         "trial_ends_at": s.trial_ends_at, "current_period_end": s.current_period_end}
        for s, wname, pname in rows
    ]}


@admin_router.put("/subscriptions/{workspace_id}")
def admin_assign_subscription(workspace_id: UUID, body: SubscriptionAssignInput, admin: Admin, db: DB):
    admin.require("platform.finance.manage")
    ws = db.get(Workspace, workspace_id)
    plan = db.get(SubscriptionPlan, body.plan_id)
    if not ws or not plan:
        raise HTTPException(404, "Workspace or plan not found.")
    now = datetime.now(timezone.utc)
    sub = db.get(WorkspaceSubscription, workspace_id)
    prior_status = sub.status if sub else None
    agreed = plan.monthly_price_minor if body.billing_cycle == "monthly" else plan.annual_price_minor
    period_end = now + timedelta(days=30 if body.billing_cycle == "monthly" else 365)
    trial_end = (now + timedelta(days=plan.trial_days)) if (body.status == "TRIAL" and plan.trial_days > 0) else None
    if not sub:
        sub = WorkspaceSubscription(
            workspace_id=workspace_id, plan_id=plan.id, plan_version=plan.version,
            status=body.status, billing_cycle=body.billing_cycle,
            agreed_price_minor=agreed, currency=plan.currency,
            trial_ends_at=trial_end, current_period_start=now, current_period_end=period_end,
        )
        db.add(sub)
        db.flush()
    else:
        sub.plan_id = plan.id
        sub.plan_version = plan.version
        sub.status = body.status
        sub.billing_cycle = body.billing_cycle
        sub.agreed_price_minor = agreed
        sub.currency = plan.currency
        sub.trial_ends_at = trial_end
        sub.current_period_end = period_end
        if body.status == "CANCELLED":
            sub.cancelled_at = now
        sub.updated_at = now
    db.add(SubscriptionHistory(
        workspace_id=workspace_id, subscription_id=sub.id,
        from_status=prior_status, to_status=body.status,
        plan_id=plan.id, plan_version=plan.version,
        actor_id=admin.user.id, reason=body.reason,
    ))
    _audit_fin(db, admin.user.id, "finance.subscription.updated", workspace_id=workspace_id,
               reason=body.reason, details={"status": body.status, "plan_version": plan.version})
    return {"workspace_id": str(workspace_id), "status": sub.status, "plan_version": sub.plan_version,
            "agreed_price_minor": sub.agreed_price_minor, "currency": sub.currency}


@admin_router.get("/wallets")
def admin_list_wallets(admin: Admin, db: DB):
    admin.require("platform.finance.read")
    rows = db.execute(select(WorkspaceWallet, Workspace.name).join(
        Workspace, Workspace.id == WorkspaceWallet.workspace_id)).all()
    return {"items": [{**_wallet_json(w), "workspace_name": name} for w, name in rows]}


@admin_router.post("/wallets/{workspace_id}/grant")
def admin_grant_wallet(workspace_id: UUID, body: WalletGrantInput, admin: Admin, db: DB):
    admin.require("platform.finance.manage")
    if not db.get(Workspace, workspace_id):
        raise HTTPException(404, "Workspace not found.")
    result = apply_wallet_credit(
        db, workspace_id, _dec(body.amount), body.entry_type, body.idempotency_key,
        actor_id=admin.user.id, reason=body.reason, source_ref=body.source_ref,
    )
    if not result["duplicate"]:
        _audit_fin(db, admin.user.id, f"finance.wallet.{body.entry_type}",
                   workspace_id=workspace_id, reason=body.reason,
                   details={"amount": body.amount, "transaction_id": result["transaction_id"]})
    return result


@admin_router.patch("/wallets/{workspace_id}/limits")
def admin_update_wallet_limits(workspace_id: UUID, body: WalletLimitsInput, admin: Admin, db: DB):
    admin.require("platform.finance.manage")
    if not db.get(Workspace, workspace_id):
        raise HTTPException(404, "Workspace not found.")
    wallet = _get_or_create_wallet(db, workspace_id)
    if body.low_balance_threshold is not None:
        wallet.low_balance_threshold = _dec(body.low_balance_threshold)
    if body.daily_spend_limit is not None:
        wallet.daily_spend_limit = _dec(body.daily_spend_limit)
    if body.monthly_spend_limit is not None:
        wallet.monthly_spend_limit = _dec(body.monthly_spend_limit)
    if body.credit_expiry_days is not None:
        wallet.credit_expiry_days = body.credit_expiry_days
    _audit_fin(db, admin.user.id, "finance.wallet.limits_updated", workspace_id=workspace_id)
    return _wallet_json(wallet)


@admin_router.get("/rates")
def admin_list_rates(admin: Admin, db: DB):
    admin.require("platform.finance.read")
    return {"items": [
        {"id": str(r.id), "version_key": r.version_key, "provider": r.provider,
         "voice_id": r.voice_id, "per_minute_rate": str(r.per_minute_rate),
         "per_second_rate": str(r.per_second_rate), "min_billable_seconds": r.min_billable_seconds,
         "increment_seconds": r.increment_seconds, "currency": r.currency, "active": r.active}
        for r in db.scalars(select(RateVersion).order_by(RateVersion.effective_from.desc()))
    ]}


@admin_router.post("/rates", status_code=201)
def admin_create_rate(body: RateInput, admin: Admin, db: DB):
    admin.require("platform.finance.manage")
    rate = RateVersion(
        version_key=body.version_key, provider=body.provider, model_id=body.model_id,
        voice_id=body.voice_id, per_minute_rate=_dec(body.per_minute_rate),
        per_second_rate=_dec(body.per_second_rate), min_billable_seconds=body.min_billable_seconds,
        increment_seconds=body.increment_seconds, storage_rate_per_gb=_dec(body.storage_rate_per_gb),
        currency=body.currency,
    )
    db.add(rate)
    db.flush()
    _audit_fin(db, admin.user.id, "finance.rate.created", details={"version_key": rate.version_key})
    return {"id": str(rate.id), "version_key": rate.version_key}


@admin_router.get("/reconciliation")
def admin_reconciliation(admin: Admin, db: DB):
    admin.require("platform.finance.read")
    promo_total = db.scalar(select(func.coalesce(func.sum(WalletLedger.amount), 0)).where(
        WalletLedger.entry_type == "promo_credit")) or Decimal("0")
    grants_total = db.scalar(select(func.coalesce(func.sum(WalletLedger.amount), 0)).where(
        WalletLedger.entry_type == "credit_grant")) or Decimal("0")
    adjustments_total = db.scalar(select(func.coalesce(func.sum(WalletLedger.amount), 0)).where(
        WalletLedger.entry_type == "adjustment")) or Decimal("0")
    settled_payments = None  # No payment gateway connected yet
    return {
        "payment_gateway": "unavailable",
        "recognized_revenue": None,
        "settled_payments": settled_payments,
        "promo_credits_granted": str(promo_total),
        "admin_credits_granted": str(grants_total),
        "manual_adjustments_net": str(adjustments_total),
    }


@admin_router.get("/usage")
def admin_usage(admin: Admin, db: DB, limit: int = Query(100, ge=1, le=200)):
    admin.require("platform.finance.read")
    rows = db.scalars(select(UsageEvent).order_by(UsageEvent.measured_at.desc()).limit(limit))
    return {"items": [
        {"workspace_id": str(r.workspace_id), "metric_key": r.metric_key,
         "quantity": str(r.quantity), "unit": r.unit, "source": r.source,
         "billable": r.billable, "provider_cost_minor": r.provider_cost_minor,
         "measured_at": r.measured_at}
        for r in rows
    ]}


@admin_router.get("/transactions")
def admin_transactions(admin: Admin, db: DB, limit: int = Query(100, ge=1, le=200)):
    admin.require("platform.finance.read")
    rows = db.scalars(select(WalletLedger).order_by(WalletLedger.occurred_at.desc()).limit(limit))
    return {"items": [
        {"workspace_id": str(r.workspace_id), "id": str(r.id), "entry_type": r.entry_type,
         "amount": str(r.amount), "currency": r.currency, "reason": r.reason,
         "billable": r.billable, "occurred_at": r.occurred_at}
        for r in rows
    ]}
