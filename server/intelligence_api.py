"""Phase 23 — AI Conversation Intelligence, Lead Scoring, Knowledge Gaps, Recommendations & A/B Experiments APIs."""

from __future__ import annotations

import json
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import text

from server.identity import DB, protect_write
from server.intelligence_engine import DEFAULT_SCORING_WEIGHTS, analyze_transcript, assign_experiment_variant, score_lead
from server.workspaces import Authorized, audit

router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}/intelligence", dependencies=[Depends(protect_write)])


class AnalyzeInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_kind: Literal["conversation", "call", "synthetic"] = "conversation"
    source_ref: str = Field(min_length=1, max_length=120)
    employee_id: UUID | None = None
    employee_version_id: UUID | None = None
    turns: list[dict] = Field(default_factory=list, max_length=200)
    tool_events: list[dict] = Field(default_factory=list, max_length=100)
    has_committed_booking: StrictBool = False
    has_task: StrictBool = False
    has_followup: StrictBool = False
    requested_language: str | None = None


class ReviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    human_review_status: Literal["approved", "corrected", "flagged"]
    reviewer_notes: str = Field(default="", max_length=2000)


class LeadScoreInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    signals: dict = Field(default_factory=dict)
    weights: dict | None = None


class KnowledgeGapInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    topic: str = Field(min_length=1, max_length=180)
    sample_question: str = Field(min_length=1, max_length=1000)


class RecommendationInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    employee_id: UUID | None = None
    category: str = Field(default="prompt", max_length=40)
    priority: Literal["critical", "high", "medium", "low"] = "medium"
    title: str = Field(min_length=1, max_length=180)
    proposed_change: str = Field(min_length=1, max_length=2000)
    evidence: dict = Field(default_factory=dict)


class RecommendationDecisionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["accepted_draft", "rejected", "archived"]
    reviewer_notes: str = Field(default="", max_length=1000)


class ExperimentInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=150)
    employee_id: UUID
    baseline_version_id: UUID
    candidate_version_id: UUID
    traffic_pct: int = Field(default=50, ge=1, le=99)
    primary_metric: str = Field(default="completion_rate", max_length=60)
    min_sample_size: int = Field(default=50, ge=5, le=100000)


class AssignInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    subject_key: str = Field(min_length=1, max_length=160)


@router.post("/analyze", status_code=201)
def run_analysis(body: AnalyzeInput, access: Authorized, db: DB):
    access.require("agents.manage")
    wid = access.workspace.id
    res = analyze_transcript(
        body.turns,
        tool_events=body.tool_events,
        has_committed_booking=body.has_committed_booking,
        has_task=body.has_task,
        has_followup=body.has_followup,
        requested_language=body.requested_language,
    )
    existing = db.execute(text("""
        SELECT id FROM intel_analyses
        WHERE workspace_id=:w AND source_kind=:sk AND source_ref=:sr AND analysis_version='1.0'
    """), {"w": wid, "sk": body.source_kind, "sr": body.source_ref}).mappings().first()
    if existing:
        return {"duplicate": True, "id": str(existing["id"]), **res}
    aid = uuid4()
    db.execute(text("""
        INSERT INTO intel_analyses(
            workspace_id, id, source_kind, source_ref, employee_id, employee_version_id,
            analysis_method, analysis_version, summary, intents, sentiment, quality_score,
            quality_breakdown, mistakes, grounding, missed_opportunities, language_audit
        ) VALUES (
            :w, :i, :sk, :sr, :emp, :ev,
            :am, :av, CAST(:sum AS jsonb), CAST(:int AS jsonb), :sent, :qs,
            CAST(:qb AS jsonb), CAST(:mis AS jsonb), CAST(:gr AS jsonb), CAST(:mo AS jsonb), CAST(:la AS jsonb)
        )
    """), {
        "w": wid, "i": aid, "sk": body.source_kind, "sr": body.source_ref,
        "emp": body.employee_id, "ev": body.employee_version_id,
        "am": res["analysis_method"], "av": res["analysis_version"],
        "sum": json.dumps(res["summary"]), "int": json.dumps(res["intents"]),
        "sent": res["sentiment"], "qs": res["quality_score"],
        "qb": json.dumps(res["quality_breakdown"]), "mis": json.dumps(res["mistakes"]),
        "gr": json.dumps(res["grounding"]), "mo": json.dumps(res["missed_opportunities"]),
        "la": json.dumps(res["language_audit"]),
    })
    return {"duplicate": False, "id": str(aid), **res}


