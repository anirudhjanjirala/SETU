"""Phase 16 — Universal Products/Services, Resources, Inventory, Availability & Concurrent-Safe Bookings."""

from __future__ import annotations

import hashlib
import json
import secrets
from datetime import date, datetime, time as dt_time, timedelta, timezone
from typing import Literal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import text
from sqlalchemy.orm import Session

from server.identity import DB, protect_write
from server.workspaces import Authorized, audit, read_branch

router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}/ops", dependencies=[Depends(protect_write)])
DAY_KEYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
ACTIVE_BOOKING_STATUSES = ("HOLD", "AWAITING_CONFIRMATION", "CONFIRMED", "RESCHEDULED")


def _tz(name: str):
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return timezone(timedelta(hours=5, minutes=30)) if name == "Asia/Kolkata" else timezone.utc


def _confirmation_digest(wid: UUID, contact_id: UUID | None, service_id: UUID | None,
                         resource_id: UUID | None, start_at: datetime, end_at: datetime) -> str:
    payload = json.dumps({
        "w": str(wid), "c": str(contact_id or ""), "s": str(service_id or ""),
        "r": str(resource_id or ""), "st": start_at.astimezone(timezone.utc).isoformat(),
        "et": end_at.astimezone(timezone.utc).isoformat(),
    }, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _record_history(db: Session, wid: UUID, appt_id: UUID, from_status: str | None,
                    to_status: str, actor_id: UUID | None, reason: str = ""):
    db.execute(text("""
        INSERT INTO ops_appointment_history(workspace_id, id, appointment_id, from_status, to_status, actor_id, reason)
        VALUES (:w, :i, :a, :f, :t, :act, :r)
    """), {"w": wid, "i": uuid4(), "a": appt_id, "f": from_status, "t": to_status, "act": actor_id, "r": reason[:500]})


def _record_crm_activity(db: Session, wid: UUID, branch_id: UUID | None, contact_id: UUID | None,
                         kind: str, actor_id: UUID | None):
    if not contact_id:
        return
    db.execute(text("""
        INSERT INTO crm_activities(workspace_id, id, branch_id, contact_id, kind, actor_id, created_at, updated_at, archived)
        VALUES (:w, :i, :b, :c, :k, :a, now(), now(), false)
    """), {"w": wid, "i": uuid4(), "b": branch_id, "c": contact_id, "k": kind, "a": actor_id})


# --- Schemas ---

class CategoryInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=120)
    kind: Literal["product", "service", "package", "general"] = "general"
    description: str = Field(default="", max_length=1000)


class CatalogItemInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    kind: Literal["product", "service", "package"]
    name: str = Field(min_length=1, max_length=180)
    sku: str | None = Field(default=None, max_length=80)
    category_id: UUID | None = None
    branch_id: UUID | None = None
    description: str = Field(default="", max_length=2000)
    pricing_mode: Literal["fixed", "starting", "variable", "quotation_required", "unavailable"] = "fixed"
    price_minor: int | None = Field(default=None, ge=0)
    currency: str = Field(default="INR", pattern=r"^[A-Z]{3}$")
    duration_minutes: int | None = Field(default=None, ge=1, le=1440)
    buffer_minutes: int = Field(default=0, ge=0, le=240)
    stock_managed: StrictBool = False
    low_stock_threshold: int = Field(default=0, ge=0)
    available: StrictBool = True
    variants: list = Field(default_factory=list)
    custom: dict = Field(default_factory=dict)


class ResourceInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    resource_type: str = Field(min_length=1, max_length=60)
    name: str = Field(min_length=1, max_length=180)
    branch_id: UUID | None = None
    supported_service_ids: list[str] = Field(default_factory=list)
    working_hours: dict = Field(default_factory=dict)
    capacity: int = Field(default=1, ge=1, le=500)
    timezone: str = Field(default="Asia/Kolkata", max_length=80)
    holidays: list[str] = Field(default_factory=list)
    leave_periods: list[dict] = Field(default_factory=list)
    booking_rules: dict = Field(default_factory=dict)
    attributes: dict = Field(default_factory=dict)


class InventoryAdjustInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    item_id: UUID
    branch_id: UUID | None = None
    delta: int
    movement_type: Literal["restock", "adjustment", "confirmed_deduction", "return", "damaged"] = "adjustment"
    idempotency_key: str = Field(min_length=4, max_length=160)
    reason: str = Field(default="", max_length=500)
    reference: str = Field(default="", max_length=160)


class BookingSettingsInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    authority_mode: Literal["INTERNAL", "EXTERNAL", "REQUEST_ONLY", "DISABLED"]
    default_timezone: str = Field(default="Asia/Kolkata", max_length=80)
    min_notice_minutes: int = Field(default=30, ge=0, le=10080)
    max_advance_days: int = Field(default=90, ge=1, le=730)
    hold_ttl_seconds: int = Field(default=300, ge=30, le=3600)
    working_hours: dict = Field(default_factory=dict)
    holidays: list[str] = Field(default_factory=list)


class PrepareBookingInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    contact_id: UUID | None = None
    service_id: UUID | None = None
    resource_id: UUID
    branch_id: UUID | None = None
    start_at: datetime
    duration_minutes: int | None = Field(default=None, ge=1, le=1440)
    timezone: str = Field(default="Asia/Kolkata", max_length=80)
    notes: str = Field(default="", max_length=2000)
    idempotency_key: str = Field(min_length=4, max_length=160)


class ConfirmBookingInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    customer_confirmed: StrictBool
    confirmation_digest: str = Field(min_length=16, max_length=64)


class RescheduleInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    new_start_at: datetime
    customer_confirmed: StrictBool
    reason: str = Field(default="", max_length=500)


class CancelInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(default="Cancelled by customer", max_length=500)


# --- Categories & Catalog ---

@router.get("/categories")
def list_categories(access: Authorized, db: DB):
    rows = db.execute(text("SELECT id, name, kind, description FROM ops_categories WHERE workspace_id=:w AND archived=false ORDER BY name"),
                      {"w": access.workspace.id}).mappings().all()
    return {"items": [dict(r, id=str(r["id"])) for r in rows]}


@router.post("/categories", status_code=201)
def create_category(body: CategoryInput, access: Authorized, db: DB):
    access.require("crm.write")
    cid = uuid4()
    db.execute(text("INSERT INTO ops_categories(workspace_id, id, name, kind, description) VALUES (:w, :i, :n, :k, :d)"),
               {"w": access.workspace.id, "i": cid, "n": body.name, "k": body.kind, "d": body.description})
    return {"id": str(cid), "name": body.name, "kind": body.kind}


@router.get("/catalog")
def list_catalog(access: Authorized, db: DB, kind: str = "", q: str = "", archived: bool = False):
    conds = ["workspace_id=:w", "archived=:a"]
    params: dict = {"w": access.workspace.id, "a": archived}
    if kind:
        conds.append("kind=:k")
        params["k"] = kind
    if q.strip():
        conds.append("name ILIKE :q")
        params["q"] = f"%{q.strip()[:100]}%"
    rows = db.execute(text(f"""
        SELECT id, branch_id, category_id, kind, sku, name, description, pricing_mode,
               price_minor, currency, duration_minutes, buffer_minutes, stock_managed,
               low_stock_threshold, available, variants, price_history, archived, updated_at
        FROM ops_catalog_items WHERE {' AND '.join(conds)} ORDER BY name LIMIT 200
    """), params).mappings().all()
    return {"items": [
        {**dict(r), "id": str(r["id"]),
         "branch_id": str(r["branch_id"]) if r["branch_id"] else None,
         "category_id": str(r["category_id"]) if r["category_id"] else None}
        for r in rows
    ]}


@router.post("/catalog", status_code=201)
def create_catalog_item(body: CatalogItemInput, access: Authorized, db: DB):
    access.require("crm.write")
    if body.branch_id:
        read_branch(db, access, body.branch_id)
    # Never silently treat unavailable/quotation_required price as zero
    price = None if body.pricing_mode in {"quotation_required", "unavailable"} else body.price_minor
    iid = uuid4()
    hist = [{"price_minor": price, "currency": body.currency, "at": datetime.now(timezone.utc).isoformat()}] if price is not None else []
    db.execute(text("""
        INSERT INTO ops_catalog_items(
            workspace_id, id, branch_id, category_id, kind, sku, name, description,
            pricing_mode, price_minor, currency, duration_minutes, buffer_minutes,
            stock_managed, low_stock_threshold, available, variants, price_history, custom
        ) VALUES (
            :w, :i, :b, :cat, :k, :sku, :n, :d,
            :pm, :pr, :cur, :dur, :buf,
            :sm, :lst, :av, CAST(:var AS jsonb), CAST(:ph AS jsonb), CAST(:cust AS jsonb)
        )
    """), {
        "w": access.workspace.id, "i": iid, "b": body.branch_id, "cat": body.category_id,
        "k": body.kind, "sku": body.sku, "n": body.name, "d": body.description,
        "pm": body.pricing_mode, "pr": price, "cur": body.currency,
        "dur": body.duration_minutes, "buf": body.buffer_minutes,
        "sm": body.stock_managed, "lst": body.low_stock_threshold, "av": body.available,
        "var": json.dumps(body.variants), "ph": json.dumps(hist), "cust": json.dumps(body.custom),
    })
    return {"id": str(iid), "name": body.name, "kind": body.kind, "pricing_mode": body.pricing_mode, "price_minor": price}


