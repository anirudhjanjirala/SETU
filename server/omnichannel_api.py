"""Phase 19 — Omnichannel Communication APIs (Inbox, Channels, Templates, Scheduling, Consent & Simulator)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import text

from server.channel_providers import (
    estimate_sms_segments,
    get_channel_provider,
    render_template,
    sanitize_html,
)
from server.crm_models import Contact
from server.crm_service import CRM
from server.identity import DB, protect_write
from server.workflow_engine import dispatch_business_event
from server.workspaces import Authorized, audit, read_branch

router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}/comm", dependencies=[Depends(protect_write)])

ChannelKind = Literal["whatsapp", "sms", "email", "voice", "webchat", "internal"]
OwnershipState = Literal[
    "UNASSIGNED", "AI_ASSIGNED", "AI_RESPONDING", "HUMAN_REQUESTED",
    "HUMAN_ASSIGNED", "HUMAN_ACTIVE", "WAITING_FOR_CUSTOMER", "RESOLVED", "CLOSED",
]


class ChannelInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    channel: ChannelKind
    display_name: str = Field(min_length=1, max_length=150)
    address_ref: str = Field(default="", max_length=180)
    branch_id: UUID | None = None
    provider: str = Field(default="mock", max_length=40)
    connection_status: Literal[
        "UNCONFIGURED", "CONFIGURED", "MOCK", "SANDBOX", "CONNECTED", "DEGRADED", "DISCONNECTED", "PROVIDER_BLOCKED"
    ] = "MOCK"
    settings: dict = Field(default_factory=dict)


class ConversationInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    channel: ChannelKind
    contact_id: UUID | None = None
    branch_id: UUID | None = None
    subject: str = Field(default="", max_length=250)
    priority: Literal["low", "normal", "high", "urgent"] = "normal"
    assigned_employee_id: UUID | None = None
    ownership_state: OwnershipState = "UNASSIGNED"


class OwnershipInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ownership_state: OwnershipState
    assigned_employee_id: UUID | None = None
    assigned_user_id: UUID | None = None
    escalation_reason: str | None = Field(default=None, max_length=500)


class MessageInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    direction: Literal["outbound", "internal"] = "outbound"
    sender_type: Literal["human", "ai", "system"] = "human"
    subject: str = Field(default="", max_length=250)
    body: str = Field(min_length=1, max_length=10000)
    body_html: str = Field(default="", max_length=20000)
    category: Literal["transactional", "promotional"] = "transactional"
    idempotency_key: str = Field(min_length=4, max_length=160)
    ai_generation_id: int | None = None
    attachments: list[dict] = Field(default_factory=list, max_length=10)


class InboundSimInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    channel: ChannelKind = "whatsapp"
    contact_id: UUID | None = None
    branch_id: UUID | None = None
    external_thread_id: str = Field(min_length=2, max_length=180)
    provider_message_id: str = Field(min_length=2, max_length=180)
    body: str = Field(min_length=1, max_length=10000)
    subject: str = Field(default="", max_length=250)


class DeliveryCallbackInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event_key: str = Field(min_length=2, max_length=160)
    status: Literal["sent", "delivered", "read", "failed"]
    opt_out: StrictBool = False
    reason: str = Field(default="", max_length=240)


class TemplateInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=150)
    channel: Literal["whatsapp", "sms", "email", "voice", "webchat"]
    category: Literal["transactional", "promotional", "utility", "authentication"] = "transactional"
    language: Literal["te", "hi", "ta", "en"] = "en"
    subject: str = Field(default="", max_length=250)
    body: str = Field(min_length=1, max_length=5000)
    variables: list[str] = Field(default_factory=list, max_length=30)


class RenderInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    context: dict[str, str] = Field(default_factory=dict)


class ScheduledMessageInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    conversation_id: UUID
    category: Literal["transactional", "promotional"] = "transactional"
    body: str = Field(min_length=1, max_length=5000)
    scheduled_for: datetime
    idempotency_key: str = Field(min_length=4, max_length=160)


class PreferenceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    channel: Literal["whatsapp", "sms", "email", "voice", "recording"]
    purpose: Literal["transactional", "promotional", "all"] = "transactional"
    status: Literal["granted", "declined", "withdrawn", "unknown"]
    source: str = Field(default="workspace_panel", max_length=120)
    evidence_ref: str = Field(default="", max_length=180)


def _check_channel_consent(db, wid: UUID, contact_id: UUID | None, channel: str, purpose: str) -> tuple[bool, str]:
    if channel == "internal" or not contact_id:
        return True, "ok"
    row = db.execute(text("""
        SELECT status FROM comm_preferences
        WHERE workspace_id=:w AND contact_id=:c AND channel=:ch AND purpose IN (:p, 'all')
        ORDER BY (purpose=:p) DESC, updated_at DESC LIMIT 1
    """), {"w": wid, "c": contact_id, "ch": channel, "p": purpose}).mappings().first()
    if row and row["status"] in {"declined", "withdrawn"}:
        return False, f"consent_{row['status']}"
    return True, "ok"


# --- Channels ---

@router.get("/channels")
def list_channels(access: Authorized, db: DB):
    access.require("workspace.read")
    rows = db.execute(text("""
        SELECT id, branch_id, channel, provider, display_name, address_ref, connection_status, capabilities, active, updated_at
        FROM comm_channel_accounts WHERE workspace_id=:w ORDER BY channel, display_name
    """), {"w": access.workspace.id}).mappings().all()
    return {"items": [dict(r, id=str(r["id"]), branch_id=str(r["branch_id"]) if r["branch_id"] else None) for r in rows]}


@router.post("/channels", status_code=201)
def create_channel(body: ChannelInput, access: Authorized, db: DB):
    access.require("agents.manage")
    if body.branch_id:
        read_branch(db, access, body.branch_id)
    # Never allow claiming real CONNECTED status without authorised external provider integration
    status = "PROVIDER_BLOCKED" if body.connection_status == "CONNECTED" and body.provider != "mock" else body.connection_status
    cid = uuid4()
    db.execute(text("""
        INSERT INTO comm_channel_accounts(workspace_id, id, branch_id, channel, provider, display_name, address_ref, connection_status, settings)
        VALUES (:w, :i, :b, :ch, :p, :n, :a, :st, CAST(:s AS jsonb))
    """), {"w": access.workspace.id, "i": cid, "b": body.branch_id, "ch": body.channel,
           "p": body.provider, "n": body.display_name, "a": body.address_ref, "st": status, "s": json.dumps(body.settings)})
    audit(db, access, "comm.channel.created", target_id=cid, branch_id=body.branch_id, role=f"{body.channel}:{status}")
    return {"id": str(cid), "channel": body.channel, "connection_status": status}


# --- Conversations & Unified Inbox ---

@router.get("/conversations")
def list_conversations(access: Authorized, db: DB, channel: str = "", status: str = "",
                       ownership: str = "", q: str = "", unread_only: bool = False,
                       starred_only: bool = False, limit: int = Query(50, ge=1, le=200)):
    access.require("workspace.read")
    conds = ["c.workspace_id=:w"]
    params: dict = {"w": access.workspace.id, "lim": limit}
    if channel:
        conds.append("c.channel=:ch")
        params["ch"] = channel
    if status:
        conds.append("c.status=:st")
        params["st"] = status
    if ownership:
        conds.append("c.ownership_state=:ow")
        params["ow"] = ownership
    if unread_only:
        conds.append("c.unread_count > 0")
    if starred_only:
        conds.append("c.starred = true")
    if q.strip():
        conds.append("(c.subject ILIKE :q OR c.last_message_preview ILIKE :q OR ct.name ILIKE :q)")
        params["q"] = f"%{q.strip()[:80]}%"
    rows = db.execute(text(f"""
        SELECT c.id, c.channel, c.contact_id, ct.name AS contact_name, c.subject, c.status,
               c.ownership_state, c.assigned_employee_id, c.assigned_user_id, c.ai_generation,
               c.priority, c.starred, c.unread_count, c.last_message_at, c.last_message_preview, c.labels
        FROM comm_conversations c
        LEFT JOIN crm_contacts ct ON ct.workspace_id=c.workspace_id AND ct.id=c.contact_id
        WHERE {' AND '.join(conds)}
        ORDER BY COALESCE(c.last_message_at, c.created_at) DESC
        LIMIT :lim
    """), params).mappings().all()
    return {"items": [dict(r, id=str(r["id"]), contact_id=str(r["contact_id"]) if r["contact_id"] else None,
                           assigned_employee_id=str(r["assigned_employee_id"]) if r["assigned_employee_id"] else None,
                           assigned_user_id=str(r["assigned_user_id"]) if r["assigned_user_id"] else None) for r in rows]}


@router.post("/conversations", status_code=201)
def create_conversation(body: ConversationInput, access: Authorized, db: DB):
    access.require("crm.write")
    if body.contact_id:
        CRM(db, access).find(Contact, body.contact_id)
    if body.branch_id:
        read_branch(db, access, body.branch_id)
    cid = uuid4()
    db.execute(text("""
        INSERT INTO comm_conversations(
            workspace_id, id, branch_id, channel, contact_id, subject, priority,
            assigned_employee_id, ownership_state
        ) VALUES (:w, :i, :b, :ch, :ct, :sub, :pr, :emp, :ow)
    """), {"w": access.workspace.id, "i": cid, "b": body.branch_id, "ch": body.channel,
           "ct": body.contact_id, "sub": body.subject, "pr": body.priority,
           "emp": body.assigned_employee_id, "ow": body.ownership_state})
    dispatch_business_event(db, access.workspace.id, "conversation.opened", f"conv.opened:{cid}", {
        "conversation_id": str(cid), "channel": body.channel, "contact_id": str(body.contact_id) if body.contact_id else None,
    }, branch_id=body.branch_id, actor_id=access.membership.user_id)
    return {"id": str(cid), "channel": body.channel, "ownership_state": body.ownership_state, "ai_generation": 1}


@router.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: UUID, access: Authorized, db: DB):
    access.require("workspace.read")
    r = db.execute(text("""
        SELECT c.*, ct.name AS contact_name, ct.phone AS contact_phone, ct.email AS contact_email
        FROM comm_conversations c
        LEFT JOIN crm_contacts ct ON ct.workspace_id=c.workspace_id AND ct.id=c.contact_id
        WHERE c.workspace_id=:w AND c.id=:i
    """), {"w": access.workspace.id, "i": conversation_id}).mappings().first()
    if not r:
        raise HTTPException(404, "Conversation not found.")
    return {
        **dict(r), "id": str(r["id"]), "workspace_id": str(r["workspace_id"]),
        "contact_id": str(r["contact_id"]) if r["contact_id"] else None,
        "branch_id": str(r["branch_id"]) if r["branch_id"] else None,
        "assigned_employee_id": str(r["assigned_employee_id"]) if r["assigned_employee_id"] else None,
        "assigned_user_id": str(r["assigned_user_id"]) if r["assigned_user_id"] else None,
    }


@router.patch("/conversations/{conversation_id}/ownership")
def update_ownership(conversation_id: UUID, body: OwnershipInput, access: Authorized, db: DB):
    access.require("crm.write")
    wid = access.workspace.id
    conv = db.execute(text("SELECT * FROM comm_conversations WHERE workspace_id=:w AND id=:i FOR UPDATE"),
                      {"w": wid, "i": conversation_id}).mappings().first()
    if not conv:
        raise HTTPException(404, "Conversation not found.")
    # Increment ai_generation on human takeover to fence any in-flight stale AI replies!
    bump_gen = body.ownership_state in {"HUMAN_REQUESTED", "HUMAN_ASSIGNED", "HUMAN_ACTIVE", "CLOSED", "RESOLVED"}
    new_gen = int(conv["ai_generation"]) + (1 if bump_gen else 0)
    next_status = body.ownership_state.lower() if body.ownership_state in {"RESOLVED", "CLOSED"} else conv["status"]
    db.execute(text("""
        UPDATE comm_conversations
        SET ownership_state=:ow,
            assigned_employee_id=:emp,
            assigned_user_id=:usr,
            escalation_reason=COALESCE(:er, escalation_reason),
            ai_generation=:gen,
            status=:st,
            updated_at=now()
        WHERE workspace_id=:w AND id=:i
    """), {"w": wid, "i": conversation_id, "ow": body.ownership_state, "emp": body.assigned_employee_id,
           "usr": body.assigned_user_id, "er": body.escalation_reason, "gen": new_gen, "st": next_status})
    if body.ownership_state in {"HUMAN_REQUESTED", "HUMAN_ACTIVE"}:
        dispatch_business_event(db, wid, "human_takeover.requested", f"takeover:{conversation_id}:{new_gen}", {
            "conversation_id": str(conversation_id), "contact_id": str(conv["contact_id"]) if conv["contact_id"] else None,
            "reason": body.escalation_reason,
        }, branch_id=conv["branch_id"], actor_id=access.membership.user_id)
    return {"id": str(conversation_id), "ownership_state": body.ownership_state, "ai_generation": new_gen}


@router.get("/conversations/{conversation_id}/messages")
def list_messages(conversation_id: UUID, access: Authorized, db: DB):
    access.require("workspace.read")
    wid = access.workspace.id
    exists = db.scalar(text("SELECT 1 FROM comm_conversations WHERE workspace_id=:w AND id=:i"), {"w": wid, "i": conversation_id})
    if not exists:
        raise HTTPException(404, "Conversation not found.")
    db.execute(text("UPDATE comm_conversations SET unread_count=0 WHERE workspace_id=:w AND id=:i"), {"w": wid, "i": conversation_id})
    rows = db.execute(text("""
        SELECT id, direction, sender_type, channel, subject, body, body_html_sanitized,
               delivery_status, is_simulated, provider_message_id, ai_generation_id, created_at
        FROM comm_messages WHERE workspace_id=:w AND conversation_id=:i ORDER BY created_at ASC
    """), {"w": wid, "i": conversation_id}).mappings().all()
    return {"items": [dict(r, id=str(r["id"])) for r in rows]}


@router.post("/conversations/{conversation_id}/messages", status_code=201)
def send_message(conversation_id: UUID, body: MessageInput, access: Authorized, db: DB):
    access.require("crm.write")
    wid = access.workspace.id
    conv = db.execute(text("SELECT * FROM comm_conversations WHERE workspace_id=:w AND id=:i FOR UPDATE"),
                      {"w": wid, "i": conversation_id}).mappings().first()
    if not conv:
        raise HTTPException(404, "Conversation not found.")
    dup = db.execute(text("SELECT id, delivery_status, is_simulated FROM comm_messages WHERE workspace_id=:w AND idempotency_key=:k"),
                     {"w": wid, "k": body.idempotency_key}).mappings().first()
    if dup:
        return {"duplicate": True, "id": str(dup["id"]), "delivery_status": dup["delivery_status"], "is_simulated": dup["is_simulated"]}

    # Human takeover AI fencing!
    if body.sender_type == "ai" and body.direction == "outbound":
        if conv["ownership_state"] in {"HUMAN_REQUESTED", "HUMAN_ASSIGNED", "HUMAN_ACTIVE", "CLOSED", "RESOLVED"}:
            raise HTTPException(409, f"AI dispatch blocked: conversation ownership is {conv['ownership_state']}.")
        if body.ai_generation_id is not None and body.ai_generation_id != int(conv["ai_generation"]):
            raise HTTPException(409, "Stale AI response fenced by newer conversation generation.")

    # Channel consent check before outbound dispatch
    status = "delivered" if body.direction == "internal" else "queued"
    is_sim = body.direction == "internal"
    prov_msg_id = None
    reason = ""
    if body.direction == "outbound":
        ok, consent_reason = _check_channel_consent(db, wid, conv["contact_id"], conv["channel"], body.category)
        if not ok:
            status = "suppressed"
            reason = f"Blocked by customer preference ({consent_reason})."
        else:
            acc = db.scalar(text("""
                SELECT connection_status FROM comm_channel_accounts
                WHERE workspace_id=:w AND channel=:ch AND active=true LIMIT 1
            """), {"w": wid, "ch": conv["channel"]})
            prov = get_channel_provider(acc)
            res = prov.send(channel=conv["channel"], recipient=str(conv["contact_id"] or "unknown"),
                            subject=body.subject, body=body.body, metadata={"conversation_id": str(conversation_id)})
            status = res.status
            is_sim = res.is_simulated
            prov_msg_id = res.provider_message_id
            reason = res.reason

    mid = uuid4()
    sanitized_html = sanitize_html(body.body_html) if body.body_html else ""
    db.execute(text("""
        INSERT INTO comm_messages(
            workspace_id, id, conversation_id, branch_id, channel, direction, sender_type,
            sender_id, provider_message_id, idempotency_key, subject, body, body_html_sanitized,
            attachments, delivery_status, is_simulated, ai_generation_id
        ) VALUES (
            :w, :i, :cid, :b, :ch, :dir, :st,
            :sid, :pmid, :ik, :sub, :body, :html,
            CAST(:att AS jsonb), :ds, :sim, :gen
        )
    """), {
        "w": wid, "i": mid, "cid": conversation_id, "b": conv["branch_id"], "ch": conv["channel"],
        "dir": body.direction, "st": body.sender_type, "sid": str(access.membership.user_id),
        "pmid": prov_msg_id, "ik": body.idempotency_key, "sub": body.subject,
        "body": body.body, "html": sanitized_html, "att": json.dumps(body.attachments),
        "ds": status, "sim": is_sim, "gen": body.ai_generation_id,
    })
    db.execute(text("""
        UPDATE comm_conversations SET last_message_at=now(), last_message_preview=:p, updated_at=now()
        WHERE workspace_id=:w AND id=:i
    """), {"w": wid, "i": conversation_id, "p": body.body[:220]})
    return {"duplicate": False, "id": str(mid), "delivery_status": status, "is_simulated": is_sim, "reason": reason}


# --- Inbound Simulator & Delivery Callback ---

@router.post("/simulate/inbound", status_code=201)
def simulate_inbound(body: InboundSimInput, access: Authorized, db: DB):
    access.require("crm.write")
    wid = access.workspace.id
    dup = db.scalar(text("""
        SELECT id FROM comm_messages WHERE workspace_id=:w AND channel=:ch AND provider_message_id=:pm
    """), {"w": wid, "ch": body.channel, "pm": body.provider_message_id})
    if dup:
        return {"duplicate": True, "message_id": str(dup)}
    conv = db.execute(text("""
        SELECT id FROM comm_conversations WHERE workspace_id=:w AND channel=:ch AND external_thread_id=:et LIMIT 1
    """), {"w": wid, "ch": body.channel, "et": body.external_thread_id}).mappings().first()
    if conv:
        cid = conv["id"]
    else:
        cid = uuid4()
        db.execute(text("""
            INSERT INTO comm_conversations(workspace_id, id, branch_id, channel, contact_id, external_thread_id, subject, status, ownership_state)
            VALUES (:w, :i, :b, :ch, :ct, :et, :sub, 'open', 'UNASSIGNED')
        """), {"w": wid, "i": cid, "b": body.branch_id, "ch": body.channel, "ct": body.contact_id,
               "et": body.external_thread_id, "sub": body.subject or f"Simulated {body.channel} enquiry"})
    mid = uuid4()
    db.execute(text("""
        INSERT INTO comm_messages(
            workspace_id, id, conversation_id, branch_id, channel, direction, sender_type,
            provider_message_id, idempotency_key, subject, body, delivery_status, is_simulated
        ) VALUES (:w, :i, :cid, :b, :ch, 'inbound', 'customer', :pm, :ik, :sub, :body, 'delivered', true)
    """), {"w": wid, "i": mid, "cid": cid, "b": body.branch_id, "ch": body.channel,
           "pm": body.provider_message_id, "ik": f"in:{body.channel}:{body.provider_message_id}",
           "sub": body.subject, "body": body.body})
    db.execute(text("""
        UPDATE comm_conversations
        SET unread_count=unread_count+1, last_message_at=now(), last_message_preview=:p, updated_at=now()
        WHERE workspace_id=:w AND id=:i
    """), {"w": wid, "i": cid, "p": body.body[:220]})
    dispatch_business_event(db, wid, "message.received", f"msg.in:{mid}", {
        "conversation_id": str(cid), "message_id": str(mid), "channel": body.channel,
        "contact_id": str(body.contact_id) if body.contact_id else None, "body": body.body[:500],
    }, branch_id=body.branch_id, actor_id=access.membership.user_id)
    return {"duplicate": False, "conversation_id": str(cid), "message_id": str(mid), "is_simulated": True}


@router.post("/messages/{message_id}/delivery")
def delivery_callback(message_id: UUID, body: DeliveryCallbackInput, access: Authorized, db: DB):
    access.require("crm.write")
    wid = access.workspace.id
    msg = db.execute(text("SELECT id, conversation_id, channel FROM comm_messages WHERE workspace_id=:w AND id=:i FOR UPDATE"),
                     {"w": wid, "i": message_id}).mappings().first()
    if not msg:
        raise HTTPException(404, "Message not found.")
    inserted = db.execute(text("""
        INSERT INTO comm_delivery_events(workspace_id, id, message_id, event_key, status)
        VALUES (:w, :i, :m, :ek, :st)
        ON CONFLICT (workspace_id, message_id, event_key) DO NOTHING
        RETURNING id
    """), {"w": wid, "i": uuid4(), "m": message_id, "ek": body.event_key, "st": body.status}).scalar_one_or_none()
    if inserted is None:
        return {"duplicate": True}
    db.execute(text("UPDATE comm_messages SET delivery_status=:st WHERE workspace_id=:w AND id=:i"),
               {"w": wid, "i": message_id, "st": body.status})
    if body.opt_out:
        ct_id = db.scalar(text("SELECT contact_id FROM comm_conversations WHERE workspace_id=:w AND id=:c"),
                          {"w": wid, "c": msg["conversation_id"]})
        if ct_id:
            _apply_opt_out(db, wid, ct_id, msg["channel"], body.reason or "Customer opted out via callback")
    return {"duplicate": False, "status": body.status}


# --- Templates ---

@router.get("/templates")
def list_templates(access: Authorized, db: DB, channel: str = ""):
    access.require("workspace.read")
    conds = ["workspace_id=:w", "archived=false"]
    params: dict = {"w": access.workspace.id}
    if channel:
        conds.append("channel=:ch")
        params["ch"] = channel
    rows = db.execute(text(f"""
        SELECT id, name, channel, category, language, subject, body, variables, approval_status, version, updated_at
        FROM comm_templates WHERE {' AND '.join(conds)} ORDER BY name
    """), params).mappings().all()
    return {"items": [dict(r, id=str(r["id"])) for r in rows]}


@router.post("/templates", status_code=201)
def create_template(body: TemplateInput, access: Authorized, db: DB):
    access.require("agents.manage")
    tid = uuid4()
    db.execute(text("""
        INSERT INTO comm_templates(workspace_id, id, name, channel, category, language, subject, body, variables, approval_status)
        VALUES (:w, :i, :n, :ch, :cat, :lang, :sub, :body, CAST(:vars AS jsonb), 'draft')
    """), {"w": access.workspace.id, "i": tid, "n": body.name, "ch": body.channel, "cat": body.category,
           "lang": body.language, "sub": body.subject, "body": body.body, "vars": json.dumps(body.variables)})
    return {"id": str(tid), "name": body.name, "sms_estimate": estimate_sms_segments(body.body) if body.channel == "sms" else None}


@router.post("/templates/{template_id}/render")
def render_tpl(template_id: UUID, body: RenderInput, access: Authorized, db: DB):
    access.require("workspace.read")
    t = db.execute(text("SELECT channel, subject, body FROM comm_templates WHERE workspace_id=:w AND id=:i"),
                   {"w": access.workspace.id, "i": template_id}).mappings().first()
    if not t:
        raise HTTPException(404, "Template not found.")
    rendered, missing = render_template(t["body"], body.context)
    return {
        "rendered_body": rendered,
        "missing_variables": missing,
        "ready_to_send": len(missing) == 0,
        "sms_estimate": estimate_sms_segments(rendered) if t["channel"] == "sms" else None,
    }


# --- Scheduled Messages & Preferences ---

@router.get("/scheduled")
def list_scheduled(access: Authorized, db: DB):
    access.require("workspace.read")
    rows = db.execute(text("""
        SELECT id, conversation_id, contact_id, channel, category, body, scheduled_for, status, reason
        FROM comm_scheduled_messages WHERE workspace_id=:w ORDER BY scheduled_for DESC LIMIT 100
    """), {"w": access.workspace.id}).mappings().all()
    return {"items": [dict(r, id=str(r["id"]), conversation_id=str(r["conversation_id"]),
                           contact_id=str(r["contact_id"]) if r["contact_id"] else None) for r in rows]}


@router.post("/scheduled", status_code=201)
def schedule_message(body: ScheduledMessageInput, access: Authorized, db: DB):
    access.require("crm.write")
    wid = access.workspace.id
    conv = db.execute(text("SELECT channel, contact_id FROM comm_conversations WHERE workspace_id=:w AND id=:i"),
                      {"w": wid, "i": body.conversation_id}).mappings().first()
    if not conv:
        raise HTTPException(404, "Conversation not found.")
    sid = uuid4()
    db.execute(text("""
        INSERT INTO comm_scheduled_messages(workspace_id, id, conversation_id, contact_id, channel, category, body, scheduled_for, status, idempotency_key)
        VALUES (:w, :i, :cid, :ct, :ch, :cat, :body, :sf, 'scheduled', :ik)
    """), {"w": wid, "i": sid, "cid": body.conversation_id, "ct": conv["contact_id"],
           "ch": conv["channel"], "cat": body.category, "body": body.body,
           "sf": body.scheduled_for, "ik": body.idempotency_key})
    return {"id": str(sid), "status": "scheduled"}


@router.post("/scheduled/{scheduled_id}/dispatch")
def dispatch_scheduled(scheduled_id: UUID, access: Authorized, db: DB):
    access.require("crm.write")
    wid = access.workspace.id
    sm = db.execute(text("SELECT * FROM comm_scheduled_messages WHERE workspace_id=:w AND id=:i FOR UPDATE"),
                    {"w": wid, "i": scheduled_id}).mappings().first()
    if not sm or sm["status"] != "scheduled":
        return {"status": sm["status"] if sm else "missing"}
    ok, reason = _check_channel_consent(db, wid, sm["contact_id"], sm["channel"], sm["category"])
    if not ok:
        db.execute(text("UPDATE comm_scheduled_messages SET status='suppressed', reason=:r, updated_at=now() WHERE workspace_id=:w AND id=:i"),
                   {"w": wid, "i": scheduled_id, "r": reason})
        return {"status": "suppressed", "reason": reason}
    acc = db.scalar(text("SELECT connection_status FROM comm_channel_accounts WHERE workspace_id=:w AND channel=:ch AND active=true LIMIT 1"),
                    {"w": wid, "ch": sm["channel"]})
    res = get_channel_provider(acc).send(channel=sm["channel"], recipient=str(sm["contact_id"] or "unknown"),
                                         subject="", body=sm["body"], metadata={"scheduled_id": str(scheduled_id)})
    db.execute(text("UPDATE comm_scheduled_messages SET status=:st, reason=:r, updated_at=now() WHERE workspace_id=:w AND id=:i"),
               {"w": wid, "i": scheduled_id, "st": res.status, "r": res.reason})
    return {"status": res.status, "is_simulated": res.is_simulated, "reason": res.reason}


def _apply_opt_out(db, wid: UUID, contact_id: UUID, channel: str, reason: str) -> None:
    db.execute(text("""
        INSERT INTO comm_preferences(workspace_id, contact_id, channel, purpose, status, source, withdrawn_at, updated_at)
        VALUES (:w, :c, :ch, 'all', 'withdrawn', 'opt_out', now(), now())
        ON CONFLICT (workspace_id, contact_id, channel, purpose) DO UPDATE SET
            status='withdrawn', withdrawn_at=now(), updated_at=now()
    """), {"w": wid, "c": contact_id, "ch": channel})
    db.execute(text("""
        INSERT INTO comm_suppression_records(workspace_id, id, contact_id, channel, reason, source)
        VALUES (:w, :i, :c, :ch, :r, 'opt_out')
    """), {"w": wid, "i": uuid4(), "c": contact_id, "ch": channel, "r": reason[:240]})
    # Suppress queued scheduled messages on this channel!
    db.execute(text("""
        UPDATE comm_scheduled_messages SET status='suppressed', reason='Consent withdrawn', updated_at=now()
        WHERE workspace_id=:w AND contact_id=:c AND channel=:ch AND status='scheduled'
    """), {"w": wid, "c": contact_id, "ch": channel})


@router.get("/preferences/{contact_id}")
def get_preferences(contact_id: UUID, access: Authorized, db: DB):
    access.require("crm.read")
    CRM(db, access).find(Contact, contact_id)
    rows = db.execute(text("""
        SELECT channel, purpose, status, source, evidence_ref, consented_at, withdrawn_at, updated_at
        FROM comm_preferences WHERE workspace_id=:w AND contact_id=:c ORDER BY channel, purpose
    """), {"w": access.workspace.id, "c": contact_id}).mappings().all()
    sup = db.execute(text("""
        SELECT channel, reason, source, occurred_at FROM comm_suppression_records
        WHERE workspace_id=:w AND contact_id=:c ORDER BY occurred_at DESC LIMIT 20
    """), {"w": access.workspace.id, "c": contact_id}).mappings().all()
    return {"preferences": [dict(r) for r in rows], "suppressions": [dict(r) for r in sup]}


@router.put("/preferences/{contact_id}")
def set_preference(contact_id: UUID, body: PreferenceInput, access: Authorized, db: DB):
    access.require("crm.write")
    wid = access.workspace.id
    CRM(db, access).find(Contact, contact_id)
    now = datetime.now(timezone.utc)
    db.execute(text("""
        INSERT INTO comm_preferences(workspace_id, contact_id, channel, purpose, status, source, evidence_ref, consented_at, withdrawn_at, updated_at)
        VALUES (:w, :c, :ch, :p, :st, :src, :ev, :ca, :wa, now())
        ON CONFLICT (workspace_id, contact_id, channel, purpose) DO UPDATE SET
            status=EXCLUDED.status, source=EXCLUDED.source, evidence_ref=EXCLUDED.evidence_ref,
            consented_at=COALESCE(EXCLUDED.consented_at, comm_preferences.consented_at),
            withdrawn_at=EXCLUDED.withdrawn_at, updated_at=now()
    """), {
        "w": wid, "c": contact_id, "ch": body.channel, "p": body.purpose, "st": body.status,
        "src": body.source, "ev": body.evidence_ref,
        "ca": now if body.status == "granted" else None,
        "wa": now if body.status in {"withdrawn", "declined"} else None,
    })
    if body.status in {"withdrawn", "declined"}:
        db.execute(text("""
            INSERT INTO comm_suppression_records(workspace_id, id, contact_id, channel, reason, source)
            VALUES (:w, :i, :c, :ch, :r, :src)
        """), {"w": wid, "i": uuid4(), "c": contact_id, "ch": body.channel,
               "r": f"Preference set to {body.status} ({body.purpose})", "src": body.source})
        db.execute(text("""
            UPDATE comm_scheduled_messages SET status='suppressed', reason='Consent withdrawn', updated_at=now()
            WHERE workspace_id=:w AND contact_id=:c AND channel=:ch AND status='scheduled'
              AND (:p='all' OR category=:p)
        """), {"w": wid, "c": contact_id, "ch": body.channel, "p": body.purpose})
        dispatch_business_event(db, wid, "customer.opted_out", f"optout:{contact_id}:{body.channel}:{now.isoformat()}", {
            "contact_id": str(contact_id), "channel": body.channel, "purpose": body.purpose,
        }, actor_id=access.membership.user_id)
    return {"contact_id": str(contact_id), "channel": body.channel, "purpose": body.purpose, "status": body.status}
