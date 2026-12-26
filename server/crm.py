"""PostgreSQL-only CRM routes scoped by Phase 2 membership."""

from datetime import datetime, timezone
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select

from server.crm_csv import ImportRequest, export_page, import_rows
from server.crm_models import MODELS, Activity, Company, Contact, ContactTag, Deal, Followup, Lead, Pipeline, Stage, Tag, Task, Terminology
from server.models import Membership, Workspace
from server.crm_service import CRM, flush, public
from server.crm_validation import DEFAULTS, ContactInput, Label, validate_input
from server.identity import DB, protect_write
from server.workspaces import Authorized, audit, read_branch

router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}/crm", dependencies=[Depends(protect_write)])
Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0, le=10000000)]


def service(db: DB, access: Authorized):
    return CRM(db, access)


Store = Annotated[CRM, Depends(service)]


def collection(kind):
    if kind not in MODELS or kind == "terminology":
        raise HTTPException(404, "Unknown CRM collection.")
    return MODELS[kind]


@router.get("/terminology")
def terminology(crm: Store):
    return {**DEFAULTS, **{row.key: row.label for row in crm.db.scalars(crm.query(Terminology))}}


@router.patch("/terminology")
def labels(body: dict[str, Label], crm: Store):
    crm.access.require("crm.configure")
    if body.keys() - DEFAULTS.keys() or not all(value.strip() for value in body.values()):
        raise HTTPException(422, "Invalid terminology.")
    for key, label in body.items():
        row = crm.db.scalar(crm.query(Terminology).where(Terminology.key == key).with_for_update())
        if row:
            row.label = label.strip()
        else:
            crm.db.add(Terminology(workspace_id=crm.wid, key=key, label=label.strip()))
    audit(crm.db, crm.access, "crm.terminology.updated")
    flush(crm.db)
    return terminology(crm)


@router.post("/contacts/duplicates")
def duplicates(body: dict, crm: Store):
    if body.keys() - {"email", "phone"}:
        raise HTTPException(422, "Provide phone or email.")
    data = validate_input(ContactInput, {"name": "Lookup", **body})
    return {"possible_matches": crm.matches(data.email, data.phone)}


@router.post("/contacts/import")
def csv_import(body: ImportRequest, crm: Store):
    return import_rows(crm, body)


@router.get("/contacts/export")
def csv_export(crm: Store, offset: Offset = 0, limit: Limit = 100,
               branch_id: UUID | None = None, tag_id: UUID | None = None,
               q: Annotated[str, Query(max_length=150)] = ""):
    if branch_id:
        read_branch(crm.db, crm.access, branch_id)
    return export_page(crm, offset, limit, branch_id, q, tag_id)


def timeline_query(kind: str, row_id: UUID, crm: CRM):
    models = {"contacts": Contact, "companies": Company, "leads": Lead, "deals": Deal}
    if kind not in models:
        raise HTTPException(404, "Timeline unavailable.")
    row = crm.find(models[kind], row_id, archived=None)
    stmt = crm.query(Activity)
    if kind == "contacts":
        stmt = stmt.where(Activity.contact_id == row.id)
    elif kind == "companies":
        linked_contacts = crm.query(Contact).where(Contact.company_id == row.id).with_only_columns(Contact.id)
        stmt = stmt.where(Activity.contact_id.in_(linked_contacts))
    elif kind == "leads":
        stmt = stmt.where(or_(Activity.lead_id == row.id,
                              Activity.contact_id == row.contact_id))
    else:
        stmt = stmt.where(Activity.deal_id == row.id)
    return stmt


@router.get("/{kind}/{row_id}/timeline")
def timeline(kind: str, row_id: UUID, crm: Store, offset: Offset = 0, limit: Limit = 50):
    stmt = timeline_query(kind, row_id, crm)
    stmt = stmt.order_by(Activity.created_at.desc(), Activity.id.desc())
    return [public(row) for row in crm.db.scalars(stmt.offset(offset).limit(limit))]


@router.get("/overview")
def overview(crm: Store, branch_id: UUID | None = None):
    if branch_id:
        read_branch(crm.db, crm.access, branch_id)

    def visible(model):
        stmt = crm.query(model)
        if branch_id:
            stmt = stmt.where(model.branch_id == branch_id)
        return stmt

    def count(model, condition=None):
        stmt = visible(model)
        if condition is not None:
            stmt = stmt.where(condition)
        return int(crm.db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)

    now = datetime.now(timezone.utc)
    deals = visible(Deal).subquery()
    deal_rows = crm.db.execute(select(deals.c.pipeline_id, deals.c.currency, func.count(deals.c.id),
                                       func.coalesce(func.sum(deals.c.value), 0))
        .select_from(deals.join(Stage, (Stage.workspace_id == deals.c.workspace_id) &
                                        (Stage.id == deals.c.stage_id)))
        .where(Stage.category == "open", Stage.status == "active")
        .group_by(deals.c.pipeline_id, deals.c.currency)).all()
    summary = {}
    for pipeline_id, currency, deals, value in deal_rows:
        entry = summary.setdefault(str(pipeline_id), {"deal_count": 0, "values_by_currency": {}})
        entry["deal_count"] += int(deals)
        entry["values_by_currency"][currency] = str(value)
    pipelines = [{"id": str(row.id), "name": row.name,
                  **summary.get(str(row.id), {"deal_count": 0, "values_by_currency": {}})}
                 for row in crm.db.scalars(visible(Pipeline).order_by(Pipeline.name, Pipeline.id))]
    recent = crm.db.scalars(visible(Activity).order_by(Activity.created_at.desc(), Activity.id.desc()).limit(12))
    return {
        "contacts": count(Contact),
        "open_leads": count(Lead, Lead.status.in_(["new", "qualified"])),
        "active_deals": sum(entry["deal_count"] for entry in summary.values()),
        "open_tasks": count(Task, Task.status == "open"),
        "followups_due": count(Followup, (Followup.status == "open") & (Followup.due_at <= now)),
        "pipeline_summary": pipelines,
        "recent_activities": [public(row) for row in recent],
    }