# --- Universal Resources ---

@router.get("/resources")
def list_resources(access: Authorized, db: DB, resource_type: str = "", q: str = ""):
    conds = ["workspace_id=:w", "archived=false"]
    params: dict = {"w": access.workspace.id}
    if resource_type:
        conds.append("resource_type=:rt")
        params["rt"] = resource_type
    if q.strip():
        conds.append("name ILIKE :q")
        params["q"] = f"%{q.strip()[:100]}%"
    rows = db.execute(text(f"""
        SELECT id, branch_id, resource_type, name, supported_service_ids, working_hours,
               capacity, timezone, holidays, leave_periods, booking_rules, attributes, active
        FROM ops_resources WHERE {' AND '.join(conds)} ORDER BY name LIMIT 200
    """), params).mappings().all()
    return {"items": [dict(r, id=str(r["id"]), branch_id=str(r["branch_id"]) if r["branch_id"] else None) for r in rows]}


@router.post("/resources", status_code=201)
def create_resource(body: ResourceInput, access: Authorized, db: DB):
    access.require("crm.write")
    if body.branch_id:
        read_branch(db, access, body.branch_id)
    rid = uuid4()
    db.execute(text("""
        INSERT INTO ops_resources(
            workspace_id, id, branch_id, resource_type, name, supported_service_ids,
            working_hours, capacity, timezone, holidays, leave_periods, booking_rules, attributes
        ) VALUES (
            :w, :i, :b, :rt, :n, CAST(:ss AS jsonb),
            CAST(:wh AS jsonb), :cap, :tz, CAST(:hol AS jsonb), CAST(:lv AS jsonb),
            CAST(:br AS jsonb), CAST(:at AS jsonb)
        )
    """), {
        "w": access.workspace.id, "i": rid, "b": body.branch_id, "rt": body.resource_type,
        "n": body.name, "ss": json.dumps(body.supported_service_ids),
        "wh": json.dumps(body.working_hours), "cap": body.capacity, "tz": body.timezone,
        "hol": json.dumps(body.holidays), "lv": json.dumps(body.leave_periods),
        "br": json.dumps(body.booking_rules), "at": json.dumps(body.attributes),
    })
    return {"id": str(rid), "name": body.name, "resource_type": body.resource_type, "capacity": body.capacity}


# --- Inventory (transaction-safe, idempotent) ---

@router.get("/inventory")
def list_inventory(access: Authorized, db: DB):
    rows = db.execute(text("""
        SELECT inv.id, inv.item_id, it.name AS item_name, it.sku, inv.branch_id,
               inv.quantity_on_hand, inv.reserved_quantity,
               (inv.quantity_on_hand - inv.reserved_quantity) AS available_quantity,
               it.low_stock_threshold
        FROM ops_inventory inv
        JOIN ops_catalog_items it ON it.workspace_id=inv.workspace_id AND it.id=inv.item_id
        WHERE inv.workspace_id=:w ORDER BY it.name
    """), {"w": access.workspace.id}).mappings().all()
    return {"items": [
        {**dict(r), "id": str(r["id"]), "item_id": str(r["item_id"]),
         "branch_id": str(r["branch_id"]) if r["branch_id"] else None,
         "low_stock_alert": r["available_quantity"] <= r["low_stock_threshold"] and r["low_stock_threshold"] > 0}
        for r in rows
    ]}


