"""Phase 26 — Commercial SaaS: Payment provider contracts & simulator, PDF invoice generation, white-label branding & workspace lifecycle."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Literal, Protocol
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from server.identity import DB, protect_write
from server.platform_admin import Admin
from server.report_exports import export_pdf
from server.workspaces import Authorized

ws_comm_router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}/commercial", dependencies=[Depends(protect_write)])
platform_fin_router = APIRouter(prefix="/api/platform/v1/finance", dependencies=[Depends(protect_write)])


# --- Payment Provider Contracts ---

class PaymentProvider(Protocol):
    name: str
    is_live: bool

    def create_order(self, amount_minor: int, currency: str, reference: str) -> dict: ...


class PaymentSimulator:
    name = "simulator"
    is_live = False

    def create_order(self, amount_minor: int, currency: str, reference: str) -> dict:
        return {"provider_order_id": f"sim_ord_{uuid4().hex[:12]}", "status": "pending", "is_simulated": True}


class RazorpayBoundary:
    name = "razorpay_boundary"
    is_live = False

    def create_order(self, amount_minor: int, currency: str, reference: str) -> dict:
        raise RuntimeError("Razorpay provider is not configured (PROVIDER_BLOCKED).")


class StripeBoundary:
    name = "stripe_boundary"
    is_live = False

    def create_order(self, amount_minor: int, currency: str, reference: str) -> dict:
        raise RuntimeError("Stripe provider is not configured (PROVIDER_BLOCKED).")


def _require_owner_or_admin(access) -> None:
    if access.membership.role not in {"Owner", "Admin"}:
        raise HTTPException(403, "Owner or Admin required.")


# --- Payment Orders & Duplicate-Safe Callbacks ---

class PaymentOrderBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    amount_minor: int = Field(ge=100, le=100_000_000)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    credits_to_grant: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    provider: Literal["simulator", "razorpay_boundary", "stripe_boundary"] = "simulator"
    idempotency_key: str = Field(min_length=4, max_length=160)


class PaymentCallbackBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    provider_event_id: str = Field(min_length=3, max_length=160)
    event_type: Literal["paid", "failed", "expired", "refunded", "partial_refund"]
    payload: dict = Field(default_factory=dict)


@ws_comm_router.post("/payment-orders", status_code=201)
def create_payment_order(body: PaymentOrderBody, access: Authorized, db: DB):
    _require_owner_or_admin(access)
    if body.provider != "simulator":
        raise HTTPException(503, f"Payment provider '{body.provider}' is not configured (PROVIDER_BLOCKED).")
    existing = db.execute(text("""
        SELECT id, provider_order_id, status, is_simulated FROM payment_orders
        WHERE workspace_id=:w AND idempotency_key=:ik
    """), {"w": access.workspace.id, "ik": body.idempotency_key}).mappings().first()
    if existing:
        return {**dict(existing, id=str(existing["id"])), "idempotent": True}
    sim = PaymentSimulator().create_order(body.amount_minor, body.currency, body.idempotency_key)
    oid = uuid4()
    db.execute(text("""
        INSERT INTO payment_orders (
            workspace_id, id, provider, provider_order_id, amount_minor, currency,
            credits_to_grant, status, idempotency_key, is_simulated
        ) VALUES (
            :w, :id, 'simulator', :poid, :amt, :cur, :cred, 'pending', :ik, true
        )
    """), {
        "w": access.workspace.id, "id": oid, "poid": sim["provider_order_id"],
        "amt": body.amount_minor, "cur": body.currency.upper(),
        "cred": body.credits_to_grant, "ik": body.idempotency_key,
    })
    return {"id": str(oid), "provider_order_id": sim["provider_order_id"], "status": "pending", "is_simulated": True}


@ws_comm_router.post("/payment-orders/{order_id}/callback")
def handle_payment_callback(order_id: UUID, body: PaymentCallbackBody, access: Authorized, db: DB):
    _require_owner_or_admin(access)
    order = db.execute(text("""
        SELECT id, status, amount_minor, currency, is_simulated FROM payment_orders
        WHERE workspace_id=:w AND id=:oid
    """), {"w": access.workspace.id, "oid": order_id}).mappings().first()
    if not order:
        raise HTTPException(404, "Payment order not found.")
    # Deduplicate callback via unique provider_event_id
    dup = db.execute(text("""
        SELECT id FROM payment_events WHERE workspace_id=:w AND provider_event_id=:peid
    """), {"w": access.workspace.id, "peid": body.provider_event_id}).first()
    if dup:
        return {"duplicate": True, "status": order["status"], "is_simulated": order["is_simulated"]}
    db.execute(text("""
        INSERT INTO payment_events (workspace_id, id, order_id, provider_event_id, event_type, payload)
        VALUES (:w, :id, :oid, :peid, :et, CAST(:pl AS jsonb))
    """), {
        "w": access.workspace.id, "id": uuid4(), "oid": order_id,
        "peid": body.provider_event_id, "et": body.event_type, "pl": json.dumps(body.payload),
    })
    # Protect terminal states from out-of-order regressions (e.g. failed after paid)
    cur = order["status"]
    rank = {"created": 0, "pending": 1, "failed": 2, "expired": 2, "paid": 3, "partial_refund": 4, "refunded": 5}
    if rank.get(body.event_type, 0) >= rank.get(cur, 0):
        next_status = body.event_type
        db.execute(text("""
            UPDATE payment_orders SET status=:st, updated_at=now() WHERE workspace_id=:w AND id=:oid
        """), {"w": access.workspace.id, "oid": order_id, "st": next_status})
    else:
        next_status = cur
    return {"duplicate": False, "status": next_status, "is_simulated": order["is_simulated"]}


@ws_comm_router.get("/payment-methods")
def payment_methods(access: Authorized):
    return {
        "methods": [
            {"id": "simulator", "label": "Local Payment Simulator (Test Only)", "available": True, "is_simulated": True},
            {"id": "razorpay", "label": "Razorpay (PROVIDER_BLOCKED)", "available": False, "is_simulated": False},
            {"id": "stripe", "label": "Stripe (PROVIDER_BLOCKED)", "available": False, "is_simulated": False},
        ]
    }


# --- PDF Invoices ---

class InvoiceCreateBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    description: str = Field(min_length=2, max_length=200)
    subtotal_minor: int = Field(ge=0, le=100_000_000)
    tax_minor: int = Field(default=0, ge=0, le=100_000_000)
    discount_minor: int = Field(default=0, ge=0, le=100_000_000)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    business_tax_id: str = Field(default="", max_length=64)


@ws_comm_router.get("/invoices")
def list_invoices(access: Authorized, db: DB):
    rows = db.execute(text("""
        SELECT id, invoice_number, currency, subtotal_minor, tax_minor, discount_minor,
               total_minor, paid_minor, status, is_test_document, issued_at
        FROM billing_invoices WHERE workspace_id=:w ORDER BY issued_at DESC LIMIT 100
    """), {"w": access.workspace.id}).mappings().all()
    return {"invoices": [dict(r, id=str(r["id"]), issued_at=r["issued_at"].isoformat() if r["issued_at"] else None) for r in rows]}


@ws_comm_router.post("/invoices", status_code=201)
def create_invoice(body: InvoiceCreateBody, access: Authorized, db: DB):
    _require_owner_or_admin(access)
    total = max(0, body.subtotal_minor + body.tax_minor - body.discount_minor)
    now = datetime.now(timezone.utc)
    inv_id = uuid4()
    inv_num = f"TEST-{now.strftime('%Y%m')}-{uuid4().hex[:6].upper()}"
    db.execute(text("""
        INSERT INTO billing_invoices (
            workspace_id, id, invoice_number, period_start, period_end, currency,
            subtotal_minor, tax_minor, discount_minor, total_minor, paid_minor,
            status, is_test_document, business_tax_id, business_identity, platform_identity
        ) VALUES (
            :w, :id, :num, :ps, :pe, :cur,
            :sub, :tax, :disc, :tot, 0,
            'issued', true, :taxid, CAST(:bi AS jsonb), CAST(:pi AS jsonb)
        )
    """), {
        "w": access.workspace.id, "id": inv_id, "num": inv_num,
        "ps": now - timedelta(days=30), "pe": now, "cur": body.currency.upper(),
        "sub": body.subtotal_minor, "tax": body.tax_minor, "disc": body.discount_minor,
        "tot": total, "taxid": body.business_tax_id,
        "bi": json.dumps({"name": access.workspace.name}),
        "pi": json.dumps({"name": "Universal AI Business SaaS (TEST)"}),
    })
    db.execute(text("""
        INSERT INTO billing_invoice_items (workspace_id, id, invoice_id, description, quantity, unit_price_minor, amount_minor, item_type)
        VALUES (:w, :id, :inv, :desc, 1, :amt, :amt, 'subscription')
    """), {"w": access.workspace.id, "id": uuid4(), "inv": inv_id, "desc": body.description, "amt": body.subtotal_minor})
    return {"id": str(inv_id), "invoice_number": inv_num, "total_minor": total, "is_test_document": True}


@ws_comm_router.get("/invoices/{invoice_id}/pdf")
def download_invoice_pdf(invoice_id: UUID, access: Authorized, db: DB):
    inv = db.execute(text("""
        SELECT id, invoice_number, currency, subtotal_minor, tax_minor, discount_minor, total_minor, status, is_test_document
        FROM billing_invoices WHERE workspace_id=:w AND id=:id
    """), {"w": access.workspace.id, "id": invoice_id}).mappings().first()
    if not inv:
        raise HTTPException(404, "Invoice not found.")
    items = db.execute(text("""
        SELECT description, quantity, amount_minor FROM billing_invoice_items
        WHERE workspace_id=:w AND invoice_id=:id
    """), {"w": access.workspace.id, "id": invoice_id}).mappings().all()
    rows = [[str(it["description"]), str(it["quantity"]), f"{inv['currency']} {it['amount_minor'] / 100:.2f}"] for it in items]
    rows.append(["Tax (configured)", "—", f"{inv['currency']} {inv['tax_minor'] / 100:.2f}"])
    rows.append(["Discount", "—", f"-{inv['currency']} {inv['discount_minor'] / 100:.2f}"])
    rows.append(["TOTAL (TEST DOCUMENT)", "—", f"{inv['currency']} {inv['total_minor'] / 100:.2f}"])
    pdf_bytes = export_pdf(f"Invoice {inv['invoice_number']} (TEST)", ["Description", "Qty", "Amount"], rows)
    return Response(content=pdf_bytes, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{inv["invoice_number"]}.pdf"'})


# --- White-Label Branding ---

class WhiteLabelBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    display_name: str = Field(default="", max_length=160)
    logo_url: str = Field(default="", max_length=500)
    favicon_url: str = Field(default="", max_length=500)
    primary_color: str = Field(default="#116b59", max_length=20)
    secondary_color: str = Field(default="#d9f1e6", max_length=20)
    theme_default: Literal["light", "dark", "system"] = "system"
    invoice_brand_name: str = Field(default="", max_length=160)
    report_brand_name: str = Field(default="", max_length=160)
    comm_brand_name: str = Field(default="", max_length=160)
    support_email: str = Field(default="", max_length=320)
    support_phone: str = Field(default="", max_length=40)
    custom_domain: str = Field(default="", max_length=255)


@ws_comm_router.get("/branding")
def get_branding(access: Authorized, db: DB):
    row = db.execute(text("SELECT * FROM white_label_configs WHERE workspace_id=:w"), {"w": access.workspace.id}).mappings().first()
    if not row:
        return WhiteLabelBody(display_name=access.workspace.name).model_dump() | {"custom_domain_status": "unconfigured"}
    return {k: (v.isoformat() if isinstance(v, datetime) else (str(v) if isinstance(v, UUID) else v)) for k, v in row.items()}


@ws_comm_router.put("/branding")
def save_branding(body: WhiteLabelBody, access: Authorized, db: DB):
    _require_owner_or_admin(access)
    domain_status = "unavailable" if body.custom_domain else "unconfigured"
    db.execute(text("""
        INSERT INTO white_label_configs (
            workspace_id, display_name, logo_url, favicon_url, primary_color, secondary_color,
            theme_default, invoice_brand_name, report_brand_name, comm_brand_name,
            support_email, support_phone, custom_domain, custom_domain_status, updated_at
        ) VALUES (
            :w, :dn, :lu, :fu, :pc, :sc, :td, :ib, :rb, :cb, :se, :sp, :cd, :cds, now()
        )
        ON CONFLICT (workspace_id) DO UPDATE SET
            display_name=:dn, logo_url=:lu, favicon_url=:fu, primary_color=:pc, secondary_color=:sc,
            theme_default=:td, invoice_brand_name=:ib, report_brand_name=:rb, comm_brand_name=:cb,
            support_email=:se, support_phone=:sp, custom_domain=:cd, custom_domain_status=:cds, updated_at=now()
    """), {
        "w": access.workspace.id, "dn": body.display_name, "lu": body.logo_url, "fu": body.favicon_url,
        "pc": body.primary_color, "sc": body.secondary_color, "td": body.theme_default,
        "ib": body.invoice_brand_name, "rb": body.report_brand_name, "cb": body.comm_brand_name,
        "se": body.support_email, "sp": body.support_phone, "cd": body.custom_domain, "cds": domain_status,
    })
    return {"saved": True, "custom_domain_status": domain_status}


# --- Workspace Lifecycle ---

class LifecycleBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    to_state: Literal["registered", "onboarding", "trial", "active", "suspended", "cancelled", "archived"]
    reason: str = Field(default="", max_length=500)


@ws_comm_router.get("/lifecycle")
def get_lifecycle(access: Authorized, db: DB):
    rows = db.execute(text("""
        SELECT id, from_state, to_state, reason, occurred_at FROM workspace_lifecycle_events
        WHERE workspace_id=:w ORDER BY occurred_at DESC LIMIT 50
    """), {"w": access.workspace.id}).mappings().all()
    return {"events": [dict(r, id=str(r["id"]), occurred_at=r["occurred_at"].isoformat() if r["occurred_at"] else None) for r in rows]}


@ws_comm_router.post("/lifecycle", status_code=201)
def record_lifecycle(body: LifecycleBody, access: Authorized, db: DB):
    _require_owner_or_admin(access)
    last = db.scalar(text("""
        SELECT to_state FROM workspace_lifecycle_events WHERE workspace_id=:w ORDER BY occurred_at DESC LIMIT 1
    """), {"w": access.workspace.id}) or "registered"
    eid = uuid4()
    db.execute(text("""
        INSERT INTO workspace_lifecycle_events (workspace_id, id, from_state, to_state, reason, actor_id)
        VALUES (:w, :id, :fs, :ts, :r, :u)
    """), {"w": access.workspace.id, "id": eid, "fs": last, "ts": body.to_state, "r": body.reason, "u": access.membership.user_id})
    return {"id": str(eid), "from_state": last, "to_state": body.to_state}


# --- Platform Finance Overview ---

@platform_fin_router.get("/commercial-summary")
def platform_commercial_summary(admin: Admin, db: DB):
    admin.require("platform.finance.read")
    inv_cnt = int(db.scalar(text("SELECT count(*) FROM billing_invoices")) or 0)
    inv_test = int(db.scalar(text("SELECT count(*) FROM billing_invoices WHERE is_test_document=true")) or 0)
    ord_sim = int(db.scalar(text("SELECT count(*) FROM payment_orders WHERE is_simulated=true")) or 0)
    ord_live = int(db.scalar(text("SELECT count(*) FROM payment_orders WHERE is_simulated=false")) or 0)
    return {
        "invoices_total": inv_cnt,
        "invoices_test_documents": inv_test,
        "payment_orders_simulated": ord_sim,
        "payment_orders_live": ord_live,
        "collected_revenue": "unavailable (simulator only; no live payment provider configured)",
    }
