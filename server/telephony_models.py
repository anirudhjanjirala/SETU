"""Tenant-owned phone numbers, call attempts and durable campaign queue."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import Boolean, DateTime, ForeignKeyConstraint, Index, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from server.models import Base


class BusinessPhoneNumber(Base):
    __tablename__ = "business_phone_numbers"
    workspace_id: Mapped[UUID] = mapped_column(primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    branch_id: Mapped[UUID | None]
    employee_id: Mapped[UUID]
    provider: Mapped[str] = mapped_column(String(40), default="unconfigured")
    e164: Mapped[str] = mapped_column(String(20))
    verification_status: Mapped[str] = mapped_column(String(20), default="unverified")
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    inbound_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    outbound_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    timezone: Mapped[str] = mapped_column(String(80), default="UTC")
    calling_hours: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_by: Mapped[UUID]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "branch_id"], ["branches.workspace_id", "branches.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["workspace_id", "employee_id"], ["ai_employees.workspace_id", "ai_employees.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["workspace_id", "created_by"], ["memberships.workspace_id", "memberships.user_id"], ondelete="RESTRICT"),
        UniqueConstraint("e164"), Index("business_phone_routes", "workspace_id", "enabled", "verification_status", "e164"),
    )


class ContactCallingPreference(Base):
    __tablename__ = "contact_calling_preferences"
    workspace_id: Mapped[UUID] = mapped_column(primary_key=True)
    contact_id: Mapped[UUID] = mapped_column(primary_key=True)
    voice_consent: Mapped[str] = mapped_column(String(16), default="unknown")
    suppressed: Mapped[bool] = mapped_column(Boolean, default=False)
    consent_source: Mapped[str] = mapped_column(String(120), default="")
    consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_by: Mapped[UUID]
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "contact_id"], ["crm_contacts.workspace_id", "crm_contacts.id"], ondelete="CASCADE"),
        ForeignKeyConstraint(["workspace_id", "updated_by"], ["memberships.workspace_id", "memberships.user_id"], ondelete="RESTRICT"),
    )


class TelephonyCallAttempt(Base):
    __tablename__ = "telephony_call_attempts"
    workspace_id: Mapped[UUID] = mapped_column(primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    branch_id: Mapped[UUID | None]
    phone_number_id: Mapped[UUID]
    employee_id: Mapped[UUID]
    employee_version_id: Mapped[UUID]
    contact_id: Mapped[UUID | None]
    campaign_id: Mapped[UUID | None]
    direction: Mapped[str] = mapped_column(String(12))
    status: Mapped[str] = mapped_column(String(24), default="requested")
    provider: Mapped[str] = mapped_column(String(40))
    provider_call_id: Mapped[str | None] = mapped_column(String(160))
    idempotency_key: Mapped[str] = mapped_column(String(100))
    error_category: Mapped[str | None] = mapped_column(String(64))
    requested_by: Mapped[UUID | None]
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    ringing_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    media_connected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    outcome: Mapped[dict] = mapped_column(JSONB, default=dict)
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "branch_id"], ["branches.workspace_id", "branches.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["workspace_id", "phone_number_id"], ["business_phone_numbers.workspace_id", "business_phone_numbers.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["workspace_id", "employee_id", "employee_version_id"], ["ai_employee_versions.workspace_id", "ai_employee_versions.employee_id", "ai_employee_versions.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["workspace_id", "contact_id"], ["crm_contacts.workspace_id", "crm_contacts.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["workspace_id", "requested_by"], ["memberships.workspace_id", "memberships.user_id"], ondelete="RESTRICT"),
        UniqueConstraint("workspace_id", "idempotency_key"),
        UniqueConstraint("provider", "provider_call_id"),
        Index("telephony_calls_recent", "workspace_id", "requested_at", "id"),
        Index("telephony_calls_active", "workspace_id", "status", "requested_at"),
    )


class TelephonyCallbackReceipt(Base):
    __tablename__ = "telephony_callback_receipts"
    workspace_id: Mapped[UUID] = mapped_column(primary_key=True)
    provider: Mapped[str] = mapped_column(primary_key=True)
    event_id: Mapped[str] = mapped_column(primary_key=True)
    call_id: Mapped[UUID]
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (ForeignKeyConstraint(["workspace_id", "call_id"], ["telephony_call_attempts.workspace_id", "telephony_call_attempts.id"], ondelete="CASCADE"),)


class OutboundCampaign(Base):
    __tablename__ = "outbound_campaigns"
    workspace_id: Mapped[UUID] = mapped_column(primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    branch_id: Mapped[UUID | None]
    phone_number_id: Mapped[UUID]
    employee_id: Mapped[UUID]
    employee_version_id: Mapped[UUID]
    name: Mapped[str] = mapped_column(String(150))
    purpose: Mapped[str] = mapped_column(String(1000))
    state: Mapped[str] = mapped_column(String(16), default="draft")
    start_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    end_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    timezone: Mapped[str] = mapped_column(String(80), default="UTC")
    calling_hours: Mapped[dict] = mapped_column(JSONB, default=dict)
    max_daily_attempts: Mapped[int] = mapped_column(Integer, default=100)
    max_concurrent_calls: Mapped[int] = mapped_column(Integer, default=1)
    max_attempts: Mapped[int] = mapped_column(Integer, default=1)
    retry_delay_seconds: Mapped[int] = mapped_column(Integer, default=86400)
    call_limit: Mapped[int] = mapped_column(Integer, default=100)
    segment: Mapped[dict] = mapped_column(JSONB, default=dict)
    instant_lead_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    webhook_secret_digest: Mapped[str | None] = mapped_column(String(64))
    created_by: Mapped[UUID]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "branch_id"], ["branches.workspace_id", "branches.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["workspace_id", "phone_number_id"], ["business_phone_numbers.workspace_id", "business_phone_numbers.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["workspace_id", "employee_id", "employee_version_id"], ["ai_employee_versions.workspace_id", "ai_employee_versions.employee_id", "ai_employee_versions.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["workspace_id", "created_by"], ["memberships.workspace_id", "memberships.user_id"], ondelete="RESTRICT"),
        Index("campaigns_page", "workspace_id", "state", "created_at"),
    )


class CampaignRecipient(Base):
    __tablename__ = "campaign_recipients"
    workspace_id: Mapped[UUID] = mapped_column(primary_key=True)
    campaign_id: Mapped[UUID] = mapped_column(primary_key=True)
    contact_id: Mapped[UUID] = mapped_column(primary_key=True)
    branch_id: Mapped[UUID | None]
    status: Mapped[str] = mapped_column(String(16), default="queued")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    claim_token: Mapped[UUID | None]
    claimed_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_call_id: Mapped[UUID | None]
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "campaign_id"], ["outbound_campaigns.workspace_id", "outbound_campaigns.id"], ondelete="CASCADE"),
        ForeignKeyConstraint(["workspace_id", "contact_id"], ["crm_contacts.workspace_id", "crm_contacts.id"], ondelete="CASCADE"),
        ForeignKeyConstraint(["workspace_id", "branch_id"], ["branches.workspace_id", "branches.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["workspace_id", "last_call_id"], ["telephony_call_attempts.workspace_id", "telephony_call_attempts.id"], ondelete="RESTRICT"),
        Index("campaign_recipients_queue", "workspace_id", "campaign_id", "status", "next_attempt_at"),
    )


class InstantLeadReceipt(Base):
    __tablename__ = "instant_lead_receipts"
    workspace_id: Mapped[UUID] = mapped_column(primary_key=True)
    campaign_id: Mapped[UUID] = mapped_column(primary_key=True)
    idempotency_key: Mapped[str] = mapped_column(String(120), primary_key=True)
    contact_id: Mapped[UUID]
    lead_id: Mapped[UUID]
    call_id: Mapped[UUID | None]
    accepted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "campaign_id"], ["outbound_campaigns.workspace_id", "outbound_campaigns.id"], ondelete="CASCADE"),
        ForeignKeyConstraint(["workspace_id", "contact_id"], ["crm_contacts.workspace_id", "crm_contacts.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["workspace_id", "lead_id"], ["crm_leads.workspace_id", "crm_leads.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["workspace_id", "call_id"], ["telephony_call_attempts.workspace_id", "telephony_call_attempts.id"], ondelete="RESTRICT"),
    )


MODELS = (BusinessPhoneNumber, ContactCallingPreference, TelephonyCallAttempt, TelephonyCallbackReceipt,
          OutboundCampaign, CampaignRecipient, InstantLeadReceipt)