@router.post("/inventory/adjust")
def adjust_inventory(body: InventoryAdjustInput, access: Authorized, db: DB):
    access.require("crm.write")
    wid = access.workspace.id
    dup = db.execute(text("""
        SELECT id, delta FROM ops_inventory_movements WHERE workspace_id=:w AND idempotency_key=:k
    """), {"w": wid, "k": body.idempotency_key}).mappings().first()
    if dup:
        return {"duplicate": True, "movement_id": str(dup["id"]), "delta": dup["delta"]}
    item = db.execute(text("SELECT id, stock_managed FROM ops_catalog_items WHERE workspace_id=:w AND id=:i"),
                      {"w": wid, "i": body.item_id}).mappings().first()
    if not item:
        raise HTTPException(404, "Catalog item not found.")
    inv = db.execute(text("""
        SELECT id, quantity_on_hand, reserved_quantity FROM ops_inventory
        WHERE workspace_id=:w AND item_id=:i AND (branch_id IS NOT DISTINCT FROM :b) FOR UPDATE
    """), {"w": wid, "i": body.item_id, "b": body.branch_id}).mappings().first()
    if not inv:
        inv_id = uuid4()
        if body.delta < 0:
            raise HTTPException(409, "Insufficient inventory.")
        db.execute(text("""
            INSERT INTO ops_inventory(workspace_id, id, branch_id, item_id, quantity_on_hand, reserved_quantity)
            VALUES (:w, :id, :b, :item, :q, 0)
        """), {"w": wid, "id": inv_id, "b": body.branch_id, "item": body.item_id, "q": body.delta})
        new_qty = body.delta
    else:
        inv_id = inv["id"]
        new_qty = int(inv["quantity_on_hand"]) + body.delta
        if new_qty < int(inv["reserved_quantity"]):
            raise HTTPException(409, "Adjustment would reduce quantity below reserved stock.")
        db.execute(text("UPDATE ops_inventory SET quantity_on_hand=:q, updated_at=now() WHERE workspace_id=:w AND id=:id"),
                   {"w": wid, "id": inv_id, "q": new_qty})
    mid = uuid4()
    db.execute(text("""
        INSERT INTO ops_inventory_movements(workspace_id, id, inventory_id, delta, movement_type, reference, idempotency_key, actor_id, reason)
        VALUES (:w, :m, :inv, :d, :mt, :ref, :k, :a, :r)
    """), {"w": wid, "m": mid, "inv": inv_id, "d": body.delta, "mt": body.movement_type,
           "ref": body.reference, "k": body.idempotency_key, "a": access.membership.user_id, "r": body.reason})
    inv_state = db.execute(text("""
        SELECT inv.quantity_on_hand, inv.reserved_quantity, it.low_stock_threshold
        FROM ops_inventory inv
        JOIN ops_catalog_items it ON it.workspace_id=inv.workspace_id AND it.id=inv.item_id
        WHERE inv.workspace_id=:w AND inv.id=:id
    """), {"w": wid, "id": inv_id}).mappings().first()
    if inv_state and int(inv_state["low_stock_threshold"] or 0) > 0:
        avail = int(inv_state["quantity_on_hand"]) - int(inv_state["reserved_quantity"])
        if avail <= int(inv_state["low_stock_threshold"]):
            from server.workflow_engine import dispatch_business_event
            dispatch_business_event(db, wid, "inventory.low", f"inventory.low:{inv_id}:{mid}", {
                "inventory_id": str(inv_id), "item_id": str(body.item_id),
                "available_quantity": avail, "threshold": int(inv_state["low_stock_threshold"]),
            }, branch_id=body.branch_id, actor_id=access.membership.user_id)
    return {"duplicate": False, "movement_id": str(mid), "inventory_id": str(inv_id), "quantity_on_hand": new_qty}


# --- Booking Settings & Authority Modes ---

def _get_settings(db: Session, wid: UUID) -> dict:
    row = db.execute(text("SELECT * FROM ops_booking_settings WHERE workspace_id=:w"), {"w": wid}).mappings().first()
    if row:
        return dict(row)
    return {
        "workspace_id": wid, "authority_mode": "REQUEST_ONLY",
        "default_timezone": "Asia/Kolkata", "min_notice_minutes": 30,
        "max_advance_days": 90, "hold_ttl_seconds": 300,
        "working_hours": {"mon": ["09:00", "18:00"], "tue": ["09:00", "18:00"],
                          "wed": ["09:00", "18:00"], "thu": ["09:00", "18:00"],
                          "fri": ["09:00", "18:00"], "sat": ["09:00", "14:00"]},
        "holidays": [],
    }


@router.get("/booking-settings")
def get_booking_settings(access: Authorized, db: DB):
    s = _get_settings(db, access.workspace.id)
    return {**s, "workspace_id": str(s["workspace_id"])}


@router.put("/booking-settings")
def update_booking_settings(body: BookingSettingsInput, access: Authorized, db: DB):
    access.require("workspace.update")
    wid = access.workspace.id
    db.execute(text("""
        INSERT INTO ops_booking_settings(workspace_id, authority_mode, default_timezone, min_notice_minutes,
            max_advance_days, hold_ttl_seconds, working_hours, holidays, updated_at)
        VALUES (:w, :am, :tz, :mn, :ma, :ht, CAST(:wh AS jsonb), CAST(:hol AS jsonb), now())
        ON CONFLICT (workspace_id) DO UPDATE SET
            authority_mode=EXCLUDED.authority_mode, default_timezone=EXCLUDED.default_timezone,
            min_notice_minutes=EXCLUDED.min_notice_minutes, max_advance_days=EXCLUDED.max_advance_days,
            hold_ttl_seconds=EXCLUDED.hold_ttl_seconds, working_hours=EXCLUDED.working_hours,
            holidays=EXCLUDED.holidays, updated_at=now()
    """), {
        "w": wid, "am": body.authority_mode, "tz": body.default_timezone,
        "mn": body.min_notice_minutes, "ma": body.max_advance_days, "ht": body.hold_ttl_seconds,
        "wh": json.dumps(body.working_hours), "hol": json.dumps(body.holidays),
    })
    audit(db, access, "ops.booking_settings.updated", role=body.authority_mode)
    return get_booking_settings(access, db)


