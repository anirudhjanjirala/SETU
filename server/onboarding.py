"""Phase 12 — Dynamic Business Onboarding, Industry Templates & Personalisation."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from server.crm_models import FieldDefinition, ObjectDefinition, Pipeline, Stage, Terminology
from server.employee_models import Employee
from server.identity import DB, protect_write
from server.models import WorkspaceProfile
from server.workspaces import Authorized, audit

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES_PATH = ROOT / "config" / "industry_templates.json"
HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")

templates_router = APIRouter(prefix="/api/v1/onboarding")
router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}/onboarding", dependencies=[Depends(protect_write)])


def load_templates() -> list[dict]:
    data = json.loads(TEMPLATES_PATH.read_text(encoding="utf-8"))
    return list(data.get("templates", []))


def find_template(key: str) -> dict:
    for tpl in load_templates():
        if tpl["key"] == key:
            return tpl
    raise HTTPException(404, "Industry template not found.")


class ProfileUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    category: str | None = Field(default=None, max_length=80)
    industry: str | None = Field(default=None, max_length=80)
    description: str | None = Field(default=None, max_length=2000)
    logo_url: str | None = Field(default=None, max_length=500)
    brand_color: str | None = Field(default=None, max_length=20)
    accent_color: str | None = Field(default=None, max_length=20)
    website: str | None = Field(default=None, max_length=300)
    country: str | None = Field(default=None, max_length=80)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    timezone: str | None = Field(default=None, max_length=80)
    default_language: Literal["te", "hi", "ta", "en"] | None = None
    contact_email: str | None = Field(default=None, max_length=320)
    contact_phone: str | None = Field(default=None, max_length=40)
    business_hours: dict | None = None
    working_days: list[str] | None = None
    holidays: list[str] | None = None
    departments: list[str] | None = None
    objectives: list[str] | None = None
    enabled_modules: list[str] | None = None
    default_branch_id: UUID | None = None
    notification_prefs: dict | None = None
    onboarding_step: int | None = Field(default=None, ge=1, le=7)


class ApplyTemplateInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    template_key: str = Field(min_length=1, max_length=80)
    create_draft_employee: bool = False
    employee_name: str = Field(default="", max_length=150)
    employee_role: str = Field(default="", max_length=150)
    preferred_language: Literal["te", "hi", "ta", "en"] = "en"
    supported_languages: list[Literal["te", "hi", "ta", "en"]] = Field(default_factory=lambda: ["en"])


def _get_or_create_profile(db, workspace_id: UUID) -> WorkspaceProfile:
    row = db.get(WorkspaceProfile, workspace_id)
    if not row:
        row = WorkspaceProfile(workspace_id=workspace_id)
        db.add(row)
        db.flush()
    return row


def _public_profile(row: WorkspaceProfile) -> dict:
    return {
        "workspace_id": str(row.workspace_id),
        "category": row.category,
        "industry": row.industry,
        "description": row.description,
        "logo_url": row.logo_url,
        "brand_color": row.brand_color,
        "accent_color": row.accent_color,
        "website": row.website,
        "country": row.country,
        "currency": row.currency,
        "timezone": row.timezone,
        "default_language": row.default_language,
        "contact_email": row.contact_email,
        "contact_phone": row.contact_phone,
        "business_hours": row.business_hours or {},
        "working_days": row.working_days or [],
        "holidays": row.holidays or [],
        "departments": row.departments or [],
        "objectives": row.objectives or [],
        "enabled_modules": row.enabled_modules or [],
        "default_branch_id": str(row.default_branch_id) if row.default_branch_id else None,
        "notification_prefs": row.notification_prefs or {},
        "onboarding_step": row.onboarding_step,
        "onboarding_completed": row.onboarding_completed,
        "onboarding_completed_at": row.onboarding_completed_at,
        "applied_template": row.applied_template,
        "updated_at": row.updated_at,
    }


@templates_router.get("/templates")
def list_templates():
    return {
        "templates": [
            {
                "key": t["key"], "name": t["name"], "category": t["category"],
                "description": t["description"], "terminology": t["terminology"],
                "employee_role": t["employee_role"], "objectives": t["objectives"],
                "knowledge_categories": t["knowledge_categories"], "modules": t["modules"],
                "object": t["object"], "pipeline": t["pipeline"], "fields": t["fields"],
            }
            for t in load_templates()
        ]
    }


@templates_router.get("/templates/{key}")
def get_template(key: str):
    return find_template(key)


@router.get("/profile")
def get_profile(access: Authorized, db: DB):
    row = _get_or_create_profile(db, access.workspace.id)
    return _public_profile(row)


@router.patch("/profile")
def update_profile(body: ProfileUpdate, access: Authorized, db: DB):
    access.require("workspace.update")
    row = _get_or_create_profile(db, access.workspace.id)
    data = body.model_dump(exclude_unset=True)
    for color_key in ("brand_color", "accent_color"):
        if color_key in data and data[color_key] and not HEX_COLOR.fullmatch(data[color_key]):
            raise HTTPException(422, f"{color_key} must be a 6-digit hex color like #116b59.")
    if "logo_url" in data and data["logo_url"]:
        if not data["logo_url"].startswith(("https://", "http://", "/")):
            raise HTTPException(422, "logo_url must start with https://, http://, or /.")
    if "timezone" in data and data["timezone"]:
        try:
            from zoneinfo import ZoneInfo
            ZoneInfo(data["timezone"])
        except Exception:
            raise HTTPException(422, "Invalid IANA timezone.") from None
    for k, v in data.items():
        if v is not None:
            setattr(row, k, v)
    if "industry" in data and data["industry"]:
        access.workspace.industry = data["industry"]
    row.updated_at = datetime.now(timezone.utc)
    audit(db, access, "workspace.profile.updated", role=f"step:{row.onboarding_step}")
    return _public_profile(row)


@router.post("/apply-template")
def apply_template(body: ApplyTemplateInput, access: Authorized, db: DB):
    """Idempotently apply an industry template using the existing CRM engine.

    Never auto-publishes AI employees (creates draft only when requested).
    """
    access.require("workspace.update")
    access.require("crm.configure")
    tpl = find_template(body.template_key)
    wid = access.workspace.id
    profile = _get_or_create_profile(db, wid)

    # 1. Apply terminology (existing crm_labels)
    for key, label in tpl.get("terminology", {}).items():
        existing_label = db.scalar(select(Terminology).where(
            Terminology.workspace_id == wid, Terminology.key == key))
        if not existing_label:
            db.add(Terminology(workspace_id=wid, key=key, label=label))
        else:
            existing_label.label = label

    # 2. Create custom object if defined and absent
    obj_created = False
    tpl_obj = tpl.get("object")
    if tpl_obj:
        existing_obj = db.scalar(select(ObjectDefinition).where(
            ObjectDefinition.workspace_id == wid, ObjectDefinition.key == tpl_obj["key"]))
        if not existing_obj:
            db.add(ObjectDefinition(workspace_id=wid, key=tpl_obj["key"], name=tpl_obj["name"], plural=tpl_obj["plural"]))
            obj_created = True

    # 3. Create custom fields if absent
    fields_created = 0
    for fdef in tpl.get("fields", []):
        existing_field = db.scalar(select(FieldDefinition).where(
            FieldDefinition.workspace_id == wid, FieldDefinition.entity == fdef["entity"], FieldDefinition.key == fdef["key"]))
        if not existing_field:
            db.add(FieldDefinition(
                workspace_id=wid, entity=fdef["entity"], key=fdef["key"], label=fdef["label"],
                kind=fdef["kind"], required=bool(fdef.get("required", False)),
                choices=fdef.get("choices", []), rules={}, position=int(fdef.get("position", 0)),
            ))
            fields_created += 1

    # 4. Create pipeline + stages if absent
    pipe_created = False
    tpl_pipe = tpl.get("pipeline")
    if tpl_pipe:
        existing_pipe = db.scalar(select(Pipeline).where(
            Pipeline.workspace_id == wid, Pipeline.name == tpl_pipe["name"], Pipeline.archived.is_(False)))
        if not existing_pipe:
            existing_pipe = Pipeline(workspace_id=wid, name=tpl_pipe["name"], description=f"{tpl['name']} template pipeline")
            db.add(existing_pipe)
            db.flush()
            pipe_created = True
            stages = tpl_pipe.get("stages", [])
            for idx, stage_name in enumerate(stages):
                low = stage_name.lower()
                category = "lost" if low in {"lost", "dropped", "cancelled", "rejected", "churned", "declined", "no-show"} else (
                    "won" if low in {"won", "booked", "enrolled", "awarded", "delivered", "completed", "paid", "fulfilled", "confirmed", "joined", "retained", "approved", "po received", "served", "checked out", "recovered"} else "open"
                )
                db.add(Stage(
                    workspace_id=wid, pipeline_id=existing_pipe.id, name=stage_name,
                    position=idx, category=category, status="active",
                ))

    # 5. Optional draft AI employee (idempotent by name, NEVER auto-published!)
    employee_id = None
    if body.create_draft_employee:
        access.require("agents.manage")
        emp_name = body.employee_name.strip() or "Neha"
        existing_emp = db.scalar(select(Employee).where(
            Employee.workspace_id == wid, Employee.name == emp_name, Employee.archived.is_(False)))
        if existing_emp:
            employee_id = str(existing_emp.id)
        else:
            langs = list(dict.fromkeys(body.supported_languages or [body.preferred_language]))
            pref = body.preferred_language if body.preferred_language in langs else langs[0]
            cfg = {
                "business_role": body.employee_role.strip() or tpl["employee_role"],
                "department": "",
                "personality": "Warm, clear and patient.",
                "communication_style": "Let the customer finish; ask one focused question at a time.",
                "supported_languages": langs,
                "preferred_language": pref,
                "voice_provider": "gemini_live",
                "voice_id": "te-in-csagent-5",
                "system_instructions": f"You are {emp_name}, AI assistant for {access.workspace.name}. Use only approved workspace knowledge.",
                "enabled_tools": ["knowledge.search", "human.handoff", "call.end"],
                "knowledge_source_ids": [],
                "working_hours": profile.business_hours or {},
                "escalation": {},
                "confirmation_tools": ["crm.upsert_lead", "crm.add_note", "crm.create_followup"],
                "greeting": f"Hello, {access.workspace.name} nunchi {emp_name} maatlaadutunnaanu.",
                "call_ending": "Thank you for calling. Have a great day.",
            }
            new_emp = Employee(
                workspace_id=wid, created_by=access.membership.user_id,
                name=emp_name, description=f"{tpl['name']} draft AI employee",
                draft_config=cfg, status="draft",
            )
            db.add(new_emp)
            db.flush()
            employee_id = str(new_emp.id)

    profile.industry = tpl["key"]
    profile.category = tpl["category"]
    profile.applied_template = tpl["key"]
    profile.enabled_modules = tpl.get("modules", profile.enabled_modules)
    if not profile.objectives:
        profile.objectives = tpl.get("objectives", [])
    access.workspace.industry = tpl["key"]
    audit(db, access, "onboarding.template.applied", role=tpl["key"])
    return {
        "applied_template": tpl["key"],
        "terminology_updated": len(tpl.get("terminology", {})),
        "custom_object_created": obj_created,
        "fields_created": fields_created,
        "pipeline_created": pipe_created,
        "draft_employee_id": employee_id,
        "auto_published": False,
    }


@router.post("/complete")
def complete_onboarding(access: Authorized, db: DB):
    access.require("workspace.update")
    profile = _get_or_create_profile(db, access.workspace.id)
    missing = []
    if not profile.industry or profile.industry == "custom" and not profile.applied_template:
        missing.append("industry_template")
    if not profile.description:
        missing.append("business_description")
    profile.onboarding_completed = True
    profile.onboarding_step = 7
    profile.onboarding_completed_at = datetime.now(timezone.utc)
    audit(db, access, "onboarding.completed", role=profile.industry)
    return {
        "onboarding_completed": True,
        "missing_optional": missing,
        "provider_status": "mock_or_unconfigured",
        "auto_published_employees": False,
        "profile": _public_profile(profile),
    }
