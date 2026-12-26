"""Workspace-owned AI employee configuration, immutable releases and knowledge."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import Boolean, DateTime, ForeignKey, ForeignKeyConstraint, Index, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from server.models import Base


class Employee(Base):
    __tablename__ = "ai_employees"
    workspace_id: Mapped[UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="RESTRICT"), primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    branch_id: Mapped[UUID | None]
    name: Mapped[str] = mapped_column(String(150))
    description: Mapped[str] = mapped_column(String(1000), default="")
    draft_config: Mapped[dict] = mapped_column(JSONB)
    draft_revision: Mapped[int] = mapped_column(Integer, default=1)
    published_revision: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="draft")
    current_version_id: Mapped[UUID | None]
    created_by: Mapped[UUID]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    archived: Mapped[bool] = mapped_column(default=False)
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "branch_id"], ["branches.workspace_id", "branches.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["workspace_id", "created_by"], ["memberships.workspace_id", "memberships.user_id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["workspace_id", "id", "current_version_id"],
                             ["ai_employee_versions.workspace_id", "ai_employee_versions.employee_id", "ai_employee_versions.id"],
                             name="ai_employees_current_version", use_alter=True, ondelete="RESTRICT"),
        Index("ai_employees_page", "workspace_id", "archived", "updated_at", "id"),
    )


class EmployeeVersion(Base):
    __tablename__ = "ai_employee_versions"
    workspace_id: Mapped[UUID] = mapped_column(primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    employee_id: Mapped[UUID]
    version: Mapped[int] = mapped_column(Integer)
    config: Mapped[dict] = mapped_column(JSONB)
    created_by: Mapped[UUID]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "employee_id"], ["ai_employees.workspace_id", "ai_employees.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["workspace_id", "created_by"], ["memberships.workspace_id", "memberships.user_id"], ondelete="RESTRICT"),
        UniqueConstraint("workspace_id", "employee_id", "version"),
        UniqueConstraint("workspace_id", "employee_id", "id"),
        Index("ai_employee_versions_page", "workspace_id", "employee_id", "version"),
    )


class KnowledgeSource(Base):
    __tablename__ = "ai_knowledge_sources"
    workspace_id: Mapped[UUID] = mapped_column(primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    branch_id: Mapped[UUID | None]
    name: Mapped[str] = mapped_column(String(150))
    source_type: Mapped[str] = mapped_column(String(20))
    content_type: Mapped[str] = mapped_column(String(100))
    content: Mapped[str]
    version: Mapped[int] = mapped_column(Integer, default=1)
    processing_state: Mapped[str] = mapped_column(String(20), default="ready")
    enabled: Mapped[bool] = mapped_column(default=True)
    created_by: Mapped[UUID]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "branch_id"], ["branches.workspace_id", "branches.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["workspace_id", "created_by"], ["memberships.workspace_id", "memberships.user_id"], ondelete="RESTRICT"),
        Index("ai_knowledge_sources_page", "workspace_id", "enabled", "updated_at", "id"),
    )


class EmployeeKnowledge(Base):
    __tablename__ = "ai_employee_knowledge"
    workspace_id: Mapped[UUID] = mapped_column(primary_key=True)
    employee_id: Mapped[UUID] = mapped_column(primary_key=True)
    source_id: Mapped[UUID] = mapped_column(primary_key=True)
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "employee_id"], ["ai_employees.workspace_id", "ai_employees.id"], ondelete="CASCADE"),
        ForeignKeyConstraint(["workspace_id", "source_id"], ["ai_knowledge_sources.workspace_id", "ai_knowledge_sources.id"], ondelete="CASCADE"),
    )


class EmployeeCallRecord(Base):
    __tablename__ = "employee_call_records"
    workspace_id: Mapped[UUID] = mapped_column(primary_key=True)
    call_id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    branch_id: Mapped[UUID | None]
    employee_id: Mapped[UUID]
    employee_version_id: Mapped[UUID]
    initiated_by: Mapped[UUID]
    customer_id: Mapped[UUID | None]
    direction: Mapped[str] = mapped_column(String(12))
    session_status: Mapped[str] = mapped_column(String(20), default="admitted")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    connected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    provider: Mapped[str] = mapped_column(String(40), default="gemini_live")
    model_id: Mapped[str] = mapped_column(String(100))
    voice_id: Mapped[str] = mapped_column(String(100))
    tool_outcomes: Mapped[list] = mapped_column(JSONB, default=list)
    identity_status: Mapped[str] = mapped_column(String(24), default="unknown")
    identity_method: Mapped[str | None] = mapped_column(String(32))
    purpose_disclosed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    crm_access_consent: Mapped[str] = mapped_column(String(16), default="pending")
    recording_consent: Mapped[str] = mapped_column(String(16), default="pending")
    recording_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    transcript_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    transcript: Mapped[list | None] = mapped_column(JSONB)
    recording_ref: Mapped[str | None] = mapped_column(String(500))
    retention_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    content_deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_category: Mapped[str | None] = mapped_column(String(64))
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "branch_id"], ["branches.workspace_id", "branches.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["workspace_id", "employee_id"], ["ai_employees.workspace_id", "ai_employees.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["workspace_id", "employee_id", "employee_version_id"],
                             ["ai_employee_versions.workspace_id", "ai_employee_versions.employee_id", "ai_employee_versions.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["workspace_id", "initiated_by"], ["memberships.workspace_id", "memberships.user_id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["workspace_id", "customer_id"], ["crm_contacts.workspace_id", "crm_contacts.id"], ondelete="RESTRICT"),
        Index("employee_calls_recent", "workspace_id", "started_at", "call_id"),
        Index("employee_calls_retention", "workspace_id", "retention_expires_at"),
    )


class EmployeeCallTicket(Base):
    __tablename__ = "employee_call_tickets"
    token_digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    workspace_id: Mapped[UUID]
    call_id: Mapped[UUID]
    user_id: Mapped[UUID]
    session_digest: Mapped[str] = mapped_column(String(64))
    branch_id: Mapped[UUID | None]
    employee_id: Mapped[UUID]
    employee_version_id: Mapped[UUID]
    direction: Mapped[str] = mapped_column(String(12))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "call_id"], ["employee_call_records.workspace_id", "employee_call_records.call_id"], ondelete="CASCADE"),
        ForeignKeyConstraint(["workspace_id", "user_id"], ["memberships.workspace_id", "memberships.user_id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["workspace_id", "branch_id"], ["branches.workspace_id", "branches.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["workspace_id", "employee_id", "employee_version_id"],
                             ["ai_employee_versions.workspace_id", "ai_employee_versions.employee_id", "ai_employee_versions.id"], ondelete="RESTRICT"),
        Index("employee_call_tickets_expiry", "expires_at"),
    )


class EmployeeCallConsent(Base):
    __tablename__ = "employee_call_consents"
    workspace_id: Mapped[UUID] = mapped_column(primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    call_id: Mapped[UUID]
    actor_id: Mapped[UUID]
    kind: Mapped[str] = mapped_column(String(24))
    status: Mapped[str] = mapped_column(String(16))
    verification_method: Mapped[str | None] = mapped_column(String(32))
    purpose_disclosed: Mapped[bool] = mapped_column(Boolean, default=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "call_id"], ["employee_call_records.workspace_id", "employee_call_records.call_id"], ondelete="CASCADE"),
        ForeignKeyConstraint(["workspace_id", "actor_id"], ["memberships.workspace_id", "memberships.user_id"], ondelete="RESTRICT"),
        Index("employee_call_consents_call", "workspace_id", "call_id", "occurred_at"),
    )


class EmployeeCallActionApproval(Base):
    __tablename__ = "employee_call_action_approvals"
    workspace_id: Mapped[UUID] = mapped_column(primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    call_id: Mapped[UUID]
    tool_id: Mapped[str] = mapped_column(String(80))
    argument_digest: Mapped[str] = mapped_column(String(64))
    arguments: Mapped[dict] = mapped_column(JSONB, default=dict)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    authorized_by: Mapped[UUID | None]
    authorized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "call_id"], ["employee_call_records.workspace_id", "employee_call_records.call_id"], ondelete="CASCADE"),
        ForeignKeyConstraint(["workspace_id", "authorized_by"], ["memberships.workspace_id", "memberships.user_id"], ondelete="RESTRICT"),
        UniqueConstraint("workspace_id", "call_id", "tool_id", "argument_digest"),
        Index("employee_call_actions_pending", "workspace_id", "call_id", "status"),
    )


class EmployeeCallHandoff(Base):
    __tablename__ = "employee_call_handoffs"
    workspace_id: Mapped[UUID] = mapped_column(primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    call_id: Mapped[UUID]
    status: Mapped[str] = mapped_column(String(16), default="requested")
    next_step: Mapped[str] = mapped_column(Text, default="")
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "call_id"], ["employee_call_records.workspace_id", "employee_call_records.call_id"], ondelete="CASCADE"),
        UniqueConstraint("workspace_id", "call_id"),
    )


MODELS = (Employee, EmployeeVersion, KnowledgeSource, EmployeeKnowledge, EmployeeCallRecord,
          EmployeeCallTicket, EmployeeCallConsent, EmployeeCallActionApproval, EmployeeCallHandoff)
