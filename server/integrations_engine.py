"""Phase 20 — Integration catalog, SSRF webhook guard, safe formula-escaped CSV & typed field mapper."""

from __future__ import annotations

import ipaddress
import socket
import urllib.parse
from typing import Any

INTEGRATION_CATALOG = [
    {"key": "google_calendar", "name": "Google Calendar", "category": "Calendar", "status": "MOCK",
     "description": "Appointment sync, availability checks & conflict detection (local simulator active; OAuth unavailable).",
     "actions": ["create_event", "update_event", "cancel_event"], "triggers": ["event.changed"], "sandbox_available": True},
    {"key": "google_sheets", "name": "Google Sheets", "category": "Spreadsheet", "status": "MOCK",
     "description": "Lead/contact import preview, dedup, safe formula-escaped export (local simulator active).",
     "actions": ["append_row", "import_rows"], "triggers": ["row.added"], "sandbox_available": True},
    {"key": "whatsapp_business", "name": "WhatsApp Business", "category": "Communication", "status": "MOCK",
     "description": "Omnichannel template & session messaging (local simulator active; Meta credentials not configured).",
     "actions": ["send_message", "send_template"], "triggers": ["message.received"], "sandbox_available": True},
    {"key": "sms_gateway", "name": "SMS Gateway", "category": "Communication", "status": "MOCK",
     "description": "Transactional/promotional SMS with DLT metadata (local simulator active).",
     "actions": ["send_sms"], "triggers": ["delivery.updated"], "sandbox_available": True},
    {"key": "email_smtp", "name": "Transactional Email / SMTP", "category": "Communication", "status": "MOCK",
     "description": "Threaded email composer with sanitised HTML (local simulator active).",
     "actions": ["send_email"], "triggers": ["bounce.received"], "sandbox_available": True},
    {"key": "zoho_crm", "name": "Zoho CRM", "category": "CRM", "status": "UNCONFIGURED",
     "description": "Connector scaffold for Contacts/Leads/Deals sync (requires authorised OAuth credentials).",
     "actions": ["upsert_contact", "create_lead"], "triggers": ["lead.updated"], "sandbox_available": False},
    {"key": "salesforce", "name": "Salesforce", "category": "CRM", "status": "UNCONFIGURED",
     "description": "Connector scaffold for enterprise CRM sync (requires authorised OAuth app).",
     "actions": ["upsert_contact"], "triggers": ["opportunity.updated"], "sandbox_available": False},
    {"key": "hubspot", "name": "HubSpot", "category": "CRM", "status": "UNCONFIGURED",
     "description": "Connector scaffold for Contacts/Deals sync (requires API token).",
     "actions": ["upsert_contact"], "triggers": ["deal.stage_changed"], "sandbox_available": False},
    {"key": "erpnext", "name": "ERPNext", "category": "ERP", "status": "UNCONFIGURED",
     "description": "Connector scaffold for inventory, orders and invoicing.",
     "actions": ["sync_inventory"], "triggers": ["order.created"], "sandbox_available": False},
    {"key": "odoo", "name": "Odoo", "category": "ERP", "status": "UNCONFIGURED",
     "description": "Connector scaffold for ERP resources and CRM objects.",
     "actions": ["sync_products"], "triggers": ["invoice.paid"], "sandbox_available": False},
    {"key": "hospital_hms", "name": "Hospital HMS Adapter", "category": "Healthcare", "status": "MOCK",
     "description": "External hospital scheduling boundary (local mock; Yashoda remains REQUEST_ONLY until approved).",
     "actions": ["sync_appointment"], "triggers": ["slot.updated"], "sandbox_available": True},
    {"key": "custom_webhook", "name": "Custom Webhook / API", "category": "Custom API", "status": "CONFIGURED",
     "description": "Signed incoming/outgoing webhooks with SSRF restrictions and dead-letter tracking.",
     "actions": ["invoke_webhook"], "triggers": ["webhook.received"], "sandbox_available": True},
]


def _is_blocked_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped:
        ip_obj = ip_obj.ipv4_mapped
    return (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_reserved
        or ip_obj.is_multicast
        or ip_obj.is_unspecified
    )


def validate_webhook_url(url: str, *, resolve_dns: bool = True) -> tuple[bool, str]:
    """Enforce SSRF protection: reject private/loopback/link-local IPs including DNS resolution & IPv4-mapped IPv6."""
    try:
        parsed = urllib.parse.urlparse((url or "").strip())
    except Exception:
        return False, "Malformed URL."
    if parsed.scheme not in {"https", "http"}:
        return False, "Only http/https webhook URLs are allowed."
    host = (parsed.hostname or "").strip().lower()
    if not host or host in {"localhost", "127.0.0.1", "::1", "0.0.0.0"} or host.endswith(".local"):
        return False, "Loopback and local destinations are blocked for security."
    try:
        ip = ipaddress.ip_address(host)
        if _is_blocked_ip(ip):
            return False, "Private/internal IP addresses are blocked (SSRF protection)."
        return True, "ok"
    except ValueError:
        pass
    if resolve_dns:
        try:
            infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
            for info in infos:
                resolved_ip = ipaddress.ip_address(info[4][0])
                if _is_blocked_ip(resolved_ip):
                    return False, "Webhook hostname resolves to a blocked internal IP (SSRF protection)."
        except socket.gaierror:
            return False, "Webhook hostname could not be resolved."
    return True, "ok"


def escape_csv_cell(value: Any) -> str:
    """Protect exported spreadsheet cells from formula-injection attacks."""
    s = "" if value is None else str(value)
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + s
    return s


def apply_field_mapping(source_row: dict, rules: list[dict]) -> tuple[dict, list[str]]:
    """Safe typed field transformer (NO eval/exec). Returns (mapped_dict, errors)."""
    out: dict[str, Any] = {}
    errors: list[str] = []
    for r in rules or []:
        src = str(r.get("source", "")).strip()
        dst = str(r.get("destination", "")).strip()
        kind = str(r.get("type", "string")).strip()
        required = bool(r.get("required", False))
        default = r.get("default")
        if not src or not dst:
            continue
        val = source_row.get(src, default)
        if val is None or (isinstance(val, str) and val.strip() == ""):
            if default is not None:
                val = default
            elif required:
                errors.append(f"Missing required field '{src}' -> '{dst}'.")
                continue
            else:
                out[dst] = None
                continue
        try:
            if kind == "string":
                out[dst] = str(val).strip()
            elif kind == "int":
                out[dst] = int(float(val))
            elif kind == "float":
                out[dst] = float(val)
            elif kind == "bool":
                out[dst] = str(val).strip().lower() in {"1", "true", "yes", "y"}
            elif kind == "enum":
                mapping = r.get("enum_map") or {}
                out[dst] = mapping.get(str(val), mapping.get(str(val).lower(), default or str(val)))
            else:
                out[dst] = val
        except (TypeError, ValueError):
            errors.append(f"Invalid {kind} value for '{src}': {val!r}")
    return out, errors