# --- Availability Engine ---

def _compute_slots(db: Session, wid: UUID, resource: dict, target_date: date,
                   duration_minutes: int, settings: dict) -> list[dict]:
    if target_date.isoformat() in (settings.get("holidays") or []) or target_date.isoformat() in (resource.get("holidays") or []):
        return []
    tz = _tz(resource.get("timezone") or settings.get("default_timezone") or "Asia/Kolkata")
    hours = resource.get("working_hours") or settings.get("working_hours") or {}
    window = hours.get(DAY_KEYS[target_date.weekday()])
    if not isinstance(window, list) or len(window) != 2:
        return []
    opening = dt_time.fromisoformat(str(window[0]))
    closing = dt_time.fromisoformat(str(window[1]))
    day_start = datetime.combine(target_date, opening, tzinfo=tz)
    day_end = datetime.combine(target_date, closing, tzinfo=tz)
    now = datetime.now(timezone.utc)
    min_start = now + timedelta(minutes=int(settings.get("min_notice_minutes", 0)))
    capacity = int(resource.get("capacity", 1))

    existing = db.execute(text("""
        SELECT start_at, end_at FROM ops_appointments
        WHERE workspace_id=:w AND resource_id=:r
          AND status = ANY(:st)
          AND (status <> 'HOLD' OR hold_expires_at > now())
          AND start_at < :de AND end_at > :ds
    """), {"w": wid, "r": resource["id"], "st": list(ACTIVE_BOOKING_STATUSES),
           "ds": day_start, "de": day_end}).all()

    slots = []
    cursor = day_start
    step = timedelta(minutes=duration_minutes)
    while cursor + step <= day_end:
        slot_end = cursor + step
        if cursor >= min_start:
            overlap = sum(1 for s, e in existing if s < slot_end and e > cursor)
            if overlap < capacity:
                slots.append({
                    "start_at": cursor.isoformat(),
                    "end_at": slot_end.isoformat(),
                    "available_capacity": capacity - overlap,
                })
        cursor += step
    return slots


@router.get("/availability")
def get_availability(access: Authorized, db: DB, resource_id: UUID, target_date: date,
                     duration_minutes: int = Query(30, ge=5, le=480)):
    wid = access.workspace.id
    res = db.execute(text("SELECT * FROM ops_resources WHERE workspace_id=:w AND id=:r AND active=true AND archived=false"),
                     {"w": wid, "r": resource_id}).mappings().first()
    if not res:
        raise HTTPException(404, "Resource not found.")
    settings = _get_settings(db, wid)
    today_local = datetime.now(_tz(res["timezone"] or settings["default_timezone"])).date()
    if target_date < today_local:
        raise HTTPException(422, "Cannot query availability for a past date.")
    slots = _compute_slots(db, wid, dict(res), target_date, duration_minutes, settings)
    return {
        "resource_id": str(resource_id), "date": target_date.isoformat(),
        "authority_mode": settings["authority_mode"], "slots": slots,
    }


# --- Appointments (Hold -> Confirm -> Reschedule -> Cancel) ---

@router.get("/appointments")
def list_appointments(access: Authorized, db: DB, status: str = "", contact_id: UUID | None = None):
    conds = ["a.workspace_id=:w"]
    params: dict = {"w": access.workspace.id}
    if status:
        conds.append("a.status=:st")
        params["st"] = status
    if contact_id:
        conds.append("a.contact_id=:c")
        params["c"] = contact_id
    rows = db.execute(text(f"""
        SELECT a.id, a.booking_ref, a.contact_id, a.service_id, a.resource_id, a.branch_id,
               a.start_at, a.end_at, a.duration_minutes, a.status, a.authority_mode,
               a.hold_expires_at, a.notes, a.cancel_reason, a.created_at,
               r.name AS resource_name, it.name AS service_name
        FROM ops_appointments a
        LEFT JOIN ops_resources r ON r.workspace_id=a.workspace_id AND r.id=a.resource_id
        LEFT JOIN ops_catalog_items it ON it.workspace_id=a.workspace_id AND it.id=a.service_id
        WHERE {' AND '.join(conds)} ORDER BY a.start_at DESC LIMIT 200
    """), params).mappings().all()
    return {"items": [
        {**dict(x), "id": str(x["id"]),
         "contact_id": str(x["contact_id"]) if x["contact_id"] else None,
         "service_id": str(x["service_id"]) if x["service_id"] else None,
         "resource_id": str(x["resource_id"]) if x["resource_id"] else None,
         "branch_id": str(x["branch_id"]) if x["branch_id"] else None}
        for x in rows
    ]}