@router.get("/analyses")
def list_analyses(access: Authorized, db: DB):
    access.require("workspace.read")
    rows = db.execute(text("""
        SELECT id, source_kind, source_ref, analysis_method, sentiment, quality_score,
               summary, intents, mistakes, missed_opportunities, human_review_status, created_at
        FROM intel_analyses WHERE workspace_id=:w ORDER BY created_at DESC LIMIT 100
    """), {"w": access.workspace.id}).mappings().all()
    return {"items": [dict(r, id=str(r["id"]), quality_score=float(r["quality_score"]) if r["quality_score"] is not None else None) for r in rows]}


@router.patch("/analyses/{analysis_id}/review")
def review_analysis(analysis_id: UUID, body: ReviewInput, access: Authorized, db: DB):
    access.require("agents.manage")
    db.execute(text("""
        UPDATE intel_analyses SET human_review_status=:st, reviewer_notes=:n
        WHERE workspace_id=:w AND id=:i
    """), {"w": access.workspace.id, "i": analysis_id, "st": body.human_review_status, "n": body.reviewer_notes})
    return {"id": str(analysis_id), "human_review_status": body.human_review_status}


@router.post("/lead-score")
def evaluate_lead_score(body: LeadScoreInput, access: Authorized):
    access.require("crm.read")
    return score_lead(body.signals, body.weights or DEFAULT_SCORING_WEIGHTS)


@router.get("/knowledge-gaps")
def list_knowledge_gaps(access: Authorized, db: DB):
    access.require("workspace.read")
    rows = db.execute(text("""
        SELECT id, topic, sample_question, frequency, status, updated_at
        FROM intel_knowledge_gaps WHERE workspace_id=:w ORDER BY frequency DESC, updated_at DESC
    """), {"w": access.workspace.id}).mappings().all()
    return {"items": [dict(r, id=str(r["id"])) for r in rows]}


@router.post("/knowledge-gaps", status_code=201)
def report_knowledge_gap(body: KnowledgeGapInput, access: Authorized, db: DB):
    access.require("agents.manage")
    wid = access.workspace.id
    existing = db.execute(text("SELECT id FROM intel_knowledge_gaps WHERE workspace_id=:w AND lower(topic)=lower(:t) LIMIT 1"),
                          {"w": wid, "t": body.topic}).mappings().first()
    if existing:
        db.execute(text("UPDATE intel_knowledge_gaps SET frequency=frequency+1, updated_at=now() WHERE workspace_id=:w AND id=:i"),
                   {"w": wid, "i": existing["id"]})
        return {"id": str(existing["id"]), "incremented": True}
    gid = uuid4()
    db.execute(text("""
        INSERT INTO intel_knowledge_gaps(workspace_id, id, topic, sample_question)
        VALUES (:w, :i, :t, :q)
    """), {"w": wid, "i": gid, "t": body.topic, "q": body.sample_question})
    return {"id": str(gid), "incremented": False}


@router.get("/recommendations")
def list_recommendations(access: Authorized, db: DB):
    access.require("workspace.read")
    rows = db.execute(text("""
        SELECT id, category, priority, title, proposed_change, status, reviewer_notes, updated_at
        FROM intel_recommendations WHERE workspace_id=:w ORDER BY created_at DESC LIMIT 100
    """), {"w": access.workspace.id}).mappings().all()
    return {"items": [dict(r, id=str(r["id"])) for r in rows]}


@router.post("/recommendations", status_code=201)
def create_recommendation(body: RecommendationInput, access: Authorized, db: DB):
    access.require("agents.manage")
    rid = uuid4()
    db.execute(text("""
        INSERT INTO intel_recommendations(workspace_id, id, employee_id, category, priority, title, proposed_change, evidence)
        VALUES (:w, :i, :e, :c, :p, :t, :pc, CAST(:ev AS jsonb))
    """), {"w": access.workspace.id, "i": rid, "e": body.employee_id, "c": body.category,
           "p": body.priority, "t": body.title, "pc": body.proposed_change, "ev": json.dumps(body.evidence)})
    return {"id": str(rid), "status": "pending"}


