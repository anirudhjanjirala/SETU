"""SQLAlchemy models for Phase 13 commercial SaaS billing, wallets and metering."""

from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from server.models import Base


class SubscriptionPlan(Base):
    __tablename__ = "subscription_plans"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    plan_key: Mapped[str] = mapped_column(String(64))
    version: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(120))
    category: Mapped[str] = mapped_column(String(32))
    description: Mapped[str] = mapped_column(Text, default="")
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    monthly_price_minor: Mapped[int] = mapped_column(BigInteger, default=0)
    annual_price_minor: Mapped[int] = mapped_column(BigInteger, default=0)
    included_credits: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal("0"))
    limits: Mapped[dict] = mapped_column(JSONB, default=dict)
    entitlements: Mapped[dict] = mapped_column(JSONB, default=dict)
    trial_days: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class RateVersion(Base):
    __tablename__ = "rate_versions"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    version_key: Mapped[str] = mapped_column(String(64), unique=True)
    provider: Mapped[str] = mapped_column(String(40), default="gemini_live")
    model_id: Mapped[str] = mapped_column(String(100), default="")
    voice_id: Mapped[str] = mapped_column(String(100), default="")
    unit: Mapped[str] = mapped_column(String(32), default="minute")
    per_minute_rate: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal("0"))
    per_second_rate: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal("0"))
    min_billable_seconds: Mapped[int] = mapped_column(Integer, default=0)
    increment_seconds: Mapped[int] = mapped_column(Integer, default=1)
    storage_rate_per_gb: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal("0"))
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    effective_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    effective_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class WorkspaceSubscription(Base):
    __tablename__ = "workspace_subscriptions"
    workspace_id: Mapped[UUID] = mapped_column(ForeignKey("workspaces.id"), primary_key=True)
    id: Mapped[UUID] = mapped_column(default=uuid4)
    plan_id: Mapped[UUID] = mapped_column(ForeignKey("subscription_plans.id"))
    plan_version: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(24))
    billing_cycle: Mapped[str] = mapped_column(String(16), default="monthly")
    agreed_price_minor: Mapped[int] = mapped_column(BigInteger, default=0)
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    trial_ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    current_period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    current_period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    grace_ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class SubscriptionHistory(Base):
    __tablename__ = "subscription_history"
    workspace_id: Mapped[UUID] = mapped_column(ForeignKey("workspaces.id"), primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    subscription_id: Mapped[UUID]
    from_status: Mapped[str | None] = mapped_column(String(24))
    to_status: Mapped[str] = mapped_column(String(24))
    plan_id: Mapped[UUID] = mapped_column(ForeignKey("subscription_plans.id"))
    plan_version: Mapped[int] = mapped_column(Integer)
    actor_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    reason: Mapped[str | None] = mapped_column(Text)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class WorkspaceWallet(Base):
    __tablename__ = "workspace_wallets"
    workspace_id: Mapped[UUID] = mapped_column(ForeignKey("workspaces.id"), primary_key=True)
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    available_credits: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal("0"))
    reserved_credits: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal("0"))
    total_added: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal("0"))
    total_consumed: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal("0"))
    promo_credits: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal("0"))
    low_balance_threshold: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal("0"))
    credit_expiry_days: Mapped[int | None] = mapped_column(Integer)
    daily_spend_limit: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    monthly_spend_limit: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class WalletLedger(Base):
    __tablename__ = "wallet_ledger"
    workspace_id: Mapped[UUID] = mapped_column(ForeignKey("workspaces.id"), primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    entry_type: Mapped[str] = mapped_column(String(32))
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    unit: Mapped[str] = mapped_column(String(24), default="credits")
    source_ref: Mapped[str] = mapped_column(String(160), default="")
    idempotency_key: Mapped[str] = mapped_column(String(160))
    actor_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    reason: Mapped[str] = mapped_column(Text, default="")
    reversal_of: Mapped[UUID | None]
    billable: Mapped[bool] = mapped_column(Boolean, default=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class WalletReservation(Base):
    __tablename__ = "wallet_reservations"
    workspace_id: Mapped[UUID] = mapped_column(ForeignKey("workspaces.id"), primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    call_ref: Mapped[str] = mapped_column(String(160))
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    settled_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    status: Mapped[str] = mapped_column(String(24), default="reserved")
    idempotency_key: Mapped[str] = mapped_column(String(160))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class UsageEvent(Base):
    __tablename__ = "usage_events"
    workspace_id: Mapped[UUID] = mapped_column(ForeignKey("workspaces.id"), primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    branch_id: Mapped[UUID | None]
    employee_id: Mapped[UUID | None]
    resource_ref: Mapped[str] = mapped_column(String(160), default="")
    metric_key: Mapped[str] = mapped_column(String(64))
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    unit: Mapped[str] = mapped_column(String(24))
    source: Mapped[str] = mapped_column(String(40))
    pricing_version_id: Mapped[UUID | None] = mapped_column(ForeignKey("rate_versions.id"))
    billable: Mapped[bool] = mapped_column(Boolean, default=False)
    provider_cost_minor: Mapped[int | None] = mapped_column(BigInteger)
    provider_cost_currency: Mapped[str | None] = mapped_column(String(3))
    idempotency_key: Mapped[str] = mapped_column(String(160))
    measured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


TENANT_MODELS = (
    WorkspaceSubscription, SubscriptionHistory,
    WorkspaceWallet, WalletLedger,
    WalletReservation, UsageEvent,
)