@router.post("/appointments/prepare", status_code=201)
def prepare_booking(body: PrepareBookingInput, access: Authorized, db: DB):
    wid = access.workspace.id
    dup = db.execute(text("""
        SELECT id, booking_ref, status, confirmation_digest, start_at, end_at
        FROM ops_appointments WHERE workspace_id=:w AND idempotency_key=:k
    """), {"w": wid, "k": body.idempotency_key}).mappings().first()
    if dup:
        return {"duplicate": True, "id": str(dup["id"]), "booking_ref": dup["booking_ref"],
                "status": dup["status"], "confirmation_digest": dup["confirmation_digest"]}

    settings = _get_settings(db, wid)
    mode = settings["authority_mode"]
    if mode == "DISABLED":
        raise HTTPException(409, "Bookings are currently disabled for this workspace.")
    if mode == "EXTERNAL":
        raise HTTPException(503, "External booking authority is not connected yet.")
    if body.start_at.tzinfo is None:
        raise HTTPException(422, "Appointment start_at must include a timezone.")
    now = datetime.now(timezone.utc)
    if body.start_at <= now:
        raise HTTPException(422, "Appointment cannot be booked in the past.")

    # Row-level lock on the resource prevents concurrent over-booking beyond capacity
    res = db.execute(text("SELECT * FROM ops_resources WHERE workspace_id=:w AND id=:r AND active=true AND archived=false FOR UPDATE"),
                     {"w": wid, "r": body.resource_id}).mappings().first()
    if not res:
        raise HTTPException(404, "Resource unavailable.")
    if body.branch_id:
        read_branch(db, access, body.branch_id)
        if res["branch_id"] and res["branch_id"] != body.branch_id:
            raise HTTPException(403, "Resource does not belong to the requested branch.")

    duration = body.duration_minutes or 30
    if body.service_id:
        svc = db.execute(text("SELECT duration_minutes FROM ops_catalog_items WHERE workspace_id=:w AND id=:s AND archived=false"),
                         {"w": wid, "s": body.service_id}).mappings().first()
        if not svc:
            raise HTTPException(404, "Service unavailable.")
        if not body.duration_minutes and svc["duration_minutes"]:
            duration = int(svc["duration_minutes"])
    end_at = body.start_at + timedelta(minutes=duration)

    if mode == "INTERNAL":
        overlap = db.scalar(text("""
            SELECT count(*) FROM ops_appointments
            WHERE workspace_id=:w AND resource_id=:r
              AND status = ANY(:st)
              AND (status <> 'HOLD' OR hold_expires_at > now())
              AND start_at < :et AND end_at > :sa
        """), {"w": wid, "r": body.resource_id, "st": list(ACTIVE_BOOKING_STATUSES),
               "sa": body.start_at, "et": end_at}) or 0
        if overlap >= int(res["capacity"]):
            raise HTTPException(409, "Requested slot is no longer available (capacity reached).")

    aid = uuid4()
    ref = "BK-" + secrets.token_hex(4).upper()
    digest = _confirmation_digest(wid, body.contact_id, body.service_id, body.resource_id, body.start_at, end_at)
    hold_expires = now + timedelta(seconds=int(settings.get("hold_ttl_seconds", 300)))
    init_status = "HOLD" if mode == "INTERNAL" else "REQUESTED"
    db.execute(text("""
        INSERT INTO ops_appointments(
            workspace_id, id, branch_id, contact_id, service_id, resource_id,
            booking_ref, start_at, end_at, duration_minutes, timezone, status,
            authority_mode, source, confirmation_digest, hold_expires_at,
            idempotency_key, notes, created_by
        ) VALUES (
            :w, :i, :b, :c, :s, :r,
            :ref, :sa, :et, :dur, :tz, :st,
            :am, 'panel', :dig, :he,
            :ik, :notes, :u
        )
    """), {
        "w": wid, "i": aid, "b": body.branch_id or res["branch_id"], "c": body.contact_id,
        "s": body.service_id, "r": body.resource_id, "ref": ref, "sa": body.start_at,
        "et": end_at, "dur": duration, "tz": body.timezone, "st": init_status,
        "am": mode, "dig": digest, "he": hold_expires, "ik": body.idempotency_key,
        "notes": body.notes, "u": access.membership.user_id,
    })
    _record_history(db, wid, aid, None, init_status, access.membership.user_id, "Slot prepared")
    from server.workflow_engine import dispatch_business_event
    dispatch_business_event(db, wid, "appointment.requested", f"appointment.requested:{aid}", {
        "appointment_id": str(aid), "contact_id": str(body.contact_id) if body.contact_id else None,
        "resource_id": str(body.resource_id), "booking_ref": ref, "status": init_status,
    }, branch_id=body.branch_id or res["branch_id"], actor_id=access.membership.user_id)
    return {
        "duplicate": False, "id": str(aid), "booking_ref": ref, "status": init_status,
        "authority_mode": mode, "start_at": body.start_at.isoformat(), "end_at": end_at.isoformat(),
        "confirmation_digest": digest, "hold_expires_at": hold_expires.isoformat(),
    }


