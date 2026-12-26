"""Phase 18 — Workflow CRUD, Validation, Publishing, Execution, Approvals, Monitoring & Templates APIs."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import text

from server.identity import DB, protect_write
from server.workflow_engine import ALLOWED_NODE_TYPES, execute_run, validate_graph
from server.workspaces import Authorized, audit, read_branch

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES_PATH = ROOT / "config" / "workflow_templates.json"

templates_router = APIRouter(prefix="/api/v1/workflows")
router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}/workflows", dependencies=[Depends(protect_write)])


def load_wf_templates() -> list[dict]:
    return json.loads(TEMPLATES_PATH.read_text(encoding="utf-8")).get("templates", [])


class WorkflowInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=150)
    description: str = Field(default="", max_length=1000)
    trigger_type: str = Field(default="manual", max_length=60)
    branch_id: UUID | None = None
    graph: dict = Field(default_factory=lambda: {"nodes": [], "edges": []})


class TriggerInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event_key: str = Field(min_length=4, max_length=160)
    payload: dict = Field(default_factory=dict)


class ApprovalDecisionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approved: StrictBool
    reason: str = Field(default="", max_length=500)


@templates_router.get("/templates")
def list_templates():
    from server.workflow_engine import PROVIDER_BLOCKED_ACTIONS
    enriched = []
    for t in load_wf_templates():
        types = sorted({n.get("type", "") for n in (t.get("graph") or {}).get("nodes", [])})
        blocked = [tp for tp in types if tp in PROVIDER_BLOCKED_ACTIONS]
        enriched.append({
            **t,
            "required_permissions": ["agents.manage", "crm.write"] if any(tp.startswith("action.") for tp in types) else ["agents.manage"],
            "provider_blocked_actions": blocked,
            "requires_external_provider": bool(blocked),
        })
    return {"templates": enriched, "node_types": sorted(ALLOWED_NODE_TYPES)}


@router.get("")
def list_workflows(access: Authorized, db: DB, archived: bool = False):
    access.require("workspace.read")
    rows = db.execute(text("""
        SELECT id, name, description, status, trigger_type, draft_revision, published_version,
               current_version_id, branch_id, archived, updated_at
        FROM wf_definitions WHERE workspace_id=:w AND archived=:a ORDER BY updated_at DESC
    """), {"w": access.workspace.id, "a": archived}).mappings().all()
    return {"items": [dict(r, id=str(r["id"]), current_version_id=str(r["current_version_id"]) if r["current_version_id"] else None,
                           branch_id=str(r["branch_id"]) if r["branch_id"] else None) for r in rows]}


@router.post("", status_code=201)
def create_workflow(body: WorkflowInput, access: Authorized, db: DB):
    access.require("agents.manage")
    if body.branch_id:
        read_branch(db, access, body.branch_id)
    errors = validate_graph(body.graph) if body.graph.get("nodes") else []
    wid = access.workspace.id
    wf_id = uuid4()
    db.execute(text("""
        INSERT INTO wf_definitions(workspace_id, id, branch_id, name, description, status, trigger_type, draft_graph, created_by)
        VALUES (:w, :i, :b, :n, :d, 'draft', :t, CAST(:g AS jsonb), :u)
    """), {"w": wid, "i": wf_id, "b": body.branch_id, "n": body.name, "d": body.description,
           "t": body.trigger_type, "g": json.dumps(body.graph), "u": access.membership.user_id})
    audit(db, access, "workflow.created", target_id=wf_id, branch_id=body.branch_id)
    return {"id": str(wf_id), "name": body.name, "status": "draft", "validation_errors": errors}


@router.get("/{workflow_id}")
def get_workflow(workflow_id: UUID, access: Authorized, db: DB):
    access.require("workspace.read")
    r = db.execute(text("SELECT * FROM wf_definitions WHERE workspace_id=:w AND id=:i"),
                   {"w": access.workspace.id, "i": workflow_id}).mappings().first()
    if not r:
        raise HTTPException(404, "Workflow not found.")
    return {
        **dict(r), "id": str(r["id"]), "workspace_id": str(r["workspace_id"]),
        "current_version_id": str(r["current_version_id"]) if r["current_version_id"] else None,
        "branch_id": str(r["branch_id"]) if r["branch_id"] else None,
        "validation_errors": validate_graph(r["draft_graph"] or {}),
    }


@router.patch("/{workflow_id}")
def update_workflow(workflow_id: UUID, body: WorkflowInput, access: Authorized, db: DB):
    access.require("agents.manage")
    wid = access.workspace.id
    r = db.execute(text("SELECT id FROM wf_definitions WHERE workspace_id=:w AND id=:i FOR UPDATE"),
                   {"w": wid, "i": workflow_id}).mappings().first()
    if not r:
        raise HTTPException(404, "Workflow not found.")
    errors = validate_graph(body.graph) if body.graph.get("nodes") else []
    db.execute(text("""
        UPDATE wf_definitions
        SET name=:n, description=:d, trigger_type=:t, draft_graph=CAST(:g AS jsonb),
            draft_revision=draft_revision+1, updated_at=now()
        WHERE workspace_id=:w AND id=:i
    """), {"w": wid, "i": workflow_id, "n": body.name, "d": body.description,
           "t": body.trigger_type, "g": json.dumps(body.graph)})
    return {"id": str(workflow_id), "saved": True, "validation_errors": errors}


@router.post("/{workflow_id}/publish")
def publish_workflow(workflow_id: UUID, access: Authorized, db: DB):
    access.require("agents.manage")
    wid = access.workspace.id
    wf = db.execute(text("SELECT * FROM wf_definitions WHERE workspace_id=:w AND id=:i FOR UPDATE"),
                    {"w": wid, "i": workflow_id}).mappings().first()
    if not wf:
        raise HTTPException(404, "Workflow not found.")
    errors = validate_graph(wf["draft_graph"] or {})
    if errors:
        raise HTTPException(422, "Workflow validation failed: " + "; ".join(errors))
    next_ver = int(wf["published_version"] or 0) + 1
    vid = uuid4()
    db.execute(text("""
        INSERT INTO wf_versions(workspace_id, id, workflow_id, version, trigger_type, graph, created_by)
        VALUES (:w, :v, :wf, :ver, :t, CAST(:g AS jsonb), :u)
    """), {"w": wid, "v": vid, "wf": workflow_id, "ver": next_ver, "t": wf["trigger_type"],
           "g": json.dumps(wf["draft_graph"]), "u": access.membership.user_id})
    db.execute(text("""
        UPDATE wf_definitions SET status='published', current_version_id=:v, published_version=:ver, updated_at=now()
        WHERE workspace_id=:w AND id=:wf
    """), {"w": wid, "wf": workflow_id, "v": vid, "ver": next_ver})
    audit(db, access, "workflow.published", target_id=workflow_id, role=f"v{next_ver}")
    return {"id": str(workflow_id), "version_id": str(vid), "version": next_ver, "status": "published"}


@router.post("/{workflow_id}/pause")
def pause_workflow(workflow_id: UUID, access: Authorized, db: DB):
    access.require("agents.manage")
    db.execute(text("UPDATE wf_definitions SET status='paused', updated_at=now() WHERE workspace_id=:w AND id=:i"),
               {"w": access.workspace.id, "i": workflow_id})
    return {"status": "paused"}


@router.post("/{workflow_id}/resume")
def resume_workflow(workflow_id: UUID, access: Authorized, db: DB):
    access.require("agents.manage")
    wf = db.execute(text("SELECT current_version_id FROM wf_definitions WHERE workspace_id=:w AND id=:i"),
                    {"w": access.workspace.id, "i": workflow_id}).mappings().first()
    if not wf or not wf["current_version_id"]:
        raise HTTPException(409, "Publish workflow before resuming.")
    db.execute(text("UPDATE wf_definitions SET status='published', updated_at=now() WHERE workspace_id=:w AND id=:i"),
               {"w": access.workspace.id, "i": workflow_id})
    return {"status": "published"}


@router.post("/{workflow_id}/trigger", status_code=202)
def trigger_workflow(workflow_id: UUID, body: TriggerInput, access: Authorized, db: DB):
    access.require("agents.manage")
    wid = access.workspace.id
    wf = db.execute(text("SELECT * FROM wf_definitions WHERE workspace_id=:w AND id=:i"),
                    {"w": wid, "i": workflow_id}).mappings().first()
    if not wf:
        raise HTTPException(404, "Workflow not found.")
    if wf["status"] != "published" or not wf["current_version_id"]:
        raise HTTPException(409, f"Workflow is '{wf['status']}' and cannot execute.")
    dup = db.execute(text("""
        SELECT id, status FROM wf_runs WHERE workspace_id=:w AND workflow_id=:wf AND trigger_key=:tk
    """), {"w": wid, "wf": workflow_id, "tk": body.event_key}).mappings().first()
    if dup:
        return {"duplicate": True, "run_id": str(dup["id"]), "status": dup["status"]}
    rid = uuid4()
    db.execute(text("""
        INSERT INTO wf_runs(workspace_id, id, workflow_id, version_id, branch_id, trigger_event, trigger_key, payload, status)
        VALUES (:w, :r, :wf, :v, :b, :ev, :tk, CAST(:p AS jsonb), 'running')
    """), {"w": wid, "r": rid, "wf": workflow_id, "v": wf["current_version_id"], "b": wf["branch_id"],
           "ev": wf["trigger_type"], "tk": body.event_key, "p": json.dumps(body.payload)})
    result = execute_run(db, wid, rid, access.membership.user_id)
    return {"duplicate": False, "run_id": str(rid), **result}


@router.get("/{workflow_id}/versions")
def list_versions(workflow_id: UUID, access: Authorized, db: DB):
    access.require("workspace.read")
    rows = db.execute(text("""
        SELECT id, version, trigger_type, graph, created_by, created_at
        FROM wf_versions WHERE workspace_id=:w AND workflow_id=:wf ORDER BY version DESC
    """), {"w": access.workspace.id, "wf": workflow_id}).mappings().all()
    return {"items": [dict(r, id=str(r["id"]), created_by=str(r["created_by"])) for r in rows]}


@router.post("/{workflow_id}/versions/{version_id}/rollback")
def rollback_version(workflow_id: UUID, version_id: UUID, access: Authorized, db: DB):
    access.require("agents.manage")
    wid = access.workspace.id
    ver = db.execute(text("SELECT id, version, graph FROM wf_versions WHERE workspace_id=:w AND workflow_id=:wf AND id=:v"),
                     {"w": wid, "wf": workflow_id, "v": version_id}).mappings().first()
    if not ver:
        raise HTTPException(404, "Workflow version not found.")
    db.execute(text("""
        UPDATE wf_definitions
        SET draft_graph=CAST(:g AS jsonb), current_version_id=:v, published_version=:ver,
            draft_revision=draft_revision+1, status='published', updated_at=now()
        WHERE workspace_id=:w AND id=:wf
    """), {"w": wid, "wf": workflow_id, "v": version_id, "ver": ver["version"], "g": json.dumps(ver["graph"])})
    audit(db, access, "workflow.rolled_back", target_id=workflow_id, role=f"v{ver['version']}")
    return {"id": str(workflow_id), "rolled_back_to_version": ver["version"], "version_id": str(version_id)}


@router.get("/notifications/recent")
def list_notifications(access: Authorized, db: DB):
    access.require("workspace.read")
    rows = db.execute(text("""
        SELECT id, run_id, workflow_id, title, message, severity, read_at, created_at
        FROM wf_notifications WHERE workspace_id=:w ORDER BY created_at DESC LIMIT 50
    """), {"w": access.workspace.id}).mappings().all()
    return {"items": [dict(r, id=str(r["id"]), run_id=str(r["run_id"]) if r["run_id"] else None,
                           workflow_id=str(r["workflow_id"]) if r["workflow_id"] else None) for r in rows]}


@router.get("/{workflow_id}/runs")
def list_runs(workflow_id: UUID, access: Authorized, db: DB):
    access.require("workspace.read")
    rows = db.execute(text("""
        SELECT id, trigger_event, trigger_key, status, error_message, started_at, ended_at
        FROM wf_runs WHERE workspace_id=:w AND workflow_id=:wf ORDER BY started_at DESC LIMIT 100
    """), {"w": access.workspace.id, "wf": workflow_id}).mappings().all()
    return {"items": [dict(r, id=str(r["id"])) for r in rows]}


@router.get("/runs/{run_id}/timeline")
def run_timeline(run_id: UUID, access: Authorized, db: DB):
    access.require("workspace.read")
    rows = db.execute(text("""
        SELECT id, node_id, node_type, status, attempt, output_data, error_message, started_at, ended_at
        FROM wf_node_executions WHERE workspace_id=:w AND run_id=:r ORDER BY started_at ASC
    """), {"w": access.workspace.id, "r": run_id}).mappings().all()
    return {"items": [dict(r, id=str(r["id"])) for r in rows]}


@router.get("/approvals/pending")
def list_approvals(access: Authorized, db: DB):
    access.require("agents.manage")
    rows = db.execute(text("""
        SELECT id, run_id, workflow_id, node_id, action_type, payload, status, expires_at, created_at
        FROM wf_approvals WHERE workspace_id=:w AND status='pending' ORDER BY created_at ASC
    """), {"w": access.workspace.id}).mappings().all()
    return {"items": [dict(r, id=str(r["id"]), run_id=str(r["run_id"]), workflow_id=str(r["workflow_id"])) for r in rows]}


@router.post("/approvals/{approval_id}/decide")
def decide_approval(approval_id: UUID, body: ApprovalDecisionInput, access: Authorized, db: DB):
    access.require("agents.manage")
    wid = access.workspace.id
    ap = db.execute(text("SELECT * FROM wf_approvals WHERE workspace_id=:w AND id=:i FOR UPDATE"),
                    {"w": wid, "i": approval_id}).mappings().first()
    if not ap or ap["status"] != "pending":
        raise HTTPException(409, "Approval is not pending.")
    decision = "approved" if body.approved else "rejected"
    db.execute(text("""
        UPDATE wf_approvals SET status=:st, decided_by=:u, decided_at=now(), decision_reason=:r
        WHERE workspace_id=:w AND id=:i
    """), {"w": wid, "i": approval_id, "st": decision, "u": access.membership.user_id, "r": body.reason})
    if not body.approved:
        db.execute(text("UPDATE wf_runs SET status='cancelled', ended_at=now() WHERE workspace_id=:w AND id=:r"),
                   {"w": wid, "r": ap["run_id"]})
        return {"status": "rejected"}
    # Mark approval node completed and resume pinned run from next edge
    db.execute(text("""
        UPDATE wf_node_executions SET status='completed', ended_at=now()
        WHERE workspace_id=:w AND run_id=:r AND node_id=:n AND status='awaiting_approval'
    """), {"w": wid, "r": ap["run_id"], "n": ap["node_id"]})
    run_res = execute_run(db, wid, ap["run_id"], access.membership.user_id)
    return {"status": "approved", **run_res}
