"""Relational CRM tables. All references include the workspace key."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, ForeignKeyConstraint, Index, Numeric, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from server.models import Base


def link(column, table, target="id"):
    return ForeignKeyConstraint(["workspace_id", column], [table + ".workspace_id", table + "." + target],
                                ondelete="RESTRICT")


class Owned:
    workspace_id: Mapped[UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="RESTRICT"), primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    archived: Mapped[bool] = mapped_column(default=False)


class Scoped(Owned):
    branch_id: Mapped[UUID | None]


class Record(Scoped):
    name: Mapped[str]
    custom: Mapped[dict] = mapped_column(JSONB, default=dict)


def branch():
    return link("branch_id", "branches")


def contact():
    return link("contact_id", "crm_contacts")


class Company(Record, Base):
    __tablename__ = "crm_companies"
    website: Mapped[str | None]
    __table_args__ = (branch(),)


class Contact(Record, Base):
    __tablename__ = "crm_contacts"
    company_id: Mapped[UUID | None]
    phone: Mapped[str | None]
    email: Mapped[str | None]
    preference: Mapped[str | None]
    __table_args__ = (branch(), link("company_id", "crm_companies"),
                      Index("contact_phone", "workspace_id", "phone"),
                      Index("contact_email", "workspace_id", "email"))


class Lead(Record, Base):
    __tablename__ = "crm_leads"
    contact_id: Mapped[UUID]
    source: Mapped[str | None]
    status: Mapped[str]
    priority: Mapped[str]
    assignee_id: Mapped[UUID | None]
    __table_args__ = (branch(), contact(), link("assignee_id", "memberships", "user_id"),
                      Index("lead_owner_status", "workspace_id", "assignee_id", "status"))


class Pipeline(Scoped, Base):
    __tablename__ = "crm_pipelines"
    name: Mapped[str]
    description: Mapped[str]
    __table_args__ = (branch(),)


class Stage(Scoped, Base):
    __tablename__ = "crm_stages"
    name: Mapped[str]
    pipeline_id: Mapped[UUID]
    position: Mapped[int]
    category: Mapped[str]
    status: Mapped[str]
    __table_args__ = (branch(), link("pipeline_id", "crm_pipelines"),
                      UniqueConstraint("workspace_id", "pipeline_id", "position"),
                      UniqueConstraint("workspace_id", "pipeline_id", "id"))


class Deal(Record, Base):
    __tablename__ = "crm_deals"
    contact_id: Mapped[UUID]
    pipeline_id: Mapped[UUID]
    stage_id: Mapped[UUID]
    value: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    currency: Mapped[str]
    expected_close: Mapped[date | None]
    assignee_id: Mapped[UUID | None]
    lost_reason: Mapped[str | None]
    __table_args__ = (branch(), contact(), link("assignee_id", "memberships", "user_id"),
                      ForeignKeyConstraint(["workspace_id", "pipeline_id", "stage_id"],
                                           ["crm_stages.workspace_id", "crm_stages.pipeline_id", "crm_stages.id"],
                                           ondelete="RESTRICT"),
                      Index("deal_funnel", "workspace_id", "pipeline_id", "stage_id"))


class Tag(Scoped, Base):
    __tablename__ = "crm_tags"
    name: Mapped[str]
    __table_args__ = (branch(),)


class ContactTag(Scoped, Base):
    __tablename__ = "crm_contact_tags"
    contact_id: Mapped[UUID]
    tag_id: Mapped[UUID]
    __table_args__ = (branch(), contact(), link("tag_id", "crm_tags"),
                      UniqueConstraint("workspace_id", "contact_id", "tag_id"))


class Note(Scoped, Base):
    __tablename__ = "crm_notes"
    contact_id: Mapped[UUID]
    body: Mapped[str]
    __table_args__ = (branch(), contact())


class WorkItem(Scoped):
    contact_id: Mapped[UUID]
    name: Mapped[str]
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str]
    assignee_id: Mapped[UUID | None]


class Task(WorkItem, Base):
    __tablename__ = "crm_tasks"
    __table_args__ = (branch(), contact(), link("assignee_id", "memberships", "user_id"))


class Followup(WorkItem, Base):
    __tablename__ = "crm_followups"
    __table_args__ = (branch(), contact(), link("assignee_id", "memberships", "user_id"))


class Terminology(Owned, Base):
    __tablename__ = "crm_labels"
    key: Mapped[str]
    label: Mapped[str]
    __table_args__ = (UniqueConstraint("workspace_id", "key"),)


class ObjectDefinition(Owned, Base):
    __tablename__ = "crm_objects"
    key: Mapped[str]
    name: Mapped[str]
    plural: Mapped[str]
    __table_args__ = (UniqueConstraint("workspace_id", "key"),)


class FieldDefinition(Owned, Base):
    __tablename__ = "crm_fields"
    entity: Mapped[str]
    object_id: Mapped[UUID | None]
    key: Mapped[str]
    label: Mapped[str]
    kind: Mapped[str]
    required: Mapped[bool]
    choices: Mapped[list] = mapped_column(JSONB)
    rules: Mapped[dict] = mapped_column(JSONB)
    position: Mapped[int]
    __table_args__ = (link("object_id", "crm_objects"), UniqueConstraint("workspace_id", "entity", "key"))


class CustomRecord(Record, Base):
    __tablename__ = "crm_records"
    object_id: Mapped[UUID]
    contact_id: Mapped[UUID | None]
    company_id: Mapped[UUID | None]
    deal_id: Mapped[UUID | None]
    __table_args__ = (branch(), link("object_id", "crm_objects"), contact(),
                      link("company_id", "crm_companies"), link("deal_id", "crm_deals"),
                      Index("record_type", "workspace_id", "object_id"))


class SourceReference(Scoped, Base):
    __tablename__ = "crm_sources"
    contact_id: Mapped[UUID]
    kind: Mapped[str]
    external_id: Mapped[UUID]
    __table_args__ = (branch(), contact(), UniqueConstraint("workspace_id", "kind", "external_id"))


class Activity(Scoped, Base):
    __tablename__ = "crm_activities"
    contact_id: Mapped[UUID | None]
    kind: Mapped[str]
    actor_id: Mapped[UUID]
    note_id: Mapped[UUID | None]
    task_id: Mapped[UUID | None]
    followup_id: Mapped[UUID | None]
    source_id: Mapped[UUID | None]
    deal_id: Mapped[UUID | None]
    previous_stage_id: Mapped[UUID | None]
    stage_id: Mapped[UUID | None]
    assignee_id: Mapped[UUID | None]
    lead_id: Mapped[UUID | None]
    __table_args__ = (branch(), contact(), link("actor_id", "memberships", "user_id"),
                      link("note_id", "crm_notes"), link("task_id", "crm_tasks"),
                      link("followup_id", "crm_followups"), link("source_id", "crm_sources"),
                      link("deal_id", "crm_deals"), link("previous_stage_id", "crm_stages"),
                      link("stage_id", "crm_stages"), link("assignee_id", "memberships", "user_id"),
                      link("lead_id", "crm_leads"),
                      Index("contact_timeline", "workspace_id", "contact_id", "created_at", "id"),
                      Index("lead_timeline", "workspace_id", "lead_id", "created_at", "id"))


MODELS = {
    "contacts": Contact, "companies": Company, "leads": Lead, "deals": Deal,
    "pipelines": Pipeline, "stages": Stage, "tags": Tag, "contact-tags": ContactTag,
    "notes": Note, "tasks": Task, "follow-ups": Followup, "activities": Activity,
    "objects": ObjectDefinition, "fields": FieldDefinition, "records": CustomRecord,
    "sources": SourceReference, "terminology": Terminology,
}

for model in MODELS.values():
    Index(model.__tablename__ + "_page", model.workspace_id, model.archived, model.created_at, model.id)