@router.patch("/recommendations/{rec_id}")
def decide_recommendation(rec_id: UUID, body: RecommendationDecisionInput, access: Authorized, db: DB):
    access.require("agents.manage")
    db.execute(text("""
        UPDATE intel_recommendations SET status=:st, reviewer_notes=:n, updated_at=now()
        WHERE workspace_id=:w AND id=:i
    """), {"w": access.workspace.id, "i": rec_id, "st": body.status, "n": body.reviewer_notes})
    audit(db, access, "intel.recommendation.decided", target_id=rec_id, role=body.status)
    return {"id": str(rec_id), "status": body.status, "auto_published": False}


# --- Employee Version A/B Experiments ---

@router.get("/experiments")
def list_experiments(access: Authorized, db: DB):
    access.require("workspace.read")
    wid = access.workspace.id
    rows = db.execute(text("""
        SELECT e.id, e.name, e.employee_id, e.baseline_version_id, e.candidate_version_id,
               e.traffic_pct, e.primary_metric, e.min_sample_size, e.status, e.created_at,
               (SELECT count(*) FROM intel_experiment_assignments a WHERE a.workspace_id=e.workspace_id AND a.experiment_id=e.id) AS sample_count
        FROM intel_experiments e WHERE e.workspace_id=:w ORDER BY e.created_at DESC
    """), {"w": wid}).mappings().all()
    return {"items": [
        {**dict(r), "id": str(r["id"]), "employee_id": str(r["employee_id"]),
         "baseline_version_id": str(r["baseline_version_id"]), "candidate_version_id": str(r["candidate_version_id"]),
         "sufficient_sample": int(r["sample_count"]) >= int(r["min_sample_size"]),
         "winner": None}
        for r in rows
    ]}


@router.post("/experiments", status_code=201)
def create_experiment(body: ExperimentInput, access: Authorized, db: DB):
    access.require("agents.manage")
    eid = uuid4()
    db.execute(text("""
        INSERT INTO intel_experiments(
            workspace_id, id, name, employee_id, baseline_version_id, candidate_version_id,
            traffic_pct, primary_metric, min_sample_size, status
        ) VALUES (:w, :i, :n, :emp, :bv, :cv, :tp, :pm, :ms, 'running')
    """), {
        "w": access.workspace.id, "i": eid, "n": body.name, "emp": body.employee_id,
        "bv": body.baseline_version_id, "cv": body.candidate_version_id,
        "tp": body.traffic_pct, "pm": body.primary_metric, "ms": body.min_sample_size,
    })
    return {"id": str(eid), "status": "running", "auto_publish_winner": False}


@router.post("/experiments/{experiment_id}/assign")
def assign_variant(experiment_id: UUID, body: AssignInput, access: Authorized, db: DB):
    access.require("workspace.read")
    wid = access.workspace.id
    exp = db.execute(text("SELECT * FROM intel_experiments WHERE workspace_id=:w AND id=:i"),
                     {"w": wid, "i": experiment_id}).mappings().first()
    if not exp:
        raise HTTPException(404, "Experiment not found.")
    existing = db.execute(text("""
        SELECT variant, version_id FROM intel_experiment_assignments
        WHERE workspace_id=:w AND experiment_id=:e AND subject_key=:sk
    """), {"w": wid, "e": experiment_id, "sk": body.subject_key}).mappings().first()
    if existing:
        return {"existing": True, "variant": existing["variant"], "version_id": str(existing["version_id"])}
    variant = assign_experiment_variant(str(experiment_id), body.subject_key, int(exp["traffic_pct"]))
    ver_id = exp["candidate_version_id"] if variant == "candidate" else exp["baseline_version_id"]
    db.execute(text("""
        INSERT INTO intel_experiment_assignments(workspace_id, experiment_id, subject_key, variant, version_id)
        VALUES (:w, :e, :sk, :v, :vid)
    """), {"w": wid, "e": experiment_id, "sk": body.subject_key, "v": variant, "vid": ver_id})
    return {"existing": False, "variant": variant, "version_id": str(ver_id)}