@router.post("/appointments/{appointment_id}/confirm")
def confirm_booking(appointment_id: UUID, body: ConfirmBookingInput, access: Authorized, db: DB):
    if not body.customer_confirmed:
        raise HTTPException(409, "Explicit customer confirmation is required.")
    wid = access.workspace.id
    appt = db.execute(text("SELECT * FROM ops_appointments WHERE workspace_id=:w AND id=:i FOR UPDATE"),
                      {"w": wid, "i": appointment_id}).mappings().first()
    if not appt:
        raise HTTPException(404, "Appointment not found.")
    if appt["status"] == "CONFIRMED":
        return {"duplicate": True, "booking_ref": appt["booking_ref"], "status": "CONFIRMED"}
    if appt["authority_mode"] == "REQUEST_ONLY":
        raise HTTPException(409, "Workspace is in REQUEST_ONLY mode; appointment cannot be marked CONFIRMED.")
    if appt["status"] != "HOLD":
        raise HTTPException(409, f"Cannot confirm appointment in status {appt['status']}.")
    if appt["hold_expires_at"] and appt["hold_expires_at"] <= datetime.now(timezone.utc):
        db.execute(text("UPDATE ops_appointments SET status='EXPIRED', updated_at=now() WHERE workspace_id=:w AND id=:i"),
                   {"w": wid, "i": appointment_id})
        _record_history(db, wid, appointment_id, "HOLD", "EXPIRED", access.membership.user_id, "Hold expired")
        raise HTTPException(409, "Slot hold expired. Please prepare a new booking.")
    if appt["confirmation_digest"] != body.confirmation_digest:
        raise HTTPException(409, "Confirmation digest mismatch. Re-confirm exact booking details.")

    db.execute(text("UPDATE ops_appointments SET status='CONFIRMED', hold_expires_at=NULL, updated_at=now() WHERE workspace_id=:w AND id=:i"),
               {"w": wid, "i": appointment_id})
    _record_history(db, wid, appointment_id, "HOLD", "CONFIRMED", access.membership.user_id, "Customer confirmed")
    _record_crm_activity(db, wid, appt["branch_id"], appt["contact_id"], "appointment_confirmed", access.membership.user_id)
    from server.workflow_engine import dispatch_business_event
    dispatch_business_event(db, wid, "appointment.confirmed", f"appointment.confirmed:{appointment_id}", {
        "appointment_id": str(appointment_id), "contact_id": str(appt["contact_id"]) if appt["contact_id"] else None,
        "booking_ref": appt["booking_ref"], "status": "CONFIRMED",
    }, branch_id=appt["branch_id"], actor_id=access.membership.user_id)
    return {"duplicate": False, "id": str(appointment_id), "booking_ref": appt["booking_ref"], "status": "CONFIRMED"}


