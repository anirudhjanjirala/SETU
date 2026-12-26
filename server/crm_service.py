"""CRM operations inside the authenticated Phase 2 request transaction."""

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError

from server.crm_models import (
    MODELS, Activity, Company, Contact, CustomRecord, Deal, FieldDefinition, Lead, ObjectDefinition,
    Pipeline, Record, Scoped, SourceReference, Stage, Tag,
)
from server.crm_validation import CORE, DEFAULTS, SCHEMAS, custom_values, validate_input
from server.models import BranchGrant, Membership, User, Workspace
from server.workspaces import Access, audit, read_branch


def public(row):
    return {column.name: getattr(row, column.name) for column in row.__table__.columns
            if column.name != "workspace_id"}


def flush(db):
    try:
        db.flush()
    except IntegrityError:
        raise HTTPException(409, "Conflicting key, position or relationship.") from None


class CRM:
    def __init__(self, db, access: Access):
        access.require("crm.read")
        self.db = db
        self.access = access
        self.wid = access.workspace.id
        self.actor = access.membership.user_id

    def query(self, model, archived=False):
        stmt = select(model).where(model.workspace_id == self.wid)
        if archived is not None:
            stmt = stmt.where(model.archived == archived)
        if issubclass(model, Scoped) and self.access.membership.role not in {"Owner", "Admin"}:
            allowed = select(BranchGrant.branch_id).where(
                BranchGrant.workspace_id == self.wid, BranchGrant.user_id == self.actor)
            stmt = stmt.where(or_(model.branch_id.is_(None), model.branch_id.in_(allowed)))
        if model in (Activity, SourceReference) and "calls.read" not in self.access.permissions:
            stmt = stmt.where(model.kind != "call")
        return stmt

    def find(self, model, row_id, lock=False, archived=False):
        stmt = self.query(model, archived).where(model.id == row_id)
        if lock:
            stmt = stmt.with_for_update()
        row = self.db.scalar(stmt)
        if row is None:
            raise HTTPException(404, "CRM record unavailable.")
        return row

    def matches(self, email, phone, exclude=None):
        filters = []
        if email:
            filters.append(Contact.email == email)
        if phone:
            normalized_phone = func.regexp_replace(phone, "[^0-9]", "", "g")
            filters.append(func.regexp_replace(Contact.phone, "[^0-9]", "", "g") == normalized_phone)
        if not filters:
            return []
        stmt = self.query(Contact).where(or_(*filters), Contact.id != exclude).order_by(Contact.id)
        return [row.id for row in self.db.scalars(stmt.limit(20))]

    def check_links(self, values):
        branch_id = values.get("branch_id")
        if branch_id:
            read_branch(self.db, self.access, branch_id)
        for key, target in (("contact_id", Contact), ("company_id", Company), ("tag_id", Tag),
                            ("pipeline_id", Pipeline), ("deal_id", Deal)):
            if values.get(key):
                linked = self.find(target, values[key], lock=target is Pipeline)
                if linked.branch_id and linked.branch_id != branch_id:
                    raise HTTPException(422, "Linked record belongs to a different branch.")
        if values.get("assignee_id"):
            member = self.db.get(Membership, (self.wid, values["assignee_id"]))
            if not member or not member.active or not self.db.get(User, member.user_id).active:
                raise HTTPException(422, "Assignee unavailable.")
            if branch_id and member.role not in {"Owner", "Admin"}:
                if not self.db.get(BranchGrant, (self.wid, member.user_id, branch_id)):
                    raise HTTPException(422, "Assignee lacks branch access.")

    def check_deal(self, values, old):
        stage = self.find(Stage, values["stage_id"], lock=True)
        if stage.pipeline_id != values["pipeline_id"] or stage.status != "active":
            raise HTTPException(422, "Stage unavailable in this pipeline.")
        if stage.branch_id and stage.branch_id != values["branch_id"]:
            raise HTTPException(422, "Stage branch mismatch.")
        if old and old.stage_id != stage.id:
            previous = self.find(Stage, old.stage_id)
            if previous.category != "open" and stage.category != "open":
                raise HTTPException(422, "Reopen a closed deal first.")
        if stage.category == "lost" and not values["lost_reason"]:
            raise HTTPException(422, "Lost reason required.")
        if stage.category != "lost":
            values["lost_reason"] = None

    def check_fields(self, kind, values, old):
        entity = kind
        if kind == "records":
            entity = self.find(ObjectDefinition, values["object_id"], lock=True).key
        definitions = self.db.scalars(self.query(FieldDefinition).where(FieldDefinition.entity == entity))
        values["custom"] = custom_values(definitions, values["custom"], old.custom if old else {})

    def event(self, row, kind, **links):
        contact_id = row.id if isinstance(row, Contact) else getattr(row, "contact_id", None)
        if isinstance(row, Lead):
            links.setdefault("lead_id", row.id)
        self.db.add(Activity(workspace_id=self.wid, actor_id=self.actor, contact_id=contact_id,
                             branch_id=row.branch_id, kind=kind, **links))

    def save(self, kind, body, row_id=None):
        if kind not in SCHEMAS:
            raise HTTPException(404, "Unknown CRM collection.")
        permission = "crm.write"
        if kind in {"fields", "objects", "sources"}:
            permission = "crm.configure"
        if kind in {"pipelines", "stages"}:
            permission = "crm.pipelines"
        self.access.require(permission)
        model, schema = MODELS[kind], SCHEMAS[kind]
        if not row_id and kind in {"objects", "fields", "pipelines"}:
            self.db.execute(select(Workspace.id).where(Workspace.id == self.wid).with_for_update())
        old = self.find(model, row_id, lock=True) if row_id else None
        immutable = {"branch_id", "contact_id", "pipeline_id", "object_id", "key", "entity", "kind",
                     "category", "tag_id", "external_id", "choices", "rules", "required"}
        if old and (kind in {"contact-tags", "sources"} or immutable.intersection(body)):
            raise HTTPException(422, "Relationship or definition key is immutable.")
        fields = {key: getattr(old, key) for key in schema.model_fields if key != "custom"} if old else {}
        data = validate_input(schema, {**fields, **body})
        values = data.model_dump()
        if kind == "companies" and data.website:
            values["website"] = str(data.website)
        if kind == "objects" and data.key in set(MODELS) | set(DEFAULTS):
            raise HTTPException(422, "Reserved object key.")
        if not old and kind in {"objects", "fields"}:
            count = select(func.count()).select_from(model).where(model.workspace_id == self.wid, ~model.archived)
            if kind == "fields":
                count = count.where(model.entity == data.entity)
            if self.db.scalar(count) >= 100:
                raise HTTPException(409, "Configuration limit reached.")
        if kind == "fields":
            if data.entity not in CORE:
                definition = self.db.scalar(self.query(ObjectDefinition).where(ObjectDefinition.key == data.entity))
                if not definition:
                    raise HTTPException(422, "Unknown object.")
                values["object_id"] = definition.id
            values["rules"] = data.rules.model_dump(mode="json", exclude_none=True)
        if issubclass(model, Record):
            self.check_fields(kind, values, old)
        self.check_links(values)
        if kind == "deals":
            self.check_deal(values, old)
        if kind == "stages" and old and data.status == "inactive":
            self.ensure_unused(old)
        if kind == "sources" and data.kind == "call":
            self.access.require("calls.read")

        prior_stage = getattr(old, "stage_id", None)
        prior_owner = getattr(old, "assignee_id", None)
        prior_preference = getattr(old, "preference", None)
        prior_status = getattr(old, "status", None)
        if old:
            for key, value in values.items():
                setattr(old, key, value)
            row = old
        else:
            row = model(workspace_id=self.wid, **values)
            self.db.add(row)
        flush(self.db)
        if kind == "deals" and row.stage_id != prior_stage:
            self.event(row, "stage_change", deal_id=row.id, previous_stage_id=prior_stage, stage_id=row.stage_id)
        if kind == "leads" and not old:
            self.event(row, "lead_created", lead_id=row.id)
        if kind == "leads" and old and prior_status != row.status:
            self.event(row, "lead_status_change", lead_id=row.id, previous_status=prior_status, status=row.status)
        if kind == "contacts" and prior_preference != row.preference:
            self.event(row, "preference")
        item = {"tasks": "task", "follow-ups": "followup", "notes": "note", "deals": "deal", "leads": "lead"}.get(kind)
        if item and prior_owner != getattr(row, "assignee_id", None):
            self.event(row, "ownership_change", assignee_id=row.assignee_id, **{item + "_id": row.id})
        if item and item != "deal":
            self.event(row, item, **{item + "_id": row.id})
        if kind == "sources" and not old:
            self.event(row, row.kind, source_id=row.id)
        action = "updated" if old else "created"
        if prior_status and prior_status != row.status:
            action = f"{prior_status}.{row.status}"
        audit(self.db, self.access, f"crm.{kind}.{action}", target_id=row.id,
              branch_id=getattr(row, "branch_id", None))
        flush(self.db)
        # Transactional business event dispatch (SAVEPOINT-isolated so workflow errors never corrupt CRM writes)
        from server.workflow_engine import dispatch_business_event
        event_payload = {
            "kind": kind,
            "record_id": str(row.id),
            "contact_id": str(row.id if isinstance(row, Contact) else getattr(row, "contact_id", "") or "") or None,
            "lead_id": str(row.id) if isinstance(row, Lead) else None,
            "deal_id": str(row.id) if isinstance(row, Deal) else None,
            "name": getattr(row, "name", None),
            "phone": getattr(row, "phone", None),
            "email": getattr(row, "email", None),
            "status": getattr(row, "status", None),
            "assignee_id": str(getattr(row, "assignee_id", "") or "") or None,
        }
        bid = getattr(row, "branch_id", None)
        if kind == "contacts" and not old:
            dispatch_business_event(self.db, self.wid, "contact.created", f"contact.created:{row.id}", event_payload, branch_id=bid, actor_id=self.actor)
        elif kind == "leads" and not old:
            dispatch_business_event(self.db, self.wid, "lead.created", f"lead.created:{row.id}", event_payload, branch_id=bid, actor_id=self.actor)
        elif kind == "leads" and old and prior_owner != getattr(row, "assignee_id", None):
            dispatch_business_event(self.db, self.wid, "lead.assigned", f"lead.assigned:{row.id}:{row.assignee_id}", event_payload, branch_id=bid, actor_id=self.actor)
        elif kind == "leads" and old and prior_status != row.status:
            dispatch_business_event(self.db, self.wid, "lead.status_changed", f"lead.status:{row.id}:{prior_status}:{row.status}", event_payload, branch_id=bid, actor_id=self.actor)
        elif kind == "deals" and row.stage_id != prior_stage:
            dispatch_business_event(self.db, self.wid, "deal.stage_changed", f"deal.stage:{row.id}:{row.stage_id}", event_payload, branch_id=bid, actor_id=self.actor)
        return row

    def ensure_unused(self, row):
        if isinstance(row, Pipeline):
            model, condition = Stage, Stage.pipeline_id == row.id
        elif isinstance(row, Stage):
            model, condition = Deal, Deal.stage_id == row.id
        elif isinstance(row, ObjectDefinition):
            model, condition = CustomRecord, CustomRecord.object_id == row.id
        else:
            return
        if self.db.scalar(select(model.id).where(model.workspace_id == self.wid, ~model.archived, condition).limit(1)):
            raise HTTPException(409, "Active records still use this configuration.")

    def archive(self, kind, row_id):
        self.access.require("crm.archive")
        if kind not in SCHEMAS or kind == "sources":
            raise HTTPException(405, "Collection is append-only.")
        if kind in {"fields", "objects"}:
            self.access.require("crm.configure")
        if kind in {"pipelines", "stages"}:
            self.access.require("crm.pipelines")
        row = self.find(MODELS[kind], row_id, lock=True)
        self.ensure_unused(row)
        row.archived = True
        audit(self.db, self.access, f"crm.{kind}.archived", target_id=row.id)
        flush(self.db)
        return row