@router.post("/pipelines/defaults")
def initialize_pipeline(crm: Store):
    crm.access.require("crm.pipelines")
    # Serialize initialization with other pipeline creates. Never replace a configured funnel.
    crm.db.execute(select(Workspace.id).where(Workspace.id == crm.wid).with_for_update())
    existing = crm.db.scalar(crm.query(Pipeline, archived=None).where(Pipeline.branch_id.is_(None)).limit(1))
    if existing:
        return {"created": False, "pipeline": public(existing)}
    pipeline = crm.save("pipelines", {"name": "Sales"})
    for position, category in enumerate(("open", "won", "lost")):
        crm.save("stages", {"name": category.title(), "pipeline_id": pipeline.id,
                            "category": category, "position": position})
    return {"created": True, "pipeline": public(pipeline)}


@router.get("/{kind}")
def listing(kind: str, crm: Store, offset: Offset = 0, limit: Limit = 50,
            q: Annotated[str, Query(max_length=150)] = "", archived: bool = False,
            branch_id: UUID | None = None, contact_id: UUID | None = None,
            pipeline_id: UUID | None = None, stage_id: UUID | None = None,
            object_id: UUID | None = None, status: str | None = None, entity: str | None = None,
            tag_id: UUID | None = None, assignee_id: UUID | None = None,
            sort: Literal["created_at", "updated_at", "name", "position", "due_at", "value"] | None = None,
            descending: bool = False):
    model = collection(kind)
    stmt = crm.query(model, archived)
    if branch_id:
        read_branch(crm.db, crm.access, branch_id)
    if tag_id is not None:
        if kind != "contacts":
            raise HTTPException(422, "Tag filtering is available for contacts only.")
        crm.find(Tag, tag_id)
        links = crm.query(ContactTag).where(ContactTag.tag_id == tag_id).with_only_columns(ContactTag.contact_id)
        stmt = stmt.where(Contact.id.in_(links))
    if assignee_id is not None:
        if not hasattr(model, "assignee_id"):
            raise HTTPException(422, "Assignee filtering is unavailable for this collection.")
        member = crm.db.get(Membership, (crm.wid, assignee_id))
        if not member or not member.active:
            raise HTTPException(404, "Assignee unavailable.")
        stmt = stmt.where(model.assignee_id == assignee_id)
    for key, value in {"branch_id": branch_id, "contact_id": contact_id, "pipeline_id": pipeline_id,
                       "stage_id": stage_id, "object_id": object_id, "status": status, "entity": entity}.items():
        if value is not None:
            if not hasattr(model, key):
                raise HTTPException(422, "Unsupported filter.")
            stmt = stmt.where(getattr(model, key) == value)
    if q:
        columns = [getattr(model, key) for key in ("name", "phone", "email", "body", "label", "key", "kind")
                   if hasattr(model, key)]
        if not columns:
            raise HTTPException(422, "Search unavailable.")
        stmt = stmt.where(or_(*(column.icontains(q, autoescape=True) for column in columns)))
    sort = sort or ("position" if kind in {"fields", "stages"} else "created_at")
    if not hasattr(model, sort):
        raise HTTPException(422, "Unsupported sort.")
    column = getattr(model, sort)
    stmt = stmt.order_by(column.desc() if descending else column, model.id)
    return [public(row) for row in crm.db.scalars(stmt.offset(offset).limit(limit))]


@router.get("/{kind}/{row_id}")
def detail(kind: str, row_id: UUID, crm: Store):
    return public(crm.find(collection(kind), row_id, archived=None))


@router.post("/{kind}", status_code=201)
def create(kind: str, body: dict, crm: Store):
    return public(crm.save(kind, body))


@router.patch("/{kind}/{row_id}")
def update(kind: str, row_id: UUID, body: dict, crm: Store):
    return public(crm.save(kind, body, row_id))


@router.delete("/{kind}/{row_id}")
def archive(kind: str, row_id: UUID, crm: Store):
    return public(crm.archive(kind, row_id))