@router.post("/appointments/{appointment_id}/reschedule")
def reschedule_booking(appointment_id: UUID, body: RescheduleInput, access: Authorized, db: DB):
    if not body.customer_confirmed:
        raise HTTPException(409, "Explicit customer confirmation is required before rescheduling.")
    if body.new_start_at.tzinfo is None or body.new_start_at <= datetime.now(timezone.utc):
        raise HTTPException(422, "New start time must be timezone-aware and in the future.")
    wid = access.workspace.id
    appt = db.execute(text("SELECT * FROM ops_appointments WHERE workspace_id=:w AND id=:i FOR UPDATE"),
                      {"w": wid, "i": appointment_id}).mappings().first()
    if not appt or appt["status"] not in {"HOLD", "CONFIRMED", "RESCHEDULED"}:
        raise HTTPException(409, "Appointment cannot be rescheduled in its current state.")
    res = db.execute(text("SELECT capacity FROM ops_resources WHERE workspace_id=:w AND id=:r FOR UPDATE"),
                     {"w": wid, "r": appt["resource_id"]}).mappings().first()
    new_end = body.new_start_at + timedelta(minutes=int(appt["duration_minutes"]))
    overlap = db.scalar(text("""
        SELECT count(*) FROM ops_appointments
        WHERE workspace_id=:w AND resource_id=:r AND id<>:i
          AND status = ANY(:st)
          AND (status <> 'HOLD' OR hold_expires_at > now())
          AND start_at < :et AND end_at > :sa
    """), {"w": wid, "r": appt["resource_id"], "i": appointment_id,
           "st": list(ACTIVE_BOOKING_STATUSES), "sa": body.new_start_at, "et": new_end}) or 0
    if overlap >= int(res["capacity"]):
        raise HTTPException(409, "New slot is unavailable (capacity reached).")
    new_dig = _confirmation_digest(wid, appt["contact_id"], appt["service_id"], appt["resource_id"], body.new_start_at, new_end)
    db.execute(text("""
        UPDATE ops_appointments
        SET start_at=:sa, end_at=:et, status='RESCHEDULED', confirmation_digest=:dig, updated_at=now()
        WHERE workspace_id=:w AND id=:i
    """), {"w": wid, "i": appointment_id, "sa": body.new_start_at, "et": new_end, "dig": new_dig})
    _record_history(db, wid, appointment_id, appt["status"], "RESCHEDULED", access.membership.user_id, body.reason)
    _record_crm_activity(db, wid, appt["branch_id"], appt["contact_id"], "appointment_rescheduled", access.membership.user_id)
    from server.workflow_engine import dispatch_business_event
    dispatch_business_event(db, wid, "appointment.rescheduled", f"appointment.rescheduled:{appointment_id}:{new_dig[:8]}", {
        "appointment_id": str(appointment_id), "contact_id": str(appt["contact_id"]) if appt["contact_id"] else None,
        "booking_ref": appt["booking_ref"], "status": "RESCHEDULED",
    }, branch_id=appt["branch_id"], actor_id=access.membership.user_id)
    return {"id": str(appointment_id), "status": "RESCHEDULED", "start_at": body.new_start_at.isoformat(), "end_at": new_end.isoformat()}


@router.post("/appointments/{appointment_id}/cancel")
def cancel_booking(appointment_id: UUID, body: CancelInput, access: Authorized, db: DB):
    wid = access.workspace.id
    appt = db.execute(text("SELECT * FROM ops_appointments WHERE workspace_id=:w AND id=:i FOR UPDATE"),
                      {"w": wid, "i": appointment_id}).mappings().first()
    if not appt:
        raise HTTPException(404, "Appointment not found.")
    if appt["status"] == "CANCELLED":
        return {"duplicate": True, "status": "CANCELLED"}
    if appt["status"] in {"COMPLETED", "EXPIRED"}:
        raise HTTPException(409, f"Cannot cancel appointment in status {appt['status']}.")
    db.execute(text("UPDATE ops_appointments SET status='CANCELLED', cancel_reason=:r, hold_expires_at=NULL, updated_at=now() WHERE workspace_id=:w AND id=:i"),
               {"w": wid, "i": appointment_id, "r": body.reason})
    _record_history(db, wid, appointment_id, appt["status"], "CANCELLED", access.membership.user_id, body.reason)
    _record_crm_activity(db, wid, appt["branch_id"], appt["contact_id"], "appointment_cancelled", access.membership.user_id)
    from server.workflow_engine import dispatch_business_event
    dispatch_business_event(db, wid, "appointment.cancelled", f"appointment.cancelled:{appointment_id}", {
        "appointment_id": str(appointment_id), "contact_id": str(appt["contact_id"]) if appt["contact_id"] else None,
        "booking_ref": appt["booking_ref"], "status": "CANCELLED", "reason": body.reason,
    }, branch_id=appt["branch_id"], actor_id=access.membership.user_id)
    return {"duplicate": False, "id": str(appointment_id), "status": "CANCELLED"}


@router.get("/appointments/{appointment_id}")
def get_appointment(appointment_id: UUID, access: Authorized, db: DB):
    wid = access.workspace.id
    appt = db.execute(text("SELECT * FROM ops_appointments WHERE workspace_id=:w AND id=:i"),
                      {"w": wid, "i": appointment_id}).mappings().first()
    if not appt:
        raise HTTPException(404, "Appointment not found.")
    hist = [dict(h, id=str(h["id"])) for h in db.execute(text("""
        SELECT id, from_status, to_status, reason, occurred_at
        FROM ops_appointment_history WHERE workspace_id=:w AND appointment_id=:a ORDER BY occurred_at DESC
    """), {"w": wid, "a": appointment_id}).mappings().all()]
    return {
        **dict(appt), "id": str(appt["id"]),
        "contact_id": str(appt["contact_id"]) if appt["contact_id"] else None,
        "service_id": str(appt["service_id"]) if appt["service_id"] else None,
        "resource_id": str(appt["resource_id"]) if appt["resource_id"] else None,
        "history": hist,
    }
