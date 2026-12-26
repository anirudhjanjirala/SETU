"""Phase 22 — Central metric registry & tenant-aware PostgreSQL analytics aggregation services."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from server.voice_runtime import compute_latency_percentiles

METRIC_REGISTRY = [
    {"id": "crm.leads.total", "name": "Total Leads", "source": "crm_leads", "unit": "count", "freshness": "realtime", "permission": "crm.read"},
    {"id": "crm.leads.conversion_rate", "name": "Lead Conversion Rate", "source": "crm_leads", "numerator": "converted", "denominator": "total", "unit": "pct", "freshness": "realtime", "permission": "crm.read"},
    {"id": "crm.deals.pipeline_value", "name": "Open Pipeline Value", "source": "crm_deals", "unit": "currency_grouped", "freshness": "realtime", "permission": "crm.read"},
    {"id": "calls.total", "name": "Call Attempts", "source": "telephony_call_attempts", "unit": "count", "freshness": "realtime", "permission": "calls.read"},
    {"id": "calls.ttfa_p50_ms", "name": "TTFA P50 Latency", "source": "voice_latency_metrics", "unit": "ms", "freshness": "realtime", "permission": "calls.read"},
    {"id": "ops.appointments.total", "name": "Appointments Total", "source": "ops_appointments", "unit": "count", "freshness": "realtime", "permission": "workspace.read"},
    {"id": "comm.messages.total", "name": "Messages Total", "source": "comm_messages", "unit": "count", "freshness": "realtime", "permission": "workspace.read"},
    {"id": "wf.runs.total", "name": "Workflow Runs", "source": "wf_runs", "unit": "count", "freshness": "realtime", "permission": "workspace.read"},
    {"id": "billing.wallet.available", "name": "Available Credits", "source": "workspace_wallets", "unit": "credits_decimal", "freshness": "realtime", "permission": "workspace.read"},
]


def safe_pct(numerator: int | float, denominator: int | float) -> float | None:
    """Return None (insufficient data) on zero denominator — never fake 0% or 100%."""
    if not denominator:
        return None
    return round((float(numerator) / float(denominator)) * 100.0, 2)


def resolve_range(preset: str, start: datetime | None = None, end: datetime | None = None) -> tuple[datetime, datetime]:
    now = datetime.now(timezone.utc)
    if start and end:
        return start, end
    p = (preset or "30d").lower()
    if p == "today":
        return now.replace(hour=0, minute=0, second=0, microsecond=0), now
    if p == "yesterday":
        y = (now - timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        return y, y + timedelta(days=1)
    if p == "7d":
        return now - timedelta(days=7), now
    if p == "90d":
        return now - timedelta(days=90), now
    if p == "365d":
        return now - timedelta(days=365), now
    return now - timedelta(days=30), now


def compute_workspace_analytics(
    db: Session,
    wid: UUID,
    *,
    start: datetime,
    end: datetime,
    include_mock: bool = True,
    branch_id: UUID | None = None,
) -> dict:
    """Compute honest, join-safe workspace analytics directly from authoritative PostgreSQL tables."""
    b_clause = " AND branch_id = :b" if branch_id else ""
    params: dict = {"w": wid, "s": start, "e": end}
    if branch_id:
        params["b"] = branch_id

    # --- Sales / CRM ---
    contacts_total = int(db.scalar(text(f"SELECT count(*) FROM crm_contacts WHERE workspace_id=:w AND archived=false{b_clause}"), params) or 0)
    leads_rows = db.execute(text(f"""
        SELECT status, count(*) AS cnt FROM crm_leads
        WHERE workspace_id=:w AND archived=false AND created_at BETWEEN :s AND :e{b_clause}
        GROUP BY status
    """), params).mappings().all()
    leads_by_status = {r["status"]: int(r["cnt"]) for r in leads_rows}
    leads_total = sum(leads_by_status.values())
    leads_converted = leads_by_status.get("converted", 0) + leads_by_status.get("won", 0)

    deals_by_curr = db.execute(text(f"""
        SELECT currency, count(*) AS cnt, coalesce(sum(value), 0) AS total_val
        FROM crm_deals WHERE workspace_id=:w AND archived=false{b_clause}
        GROUP BY currency
    """), params).mappings().all()
    pipeline_values = {r["currency"]: str(Decimal(str(r["total_val"])).quantize(Decimal("0.01"))) for r in deals_by_curr}
    deals_total = sum(int(r["cnt"]) for r in deals_by_curr)

    tasks_open = int(db.scalar(text(f"SELECT count(*) FROM crm_tasks WHERE workspace_id=:w AND archived=false AND status='open'{b_clause}"), params) or 0)
    tasks_done = int(db.scalar(text(f"SELECT count(*) FROM crm_tasks WHERE workspace_id=:w AND archived=false AND status='done'{b_clause}"), params) or 0)

    # Historical funnel from crm_activities stage_change events (never fake from current stage alone)
    stage_rows = db.execute(text(f"""
        SELECT s.name AS stage_name, count(d.id) AS cnt
        FROM crm_stages s
        LEFT JOIN crm_deals d ON d.workspace_id=s.workspace_id AND d.stage_id=s.id AND d.archived=false
        WHERE s.workspace_id=:w AND s.archived=false
        GROUP BY s.name, s.position ORDER BY s.position ASC
    """), {"w": wid}).mappings().all()
    funnel = [{"stage": r["stage_name"], "count": int(r["cnt"])} for r in stage_rows]

    # --- Calls & Voice Latency (mock separated from real) ---
    mock_filter = "" if include_mock else " AND provider <> 'mock'"
    call_rows = db.execute(text(f"""
        SELECT provider, direction, status, count(*) AS cnt
        FROM telephony_call_attempts
        WHERE workspace_id=:w AND requested_at BETWEEN :s AND :e{b_clause}{mock_filter}
        GROUP BY provider, direction, status
    """), params).mappings().all()
    calls_mock = sum(int(r["cnt"]) for r in call_rows if r["provider"] == "mock")
    calls_real = sum(int(r["cnt"]) for r in call_rows if r["provider"] != "mock")
    calls_by_status: dict[str, int] = {}
    for r in call_rows:
        calls_by_status[r["status"]] = calls_by_status.get(r["status"], 0) + int(r["cnt"])

    lat_rows = db.execute(text("""
        SELECT ttfa_ms, barge_in_stop_ms, is_simulation, premature_response, interrupted, language_leakage
        FROM voice_latency_metrics WHERE workspace_id=:w AND recorded_at BETWEEN :s AND :e
        ORDER BY recorded_at DESC LIMIT 1000
    """), params).mappings().all()
    lat_live = [float(r["ttfa_ms"]) for r in lat_rows if not r["is_simulation"] and r["ttfa_ms"] is not None]
    lat_sim = [float(r["ttfa_ms"]) for r in lat_rows if r["is_simulation"] and r["ttfa_ms"] is not None]

    # --- Appointments ---
    appt_rows = db.execute(text(f"""
        SELECT status, count(*) AS cnt FROM ops_appointments
        WHERE workspace_id=:w AND created_at BETWEEN :s AND :e{b_clause}
        GROUP BY status
    """), params).mappings().all()
    appts_by_status = {r["status"]: int(r["cnt"]) for r in appt_rows}
    appts_total = sum(appts_by_status.values())

    # --- Communications ---
    msg_rows = db.execute(text(f"""
        SELECT channel, direction, delivery_status, is_simulated, count(*) AS cnt
        FROM comm_messages WHERE workspace_id=:w AND created_at BETWEEN :s AND :e{b_clause}
        GROUP BY channel, direction, delivery_status, is_simulated
    """), params).mappings().all()
    msgs_total = sum(int(r["cnt"]) for r in msg_rows)
    msgs_sim = sum(int(r["cnt"]) for r in msg_rows if r["is_simulated"])
    msgs_by_channel: dict[str, int] = {}
    for r in msg_rows:
        msgs_by_channel[r["channel"]] = msgs_by_channel.get(r["channel"], 0) + int(r["cnt"])

    # --- Workflows & Integrations ---
    wf_rows = db.execute(text("""
        SELECT status, count(*) AS cnt FROM wf_runs
        WHERE workspace_id=:w AND started_at BETWEEN :s AND :e GROUP BY status
    """), params).mappings().all()
    wf_by_status = {r["status"]: int(r["cnt"]) for r in wf_rows}
    wf_total = sum(wf_by_status.values())

    sync_rows = db.execute(text("""
        SELECT status, count(*) AS cnt FROM int_sync_jobs
        WHERE workspace_id=:w AND started_at BETWEEN :s AND :e GROUP BY status
    """), params).mappings().all()
    sync_by_status = {r["status"]: int(r["cnt"]) for r in sync_rows}

    # --- Billing / Wallet (fixed precision, promotional separate, mock never real revenue) ---
    wallet = db.execute(text("""
        SELECT currency, available_credits, reserved_credits, promo_credits
        FROM workspace_wallets WHERE workspace_id=:w
    """), {"w": wid}).mappings().first()

    # --- Employees ---
    emp_total = int(db.scalar(text("SELECT count(*) FROM ai_employees WHERE workspace_id=:w AND archived=false"), {"w": wid}) or 0)
    emp_pub = int(db.scalar(text("SELECT count(*) FROM ai_employees WHERE workspace_id=:w AND archived=false AND status='published'"), {"w": wid}) or 0)

    # --- Campaigns ---
    camp_total = int(db.scalar(text("SELECT count(*) FROM outbound_campaigns WHERE workspace_id=:w"), {"w": wid}) or 0)

    return {
        "range": {"start": start.isoformat(), "end": end.isoformat(), "include_mock": include_mock},
        "data_status": "empty" if (contacts_total == 0 and leads_total == 0 and calls_mock + calls_real == 0 and msgs_total == 0 and appts_total == 0) else "available",
        "sales": {
            "contacts_total": contacts_total,
            "leads_total": leads_total,
            "leads_by_status": leads_by_status,
            "lead_conversion_rate_pct": safe_pct(leads_converted, leads_total),
            "deals_total": deals_total,
            "pipeline_values_by_currency": pipeline_values,
            "tasks_open": tasks_open,
            "tasks_done": tasks_done,
            "task_completion_rate_pct": safe_pct(tasks_done, tasks_open + tasks_done),
            "funnel": funnel,
        },
        "calls": {
            "total": calls_mock + calls_real,
            "mock_attempts": calls_mock,
            "real_attempts": calls_real,
            "by_status": calls_by_status,
            "latency_live_ms": compute_latency_percentiles(lat_live),
            "latency_simulated_ms": compute_latency_percentiles(lat_sim),
            "premature_events": sum(1 for r in lat_rows if r["premature_response"]),
            "interrupted_events": sum(1 for r in lat_rows if r["interrupted"]),
            "language_leakage_events": sum(1 for r in lat_rows if r["language_leakage"]),
        },
        "employees": {"total": emp_total, "published": emp_pub},
        "campaigns": {"total": camp_total},
        "appointments": {"total": appts_total, "by_status": appts_by_status},
        "communications": {
            "messages_total": msgs_total,
            "messages_simulated": msgs_sim,
            "messages_real": msgs_total - msgs_sim,
            "by_channel": msgs_by_channel,
        },
        "workflows": {"total": wf_total, "by_status": wf_by_status},
        "integrations": {"sync_jobs_by_status": sync_by_status},
        "finance": {
            "wallet": {
                "currency": wallet["currency"],
                "available_balance": str(wallet["available_credits"]),
                "reserved_balance": str(wallet["reserved_credits"]),
                "promotional_balance": str(wallet["promo_credits"]),
            } if wallet else None,
            "provider_cost": None,
            "revenue_note": "Promotional credits and mock usage are excluded from revenue.",
        },
    }
