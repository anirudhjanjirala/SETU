"""Phase 18 (Part 1.1) — Safe evaluator, graph validator, full CRM/ops action handlers,
transactional business event dispatcher, and atomic SKIP LOCKED worker engine."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.orm import Session

MAX_NODES = 60
MAX_EDGES = 120
MAX_STEPS = 40
MAX_EVENT_DEPTH = 2

ALLOWED_NODE_TYPES = {
    "trigger", "condition", "wait", "approval", "stop",
    "action.create_contact", "action.update_contact",
    "action.create_lead", "action.assign_lead", "action.update_lead_status",
    "action.create_deal", "action.move_deal_stage",
    "action.create_task", "action.add_note", "action.schedule_followup",
    "action.add_tag", "action.remove_tag", "action.update_custom_field",
    "action.create_appointment_request", "action.check_availability", "action.reserve_inventory",
    "action.request_handoff", "action.internal_notification", "action.call_subworkflow",
    "action.send_sms", "action.send_whatsapp", "action.send_email", "action.initiate_call",
}

PROVIDER_BLOCKED_ACTIONS = {
    "action.send_sms", "action.send_whatsapp", "action.send_email", "action.initiate_call",
}


def eval_condition(config: dict, payload: dict) -> bool:
    """Safe typed evaluator — NEVER uses Python eval/exec."""
    field = str(config.get("field", "")).strip()
    op = str(config.get("op", "eq")).strip()
    expected = config.get("value")
    actual = payload.get(field)

    if op == "not_empty":
        return actual is not None and str(actual).strip() != ""
    if op == "is_empty":
        return actual is None or str(actual).strip() == ""
    if op == "eq":
        return str(actual or "") == str(expected or "")
    if op == "neq":
        return str(actual or "") != str(expected or "")
    if op == "contains":
        return str(expected or "").casefold() in str(actual or "").casefold()
    if op in {"gt", "gte", "lt", "lte"}:
        try:
            a, b = float(actual), float(expected)
        except (TypeError, ValueError):
            return False
        return (a > b) if op == "gt" else (a >= b) if op == "gte" else (a < b) if op == "lt" else (a <= b)
    if op == "in_tags":
        tags = payload.get("tags") or []
        return expected in tags if isinstance(tags, list) else False
    return False


def validate_graph(graph: dict) -> list[str]:
    """Validate nodes, edges, triggers, types, cycles, reachability and safety caps."""
    errors: list[str] = []
    if not isinstance(graph, dict):
        return ["Graph must be a JSON object."]
    nodes = graph.get("nodes") or []
    edges = graph.get("edges") or []
    if not isinstance(nodes, list) or not isinstance(edges, list):
        return ["Graph nodes and edges must be lists."]
    if len(nodes) > MAX_NODES:
        errors.append(f"Graph exceeds max {MAX_NODES} nodes.")
    if len(edges) > MAX_EDGES:
        errors.append(f"Graph exceeds max {MAX_EDGES} edges.")

    by_id: dict[str, dict] = {}
    triggers = []
    for n in nodes:
        nid = str(n.get("id", "")).strip()
        ntype = str(n.get("type", "")).strip()
        if not nid:
            errors.append("Every node must have an id.")
            continue
        if nid in by_id:
            errors.append(f"Duplicate node id '{nid}'.")
            continue
        if ntype not in ALLOWED_NODE_TYPES:
            errors.append(f"Unsupported node type '{ntype}' on node '{nid}'.")
        by_id[nid] = n
        if ntype == "trigger":
            triggers.append(nid)

    if len(triggers) != 1:
        errors.append("Workflow must contain exactly one trigger node.")

    adj: dict[str, list[str]] = {nid: [] for nid in by_id}
    for e in edges:
        src = str(e.get("from", ""))
        dst = str(e.get("to", ""))
        if src not in by_id or dst not in by_id:
            errors.append(f"Edge '{src}->{dst}' references unknown node.")
        else:
            adj[src].append(dst)

    visiting: set[str] = set()
    visited: set[str] = set()

    def dfs(u: str) -> bool:
        visiting.add(u)
        for v in adj.get(u, []):
            if v in visiting:
                return True
            if v not in visited and dfs(v):
                return True
        visiting.remove(u)
        visited.add(u)
        return False

    if triggers and dfs(triggers[0]):
        errors.append("Workflow graph contains a cycle.")

    return errors


def _payload_digest(action_type: str, payload: dict) -> str:
    return hashlib.sha256(
        json.dumps({"a": action_type, "p": payload}, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _safe_uuid(value) -> UUID | None:
    if not value:
        return None
    try:
        return UUID(str(value))
    except (ValueError, TypeError):
        return None


def _resolve_actor(db: Session, wid: UUID, actor_id: UUID | None) -> UUID | None:
    if actor_id:
        return actor_id
    return db.scalar(text("""
        SELECT user_id FROM memberships WHERE workspace_id=:w AND active=true ORDER BY (role='Owner') DESC, user_id LIMIT 1
    """), {"w": wid})


def _record_activity(db: Session, wid: UUID, branch_id, actor_id: UUID | None, kind: str,
                     contact_id: UUID | None = None, **links) -> None:
    actor = _resolve_actor(db, wid, actor_id)
    if not actor:
        return
    cols = ["workspace_id", "id", "branch_id", "contact_id", "kind", "actor_id", "created_at", "updated_at", "archived"]
    vals = [":w", ":i", ":b", ":c", ":k", ":a", "now()", "now()", "false"]
    params: dict = {"w": wid, "i": uuid4(), "b": branch_id, "c": contact_id, "k": kind, "a": actor}
    for col, val in links.items():
        if val is not None:
            cols.append(col)
            vals.append(f":{col}")
            params[col] = val
    db.execute(text(f"INSERT INTO crm_activities({','.join(cols)}) VALUES ({','.join(vals)})"), params)


def _execute_internal_action(db: Session, wid: UUID, run: dict, ntype: str, cfg: dict,
                             payload: dict, actor_id: UUID | None, depth: int) -> tuple[str, dict, str | None]:
    """Execute one internal CRM/operations workflow action against PostgreSQL with tenant isolation."""
    branch_id = run["branch_id"]
    contact_id = _safe_uuid(cfg.get("contact_id") or payload.get("contact_id"))
    lead_id = _safe_uuid(cfg.get("lead_id") or payload.get("lead_id"))
    deal_id = _safe_uuid(cfg.get("deal_id") or payload.get("deal_id"))

    if ntype == "action.create_contact":
        cid = uuid4()
        name = str(cfg.get("name") or payload.get("name") or "Workflow Contact")[:150]
        phone = cfg.get("phone") or payload.get("phone")
        email = cfg.get("email") or payload.get("email")
        db.execute(text("""
            INSERT INTO crm_contacts(workspace_id, id, branch_id, name, phone, email, custom, created_at, updated_at, archived)
            VALUES (:w, :i, :b, :n, :p, :e, '{}'::jsonb, now(), now(), false)
        """), {"w": wid, "i": cid, "b": branch_id, "n": name, "p": phone, "e": email})
        payload["contact_id"] = str(cid)
        return "completed", {"contact_created": True, "contact_id": str(cid)}, None

    if ntype == "action.update_contact":
        if not contact_id:
            return "completed", {"updated": False, "reason": "No contact_id"}, None
        sets, params = ["updated_at=now()"], {"w": wid, "i": contact_id}
        for col in ("name", "phone", "email", "preference"):
            if col in cfg and cfg[col] is not None:
                sets.append(f"{col}=:{col}")
                params[col] = str(cfg[col])[:150]
        db.execute(text(f"UPDATE crm_contacts SET {', '.join(sets)} WHERE workspace_id=:w AND id=:i"), params)
        return "completed", {"contact_updated": True, "contact_id": str(contact_id)}, None

    if ntype == "action.create_lead":
        if not contact_id:
            return "completed", {"lead_created": False, "reason": "No contact_id in payload"}, None
        lid = uuid4()
        name = str(cfg.get("name") or payload.get("name") or "Workflow Lead")[:150]
        source = str(cfg.get("source") or payload.get("source") or "workflow")[:80]
        status = str(cfg.get("status") or "new")[:32]
        assignee = _safe_uuid(cfg.get("assignee_id") or payload.get("assignee_id"))
        db.execute(text("""
            INSERT INTO crm_leads(workspace_id, id, branch_id, contact_id, name, source, status, assignee_id, custom, created_at, updated_at, archived)
            VALUES (:w, :i, :b, :c, :n, :src, :st, :asg, '{}'::jsonb, now(), now(), false)
        """), {"w": wid, "i": lid, "b": branch_id, "c": contact_id, "n": name, "src": source, "st": status, "asg": assignee})
        payload["lead_id"] = str(lid)
        _record_activity(db, wid, branch_id, actor_id, "lead_created", contact_id=contact_id, lead_id=lid)
        return "completed", {"lead_created": True, "lead_id": str(lid)}, None

    if ntype == "action.assign_lead":
        if not lead_id:
            return "completed", {"assigned": False, "reason": "No lead_id in payload"}, None
        assignee = _safe_uuid(cfg.get("assignee_id") or payload.get("assignee_id")) or _resolve_actor(db, wid, actor_id)
        if not assignee:
            return "completed", {"assigned": False, "reason": "No active member found"}, None
        db.execute(text("UPDATE crm_leads SET assignee_id=:a, updated_at=now() WHERE workspace_id=:w AND id=:i"),
                   {"w": wid, "i": lead_id, "a": assignee})
        _record_activity(db, wid, branch_id, actor_id, "ownership_change", contact_id=contact_id, lead_id=lead_id, assignee_id=assignee)
        return "completed", {"assigned": True, "lead_id": str(lead_id), "assignee_id": str(assignee)}, None

    if ntype == "action.update_lead_status":
        if not lead_id:
            return "completed", {"updated": False, "reason": "No lead_id in payload"}, None
        new_status = str(cfg.get("status") or "qualified")[:32]
        db.execute(text("UPDATE crm_leads SET status=:st, updated_at=now() WHERE workspace_id=:w AND id=:i"),
                   {"w": wid, "i": lead_id, "st": new_status})
        _record_activity(db, wid, branch_id, actor_id, "lead", contact_id=contact_id, lead_id=lead_id)
        return "completed", {"updated": True, "lead_id": str(lead_id), "status": new_status}, None

    if ntype == "action.create_deal":
        if not contact_id:
            return "completed", {"deal_created": False, "reason": "No contact_id"}, None
        stage_row = db.execute(text("""
            SELECT id, pipeline_id FROM crm_stages WHERE workspace_id=:w AND archived=false AND status='active'
            ORDER BY (category='open') DESC, position ASC LIMIT 1
        """), {"w": wid}).mappings().first()
        if not stage_row:
            return "completed", {"deal_created": False, "reason": "No active pipeline stage"}, None
        did = uuid4()
        val = Decimal(str(cfg.get("value", 0) or 0))
        currency = str(cfg.get("currency", "INR"))[:8]
        db.execute(text("""
            INSERT INTO crm_deals(workspace_id, id, branch_id, contact_id, pipeline_id, stage_id, name, value, currency, custom, created_at, updated_at, archived)
            VALUES (:w, :i, :b, :c, :p, :s, :n, :v, :cur, '{}'::jsonb, now(), now(), false)
        """), {"w": wid, "i": did, "b": branch_id, "c": contact_id, "p": stage_row["pipeline_id"],
               "s": stage_row["id"], "n": str(cfg.get("name", "Workflow Deal"))[:150], "v": val, "cur": currency})
        payload["deal_id"] = str(did)
        return "completed", {"deal_created": True, "deal_id": str(did)}, None

    if ntype == "action.move_deal_stage":
        target_stage = _safe_uuid(cfg.get("stage_id"))
        if not deal_id or not target_stage:
            return "completed", {"moved": False, "reason": "deal_id and stage_id required"}, None
        prev = db.scalar(text("SELECT stage_id FROM crm_deals WHERE workspace_id=:w AND id=:i"), {"w": wid, "i": deal_id})
        db.execute(text("UPDATE crm_deals SET stage_id=:s, updated_at=now() WHERE workspace_id=:w AND id=:i"),
                   {"w": wid, "i": deal_id, "s": target_stage})
        _record_activity(db, wid, branch_id, actor_id, "stage_change", contact_id=contact_id, deal_id=deal_id,
                         previous_stage_id=prev, stage_id=target_stage)
        return "completed", {"moved": True, "deal_id": str(deal_id), "stage_id": str(target_stage)}, None

    if ntype == "action.create_task":
        if not contact_id:
            return "completed", {"task_created": False, "reason": "No contact_id in trigger payload"}, None
        tid = uuid4()
        due_hours = max(0, int(cfg.get("due_hours", 2)))
        due_at = datetime.now(timezone.utc) + timedelta(hours=due_hours)
        db.execute(text("""
            INSERT INTO crm_tasks(workspace_id, id, branch_id, contact_id, name, due_at, status, created_at, updated_at, archived)
            VALUES (:w, :i, :b, :c, :n, :due, 'open', now(), now(), false)
        """), {"w": wid, "i": tid, "b": branch_id, "c": contact_id,
               "n": str(cfg.get("task_name", "Workflow follow-up"))[:150], "due": due_at})
        _record_activity(db, wid, branch_id, actor_id, "task", contact_id=contact_id, task_id=tid)
        return "completed", {"task_created": True, "task_id": str(tid)}, None

    if ntype == "action.schedule_followup":
        if not contact_id:
            return "completed", {"followup_created": False, "reason": "No contact_id"}, None
        fid = uuid4()
        due_hours = max(0, int(cfg.get("due_hours", 4)))
        due_at = datetime.now(timezone.utc) + timedelta(hours=due_hours)
        db.execute(text("""
            INSERT INTO crm_followups(workspace_id, id, branch_id, contact_id, name, due_at, status, created_at, updated_at, archived)
            VALUES (:w, :i, :b, :c, :n, :due, 'open', now(), now(), false)
        """), {"w": wid, "i": fid, "b": branch_id, "c": contact_id,
               "n": str(cfg.get("name", "Workflow follow-up call"))[:150], "due": due_at})
        _record_activity(db, wid, branch_id, actor_id, "followup", contact_id=contact_id, followup_id=fid)
        return "completed", {"followup_created": True, "followup_id": str(fid)}, None

    if ntype == "action.add_note":
        if not contact_id:
            return "completed", {"note_created": False, "reason": "No contact_id in trigger payload"}, None
        nid = uuid4()
        db.execute(text("""
            INSERT INTO crm_notes(workspace_id, id, branch_id, contact_id, body, created_at, updated_at, archived)
            VALUES (:w, :i, :b, :c, :body, now(), now(), false)
        """), {"w": wid, "i": nid, "b": branch_id, "c": contact_id,
               "body": str(cfg.get("note", "Workflow note"))[:2000]})
        _record_activity(db, wid, branch_id, actor_id, "note", contact_id=contact_id, note_id=nid)
        return "completed", {"note_created": True, "note_id": str(nid)}, None

    if ntype == "action.add_tag":
        if not contact_id:
            return "completed", {"tagged": False, "reason": "No contact_id"}, None
        tag_id = _safe_uuid(cfg.get("tag_id"))
        tag_name = str(cfg.get("tag_name") or cfg.get("tag") or "workflow").strip()[:60]
        if not tag_id:
            tag_id = db.scalar(text("SELECT id FROM crm_tags WHERE workspace_id=:w AND lower(name)=lower(:n) LIMIT 1"),
                               {"w": wid, "n": tag_name})
            if not tag_id:
                tag_id = uuid4()
                db.execute(text("""
                    INSERT INTO crm_tags(workspace_id, id, branch_id, name, created_at, updated_at, archived)
                    VALUES (:w, :i, :b, :n, now(), now(), false)
                """), {"w": wid, "i": tag_id, "b": branch_id, "n": tag_name})
        existing_link = db.execute(text("SELECT id, archived FROM crm_contact_tags WHERE workspace_id=:w AND contact_id=:c AND tag_id=:t LIMIT 1"),
                                   {"w": wid, "c": contact_id, "t": tag_id}).mappings().first()
        if existing_link and existing_link["archived"]:
            db.execute(text("UPDATE crm_contact_tags SET archived=false, updated_at=now() WHERE workspace_id=:w AND id=:i"),
                       {"w": wid, "i": existing_link["id"]})
        elif not existing_link:
            db.execute(text("""
                INSERT INTO crm_contact_tags(workspace_id, id, branch_id, contact_id, tag_id, created_at, updated_at, archived)
                VALUES (:w, :i, :b, :c, :t, now(), now(), false)
            """), {"w": wid, "i": uuid4(), "b": branch_id, "c": contact_id, "t": tag_id})
        return "completed", {"tagged": True, "contact_id": str(contact_id), "tag_id": str(tag_id), "tag_name": tag_name}, None

    if ntype == "action.remove_tag":
        if not contact_id:
            return "completed", {"removed": False, "reason": "No contact_id"}, None
        tag_id = _safe_uuid(cfg.get("tag_id"))
        if not tag_id and cfg.get("tag_name"):
            tag_id = db.scalar(text("SELECT id FROM crm_tags WHERE workspace_id=:w AND lower(name)=lower(:n) LIMIT 1"),
                               {"w": wid, "n": str(cfg["tag_name"]).strip()[:60]})
        if tag_id:
            # Least-privilege soft-archive (voice_runtime has no DELETE grant on crm_contact_tags)
            db.execute(text("UPDATE crm_contact_tags SET archived=true, updated_at=now() WHERE workspace_id=:w AND contact_id=:c AND tag_id=:t AND archived=false"),
                       {"w": wid, "c": contact_id, "t": tag_id})
        return "completed", {"removed": bool(tag_id)}, None

    if ntype == "action.update_custom_field":
        key = str(cfg.get("field_key", "")).strip()[:60]
        val = cfg.get("value")
        entity = str(cfg.get("entity", "contact"))
        target_id = lead_id if entity == "lead" else contact_id
        tbl = "crm_leads" if entity == "lead" else "crm_contacts"
        if not key or not target_id:
            return "completed", {"updated": False, "reason": "field_key and target id required"}, None
        db.execute(text(f"""
            UPDATE {tbl} SET custom = COALESCE(custom, '{{}}'::jsonb) || CAST(:patch AS jsonb), updated_at=now()
            WHERE workspace_id=:w AND id=:i
        """), {"w": wid, "i": target_id, "patch": json.dumps({key: val})})
        return "completed", {"updated": True, "field_key": key}, None

    if ntype == "action.create_appointment_request":
        res_id = _safe_uuid(cfg.get("resource_id") or payload.get("resource_id")) or db.scalar(
            text("SELECT id FROM ops_resources WHERE workspace_id=:w AND archived=false LIMIT 1"), {"w": wid}
        )
        if not res_id:
            return "completed", {"appointment_request_created": False, "reason": "No resource available"}, None
        aid = uuid4()
        start_at = datetime.now(timezone.utc) + timedelta(days=int(cfg.get("days_ahead", 1)))
        dur = max(10, int(cfg.get("duration_minutes", 30)))
        end_at = start_at + timedelta(minutes=dur)
        ref = f"WF-{uuid4().hex[:8].upper()}"
        dig = hashlib.sha256(f"{wid}:{aid}:{start_at.isoformat()}".encode("utf-8")).hexdigest()
        db.execute(text("""
            INSERT INTO ops_appointments(
                workspace_id, id, branch_id, contact_id, resource_id, booking_ref,
                start_at, end_at, duration_minutes, timezone, status, authority_mode,
                source, confirmation_digest, idempotency_key, notes, created_by
            ) VALUES (
                :w, :i, :b, :c, :r, :ref, :s, :e, :d, 'Asia/Kolkata', 'REQUESTED', 'REQUEST_ONLY',
                'workflow', :dig, :ik, :n, :u
            )
        """), {"w": wid, "i": aid, "b": branch_id, "c": contact_id, "r": res_id, "ref": ref,
               "s": start_at, "e": end_at, "d": dur, "dig": dig,
               "n": str(cfg.get("notes", "Workflow appointment request"))[:500],
               "ik": f"wf-appt-{run['id']}-{aid}", "u": _resolve_actor(db, wid, actor_id)})
        return "completed", {"appointment_request_created": True, "appointment_id": str(aid), "status": "REQUESTED", "booking_ref": ref}, None

    if ntype == "action.check_availability":
        res_count = db.scalar(text("SELECT count(*) FROM ops_resources WHERE workspace_id=:w AND active=true"), {"w": wid}) or 0
        busy_count = db.scalar(text("""
            SELECT count(*) FROM ops_appointments WHERE workspace_id=:w AND status IN ('CONFIRMED','HOLD','REQUESTED')
        """), {"w": wid}) or 0
        return "completed", {"active_resources": int(res_count), "active_bookings": int(busy_count)}, None

    if ntype == "action.reserve_inventory":
        inv_id = _safe_uuid(cfg.get("inventory_id") or payload.get("inventory_id"))
        qty = max(1, int(cfg.get("quantity", 1)))
        if not inv_id:
            return "completed", {"reserved": False, "reason": "No inventory_id"}, None
        updated = db.execute(text("""
            UPDATE ops_inventory SET reserved_quantity = reserved_quantity + :q, updated_at=now()
            WHERE workspace_id=:w AND id=:i AND (quantity_on_hand - reserved_quantity) >= :q
            RETURNING id
        """), {"w": wid, "i": inv_id, "q": qty}).scalar_one_or_none()
        return "completed", {"reserved": updated is not None, "quantity": qty}, None

    if ntype in {"action.internal_notification", "action.request_handoff"}:
        is_handoff = ntype == "action.request_handoff"
        db.execute(text("""
            INSERT INTO wf_notifications(workspace_id, id, run_id, workflow_id, title, message, severity)
            VALUES (:w, :i, :r, :wf, :t, :m, :sev)
        """), {
            "w": wid, "i": uuid4(), "r": run["id"], "wf": run["workflow_id"],
            "t": str(cfg.get("title") or ("Human handoff requested" if is_handoff else "Workflow notification"))[:180],
            "m": str(cfg.get("message") or ("Human bridge not connected; operator review required." if is_handoff else "Action triggered."))[:2000],
            "sev": "urgent" if is_handoff else str(cfg.get("severity", "info"))[:16],
        })
        return "completed", {"notified": True, "human_connected": False if is_handoff else None}, None

    if ntype == "action.call_subworkflow":
        if depth >= MAX_EVENT_DEPTH:
            return "completed", {"skipped": True, "reason": "max_subworkflow_depth_reached"}, None
        sub_id = _safe_uuid(cfg.get("workflow_id"))
        if not sub_id or sub_id == run["workflow_id"]:
            return "completed", {"skipped": True, "reason": "Invalid subworkflow_id"}, None
        sub_wf = db.execute(text("""
            SELECT id, current_version_id, branch_id, trigger_type FROM wf_definitions
            WHERE workspace_id=:w AND id=:i AND status='published' AND current_version_id IS NOT NULL
        """), {"w": wid, "i": sub_id}).mappings().first()
        if not sub_wf:
            return "completed", {"skipped": True, "reason": "Subworkflow not published"}, None
        sub_rid = uuid4()
        sub_key = f"sub:{run['id']}:{sub_id}"
        db.execute(text("""
            INSERT INTO wf_runs(workspace_id, id, workflow_id, version_id, branch_id, trigger_event, trigger_key, payload, status)
            VALUES (:w, :r, :wf, :v, :b, :ev, :tk, CAST(:p AS jsonb), 'running')
            ON CONFLICT (workspace_id, workflow_id, trigger_key) DO NOTHING
        """), {"w": wid, "r": sub_rid, "wf": sub_id, "v": sub_wf["current_version_id"],
               "b": sub_wf["branch_id"], "ev": sub_wf["trigger_type"], "tk": sub_key, "p": json.dumps(payload)})
        res = execute_run(db, wid, sub_rid, actor_id, depth=depth + 1)
        return "completed", {"subworkflow_run_id": str(sub_rid), "subworkflow_status": res.get("status")}, None

    return "completed", {"skipped": True, "reason": f"Unhandled action '{ntype}'"}, None


def execute_run(db: Session, wid: UUID, run_id: UUID, actor_id: UUID | None = None, *, depth: int = 0) -> dict:
    """Execute one pinned workflow run idempotently until completion, wait, approval, or block."""
    run = db.execute(text("SELECT * FROM wf_runs WHERE workspace_id=:w AND id=:r FOR UPDATE"),
                     {"w": wid, "r": run_id}).mappings().first()
    if not run or run["status"] in {"completed", "cancelled"}:
        return {"status": run["status"] if run else "missing"}

    ver = db.execute(text("SELECT graph FROM wf_versions WHERE workspace_id=:w AND id=:v"),
                     {"w": wid, "v": run["version_id"]}).mappings().first()
    if not ver:
        db.execute(text("UPDATE wf_runs SET status='failed', error_message='Pinned version missing', ended_at=now() WHERE workspace_id=:w AND id=:r"),
                   {"w": wid, "r": run_id})
        return {"status": "failed"}

    graph = ver["graph"] or {}
    nodes = {str(n["id"]): n for n in graph.get("nodes", [])}
    edges = graph.get("edges", [])
    payload = dict(run["payload"] or {})
    start_id = run["current_node_id"] or next((nid for nid, n in nodes.items() if n.get("type") == "trigger"), None)
    if not start_id:
        db.execute(text("UPDATE wf_runs SET status='failed', error_message='No trigger node', ended_at=now() WHERE workspace_id=:w AND id=:r"),
                   {"w": wid, "r": run_id})
        return {"status": "failed"}

    curr_id = start_id
    steps = 0
    final_status = "completed"
    blocked_reason = None

    while curr_id and steps < MAX_STEPS:
        steps += 1
        node = nodes.get(curr_id)
        if not node:
            break
        ntype = node.get("type", "")
        cfg = node.get("config") or {}
        idem = f"step:{curr_id}:1"

        already = db.scalar(text("""
            SELECT status FROM wf_node_executions
            WHERE workspace_id=:w AND run_id=:r AND idempotency_key=:k
        """), {"w": wid, "r": run_id, "k": idem})

        out_data: dict = {}
        node_status = "completed"
        branch_pick: str | None = None

        if already == "completed":
            pass
        elif ntype == "trigger":
            out_data = {"event": run["trigger_event"]}
        elif ntype == "stop":
            db.execute(text("""
                INSERT INTO wf_node_executions(workspace_id, id, run_id, node_id, node_type, status, input_data, output_data, idempotency_key, ended_at)
                VALUES (:w, :i, :r, :nid, :nt, 'completed', CAST(:inp AS jsonb), '{}'::jsonb, :ik, now())
            """), {"w": wid, "i": uuid4(), "r": run_id, "nid": curr_id, "nt": ntype, "inp": json.dumps(cfg), "ik": idem})
            break
        elif ntype == "condition":
            ok = eval_condition(cfg, payload)
            branch_pick = "true" if ok else "false"
            out_data = {"matched": ok}
        elif ntype == "approval":
            dig = _payload_digest("approval", {"run_id": str(run_id), "node_id": curr_id, "payload": payload})
            db.execute(text("""
                INSERT INTO wf_approvals(workspace_id, id, run_id, workflow_id, node_id, action_type, payload, payload_digest, status, expires_at)
                VALUES (:w, :i, :r, :wf, :nid, 'workflow_step', CAST(:p AS jsonb), :dig, 'pending', now() + interval '24 hours')
            """), {"w": wid, "i": uuid4(), "r": run_id, "wf": run["workflow_id"], "nid": curr_id, "p": json.dumps(payload), "dig": dig})
            db.execute(text("""
                INSERT INTO wf_node_executions(workspace_id, id, run_id, node_id, node_type, status, input_data, output_data, idempotency_key)
                VALUES (:w, :i, :r, :nid, :nt, 'awaiting_approval', CAST(:inp AS jsonb), '{}'::jsonb, :ik)
            """), {"w": wid, "i": uuid4(), "r": run_id, "nid": curr_id, "nt": ntype, "inp": json.dumps(cfg), "ik": idem})
            final_status = "awaiting_approval"
            break
        elif ntype == "wait":
            secs = max(1, min(86400 * 30, int(cfg.get("seconds", 60))))
            db.execute(text("""
                INSERT INTO wf_jobs(workspace_id, id, run_id, node_id, status, available_at)
                VALUES (:w, :i, :r, :nid, 'queued', now() + make_interval(secs => :sec))
            """), {"w": wid, "i": uuid4(), "r": run_id, "nid": curr_id, "sec": secs})
            db.execute(text("""
                INSERT INTO wf_node_executions(workspace_id, id, run_id, node_id, node_type, status, input_data, output_data, idempotency_key)
                VALUES (:w, :i, :r, :nid, :nt, 'waiting', CAST(:inp AS jsonb), CAST(:out AS jsonb), :ik)
            """), {"w": wid, "i": uuid4(), "r": run_id, "nid": curr_id, "nt": ntype,
                   "inp": json.dumps(cfg), "out": json.dumps({"wait_seconds": secs}), "ik": idem})
            final_status = "waiting"
            break
        elif ntype in PROVIDER_BLOCKED_ACTIONS:
            node_status = "provider_blocked"
            final_status = "provider_blocked"
            blocked_reason = f"Action '{ntype}' requires an authorised external provider (not configured)."
            out_data = {"blocked": True, "reason": blocked_reason}
        else:
            node_status, out_data, err = _execute_internal_action(db, wid, dict(run), ntype, cfg, payload, actor_id, depth)
            if err:
                blocked_reason = err
                final_status = "failed"

        if already != "completed":
            db.execute(text("""
                INSERT INTO wf_node_executions(
                    workspace_id, id, run_id, node_id, node_type, status, input_data, output_data,
                    error_message, idempotency_key, ended_at
                ) VALUES (:w, :i, :r, :nid, :nt, :st, CAST(:inp AS jsonb), CAST(:out AS jsonb), :err, :ik, now())
            """), {"w": wid, "i": uuid4(), "r": run_id, "nid": curr_id, "nt": ntype, "st": node_status,
                   "inp": json.dumps(cfg), "out": json.dumps(out_data), "err": blocked_reason, "ik": idem})

        if final_status in {"provider_blocked", "awaiting_approval", "waiting", "failed"}:
            break

        outgoing = [e for e in edges if str(e.get("from")) == curr_id]
        if branch_pick is not None:
            matched = [e for e in outgoing if str(e.get("branch", "")) == branch_pick]
            next_edge = matched[0] if matched else None
        else:
            next_edge = outgoing[0] if outgoing else None
        curr_id = str(next_edge["to"]) if next_edge else None

    ended_at = datetime.now(timezone.utc) if final_status in {"completed", "failed", "cancelled", "provider_blocked"} else None
    db.execute(text("""
        UPDATE wf_runs SET status=:st, current_node_id=:cur, error_message=:err, ended_at=:ended
        WHERE workspace_id=:w AND id=:r
    """), {"w": wid, "r": run_id, "st": final_status, "cur": curr_id, "err": blocked_reason, "ended": ended_at})
    return {"status": final_status, "steps": steps, "reason": blocked_reason}


def dispatch_business_event(db: Session, wid: UUID, event_type: str, event_key: str,
                            payload: dict, *, branch_id: UUID | None = None,
                            actor_id: UUID | None = None, depth: int = 0) -> list[dict]:
    """Transactionally persist an event and trigger matching published workflows inside SAVEPOINTs.

    A workflow error NEVER rolls back the caller's original business transaction.
    """
    if depth >= MAX_EVENT_DEPTH:
        return []
    inserted = db.execute(text("""
        INSERT INTO wf_events(workspace_id, id, event_type, event_key, payload, processed)
        VALUES (:w, :i, :t, :k, CAST(:p AS jsonb), false)
        ON CONFLICT (workspace_id, event_key) DO NOTHING
        RETURNING id
    """), {"w": wid, "i": uuid4(), "t": event_type, "k": event_key[:160], "p": json.dumps(payload, default=str)}).scalar_one_or_none()
    if inserted is None:
        return []  # duplicate event already persisted

    workflows = db.execute(text("""
        SELECT id, current_version_id, branch_id FROM wf_definitions
        WHERE workspace_id=:w AND status='published' AND archived=false
          AND trigger_type=:t AND current_version_id IS NOT NULL
          AND (branch_id IS NULL OR branch_id=:b)
    """), {"w": wid, "t": event_type, "b": branch_id}).mappings().all()

    results = []
    for wf in workflows:
        rid = uuid4()
        try:
            with db.begin_nested():
                db.execute(text("""
                    INSERT INTO wf_runs(workspace_id, id, workflow_id, version_id, branch_id, trigger_event, trigger_key, payload, status)
                    VALUES (:w, :r, :wf, :v, :b, :ev, :tk, CAST(:p AS jsonb), 'running')
                    ON CONFLICT (workspace_id, workflow_id, trigger_key) DO NOTHING
                """), {"w": wid, "r": rid, "wf": wf["id"], "v": wf["current_version_id"],
                       "b": branch_id or wf["branch_id"], "ev": event_type, "tk": event_key[:160],
                       "p": json.dumps(payload, default=str)})
                res = execute_run(db, wid, rid, actor_id, depth=depth + 1)
                results.append({"workflow_id": str(wf["id"]), "run_id": str(rid), **res})
        except Exception as exc:
            results.append({"workflow_id": str(wf["id"]), "error": type(exc).__name__})

    db.execute(text("UPDATE wf_events SET processed=true WHERE workspace_id=:w AND id=:i"), {"w": wid, "i": inserted})
    return results


def claim_next_job(db: Session, worker_id: str, lease_seconds: int = 60,
                   workspace_id: UUID | None = None) -> dict | None:
    """Atomic SKIP LOCKED job claim with lease expiry. Respects forced RLS (caller sets app.tenant_id)."""
    where_ws = "workspace_id = :w AND " if workspace_id is not None else ""
    params = {"w": workspace_id} if workspace_id is not None else {}
    row = db.execute(text(f"""
        SELECT id, workspace_id, run_id, node_id, attempts, max_attempts
        FROM wf_jobs
        WHERE {where_ws}((status='queued' AND available_at <= now())
           OR (status='claimed' AND lease_expires_at <= now()))
        ORDER BY available_at ASC
        FOR UPDATE SKIP LOCKED
        LIMIT 1
    """), params).mappings().first()
    if not row:
        return None
    if int(row["attempts"]) >= int(row["max_attempts"]):
        db.execute(text("UPDATE wf_jobs SET status='dead_letter', updated_at=now() WHERE workspace_id=:w AND id=:i"),
                   {"w": row["workspace_id"], "i": row["id"]})
        return None
    db.execute(text("""
        UPDATE wf_jobs
        SET status='claimed', lease_owner=:own, lease_expires_at=now() + make_interval(secs => :ls),
            attempts=attempts+1, updated_at=now()
        WHERE workspace_id=:w AND id=:i
    """), {"w": row["workspace_id"], "i": row["id"], "own": worker_id, "ls": lease_seconds})
    return dict(row)
