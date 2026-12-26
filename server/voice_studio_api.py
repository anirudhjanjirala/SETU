"""Phase 17 — Voice Studio, Voice Library, Pronunciation, Customer Memory, Latency & Test Scenarios APIs."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import text

from server.crm_models import Contact
from server.crm_service import CRM
from server.identity import DB, protect_write
from server.voice_runtime import (
    CAPABILITY_MATRIX, ConversationRuntimeState, classify_termination,
    compute_latency_percentiles, is_unfinished_utterance, needs_am_pm_clarification,
)
from server.workspaces import Authorized, audit, read_branch

router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}/voice-studio", dependencies=[Depends(protect_write)])


class VoiceProfileInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    settings: dict


class PronunciationInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    original_term: str = Field(min_length=1, max_length=150)
    spoken_term: str = Field(min_length=1, max_length=200)
    language: Literal["te", "hi", "ta", "en"] = "te"
    category: str = Field(default="general", max_length=40)
    notes: str = Field(default="", max_length=500)
    employee_id: UUID | None = None
    active: StrictBool = True


class MemoryInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    contact_id: UUID
    branch_id: UUID | None = None
    scope: Literal["utterance", "call", "persistent"] = "persistent"
    memory_key: str = Field(min_length=1, max_length=80)
    memory_value: str = Field(min_length=1, max_length=2000)
    verified: StrictBool = False
    consent_source: str = Field(default="", max_length=120)
    retention_expires_at: datetime | None = None


class LatencyInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    employee_id: UUID | None = None
    call_id: str = Field(min_length=1, max_length=128)
    turn_id: int = 0
    generation_id: int = 0
    provider: str = "gemini_live"
    voice_id: str = "te-in-csagent-5"
    language: Literal["te", "hi", "ta", "en"] = "te"
    is_simulation: StrictBool = True
    source_kind: Literal["measured", "estimated", "unavailable"] = "estimated"
    ttfa_ms: float | None = Field(default=None, ge=0)
    provider_ms: float | None = Field(default=None, ge=0)
    app_overhead_ms: float | None = Field(default=None, ge=0)
    barge_in_stop_ms: float | None = Field(default=None, ge=0)
    tool_latency_ms: float | None = Field(default=None, ge=0)
    premature_response: StrictBool = False
    interrupted: StrictBool = False
    language_leakage: StrictBool = False


class ScenarioInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=150)
    description: str = Field(default="", max_length=1000)
    employee_id: UUID | None = None
    language: Literal["te", "hi", "ta", "en"] = "te"
    turns: list[str] = Field(default_factory=list, max_length=50)
    expected_assertions: dict = Field(default_factory=dict)


@router.get("/capabilities")
def get_capabilities(access: Authorized):
    return {
        "default_voice": "te-in-csagent-5",
        "capabilities": CAPABILITY_MATRIX,
        "targets": {
            "median_ttfa_ms": 800,
            "p95_ttfa_ms": 1500,
            "barge_in_cancel_ms": 150,
            "premature_response_rate_pct": 1.0,
        },
        "preview_mode": "requires_provider",
    }


@router.get("/voices")
def list_voices(access: Authorized, db: DB, language: str = "", provider: str = "", q: str = ""):
    wid = access.workspace.id
    conds = ["1=1"]
    params: dict = {"w": wid}
    if language:
        conds.append("v.primary_language = :lang")
        params["lang"] = language
    if provider:
        conds.append("v.provider = :prov")
        params["prov"] = provider
    if q.strip():
        conds.append("(v.display_name ILIKE :q OR v.voice_id ILIKE :q)")
        params["q"] = f"%{q.strip()[:80]}%"
    rows = db.execute(text(f"""
        SELECT v.id, v.provider, v.voice_id, v.display_name, v.primary_language,
               v.supported_locales, v.description, v.capabilities, v.streaming_supported,
               v.availability, v.is_default, v.last_verified_at,
               (f.voice_registry_id IS NOT NULL) AS favourite
        FROM voice_registry v
        LEFT JOIN voice_favourites f ON f.workspace_id=:w AND f.voice_registry_id=v.id
        WHERE {' AND '.join(conds)}
        ORDER BY v.is_default DESC, v.display_name
    """), params).mappings().all()
    return {"items": [dict(r, id=str(r["id"])) for r in rows], "preview_status": "requires_provider"}


@router.put("/voices/{voice_registry_id}/favourite")
def toggle_favourite(voice_registry_id: UUID, access: Authorized, db: DB):
    access.require("agents.manage")
    wid = access.workspace.id
    exists = db.scalar(text("SELECT 1 FROM voice_registry WHERE id=:v"), {"v": voice_registry_id})
    if not exists:
        raise HTTPException(404, "Voice not found.")
    fav = db.scalar(text("SELECT 1 FROM voice_favourites WHERE workspace_id=:w AND voice_registry_id=:v"),
                    {"w": wid, "v": voice_registry_id})
    if fav:
        db.execute(text("DELETE FROM voice_favourites WHERE workspace_id=:w AND voice_registry_id=:v"),
                   {"w": wid, "v": voice_registry_id})
        return {"favourite": False}
    db.execute(text("INSERT INTO voice_favourites(workspace_id, voice_registry_id, created_by) VALUES (:w, :v, :u)"),
               {"w": wid, "v": voice_registry_id, "u": access.membership.user_id})
    return {"favourite": True}


@router.get("/profiles/{employee_id}")
def get_voice_profile(employee_id: UUID, access: Authorized, db: DB):
    access.require("agents.manage")
    wid = access.workspace.id
    emp = db.execute(text("SELECT id, name, status, draft_config FROM ai_employees WHERE workspace_id=:w AND id=:e"),
                     {"w": wid, "e": employee_id}).mappings().first()
    if not emp:
        raise HTTPException(404, "AI employee not found.")
    prof = db.execute(text("SELECT * FROM employee_voice_profiles WHERE workspace_id=:w AND employee_id=:e"),
                      {"w": wid, "e": employee_id}).mappings().first()
    if not prof:
        return {
            "employee_id": str(employee_id), "employee_name": emp["name"], "version": 1,
            "draft_settings": {
                "spoken_name": emp["name"], "warmth": "balanced", "formality": "polite_conversational",
                "response_length": "concise", "speaking_pace": 1.0,
                "interruption_policy": "customer_first", "silence_followup_max": 1,
                "language_policy": "confirm_before_switch",
            },
            "published_settings": None, "capabilities": CAPABILITY_MATRIX,
        }
    return {
        "id": str(prof["id"]), "employee_id": str(employee_id), "employee_name": emp["name"],
        "version": prof["version"], "draft_settings": prof["draft_settings"],
        "published_settings": prof["published_settings"], "capabilities": CAPABILITY_MATRIX,
        "updated_at": prof["updated_at"],
    }


@router.patch("/profiles/{employee_id}")
def update_voice_profile(employee_id: UUID, body: VoiceProfileInput, access: Authorized, db: DB):
    access.require("agents.manage")
    wid = access.workspace.id
    emp = db.scalar(text("SELECT id FROM ai_employees WHERE workspace_id=:w AND id=:e"), {"w": wid, "e": employee_id})
    if not emp:
        raise HTTPException(404, "AI employee not found.")
    prof = db.execute(text("SELECT id, version FROM employee_voice_profiles WHERE workspace_id=:w AND employee_id=:e FOR UPDATE"),
                      {"w": wid, "e": employee_id}).mappings().first()
    if not prof:
        pid = uuid4()
        db.execute(text("""
            INSERT INTO employee_voice_profiles(workspace_id, id, employee_id, draft_settings, version, updated_by)
            VALUES (:w, :i, :e, CAST(:s AS jsonb), 1, :u)
        """), {"w": wid, "i": pid, "e": employee_id, "s": json.dumps(body.settings), "u": access.membership.user_id})
        ver = 1
    else:
        ver = int(prof["version"])
        db.execute(text("""
            UPDATE employee_voice_profiles SET draft_settings=CAST(:s AS jsonb), updated_by=:u, updated_at=now()
            WHERE workspace_id=:w AND employee_id=:e
        """), {"w": wid, "e": employee_id, "s": json.dumps(body.settings), "u": access.membership.user_id})
    audit(db, access, "voice_profile.draft.updated", target_id=employee_id)
    return {"employee_id": str(employee_id), "version": ver, "draft_settings": body.settings}


@router.post("/profiles/{employee_id}/publish")
def publish_voice_profile(employee_id: UUID, access: Authorized, db: DB):
    access.require("agents.manage")
    wid = access.workspace.id
    prof = db.execute(text("SELECT * FROM employee_voice_profiles WHERE workspace_id=:w AND employee_id=:e FOR UPDATE"),
                      {"w": wid, "e": employee_id}).mappings().first()
    if not prof:
        raise HTTPException(404, "Save a draft voice profile before publishing.")
    new_ver = int(prof["version"]) + 1
    db.execute(text("""
        UPDATE employee_voice_profiles
        SET published_settings=draft_settings, version=:v, updated_by=:u, updated_at=now()
        WHERE workspace_id=:w AND employee_id=:e
    """), {"w": wid, "e": employee_id, "v": new_ver, "u": access.membership.user_id})
    audit(db, access, "voice_profile.published", target_id=employee_id, role=f"v{new_ver}")
    return {"employee_id": str(employee_id), "version": new_ver, "published": True}


# --- Pronunciation Dictionary ---

@router.get("/pronunciation")
def list_pronunciation(access: Authorized, db: DB, language: str = ""):
    access.require("agents.manage")
    conds = ["workspace_id=:w", "active=true"]
    params: dict = {"w": access.workspace.id}
    if language:
        conds.append("language=:lang")
        params["lang"] = language
    rows = db.execute(text(f"""
        SELECT id, employee_id, original_term, spoken_term, language, category, notes, active, version, updated_at
        FROM pronunciation_entries WHERE {' AND '.join(conds)} ORDER BY original_term
    """), params).mappings().all()
    return {"items": [dict(r, id=str(r["id"]), employee_id=str(r["employee_id"]) if r["employee_id"] else None) for r in rows]}


@router.post("/pronunciation", status_code=201)
def create_pronunciation(body: PronunciationInput, access: Authorized, db: DB):
    access.require("agents.manage")
    pid = uuid4()
    db.execute(text("""
        INSERT INTO pronunciation_entries(workspace_id, id, employee_id, original_term, spoken_term, language, category, notes, active)
        VALUES (:w, :i, :e, :o, :s, :l, :c, :n, :a)
    """), {"w": access.workspace.id, "i": pid, "e": body.employee_id, "o": body.original_term,
           "s": body.spoken_term, "l": body.language, "c": body.category, "n": body.notes, "a": body.active})
    return {"id": str(pid), "original_term": body.original_term, "spoken_term": body.spoken_term}


@router.delete("/pronunciation/{entry_id}")
def delete_pronunciation(entry_id: UUID, access: Authorized, db: DB):
    access.require("agents.manage")
    db.execute(text("UPDATE pronunciation_entries SET active=false, updated_at=now() WHERE workspace_id=:w AND id=:i"),
               {"w": access.workspace.id, "i": entry_id})
    return {"archived": True}


# --- Scoped Customer Memory (consent/verification gated) ---

@router.get("/memory/{contact_id}")
def list_memory(contact_id: UUID, access: Authorized, db: DB):
    access.require("crm.read")
    CRM(db, access).find(Contact, contact_id)
    rows = db.execute(text("""
        SELECT id, scope, memory_key, memory_value, verified, consent_source, retention_expires_at, updated_at
        FROM customer_memory_entries
        WHERE workspace_id=:w AND contact_id=:c AND archived=false
          AND (retention_expires_at IS NULL OR retention_expires_at > now())
        ORDER BY updated_at DESC
    """), {"w": access.workspace.id, "c": contact_id}).mappings().all()
    return {"items": [dict(r, id=str(r["id"])) for r in rows]}


@router.post("/memory", status_code=201)
def create_memory(body: MemoryInput, access: Authorized, db: DB):
    access.require("crm.write")
    contact = CRM(db, access).find(Contact, body.contact_id)
    if body.branch_id:
        read_branch(db, access, body.branch_id)
    mid = uuid4()
    db.execute(text("""
        INSERT INTO customer_memory_entries(
            workspace_id, id, branch_id, contact_id, scope, memory_key, memory_value,
            verified, consent_source, retention_expires_at, created_by
        ) VALUES (:w, :i, :b, :c, :sc, :k, :v, :ver, :cs, :exp, :u)
    """), {"w": access.workspace.id, "i": mid, "b": body.branch_id or contact.branch_id,
           "c": body.contact_id, "sc": body.scope, "k": body.memory_key, "v": body.memory_value,
           "ver": body.verified, "cs": body.consent_source, "exp": body.retention_expires_at,
           "u": access.membership.user_id})
    return {"id": str(mid), "memory_key": body.memory_key, "verified": body.verified}


@router.delete("/memory/{memory_id}")
def delete_memory(memory_id: UUID, access: Authorized, db: DB):
    access.require("crm.write")
    db.execute(text("UPDATE customer_memory_entries SET archived=true, updated_at=now() WHERE workspace_id=:w AND id=:i"),
               {"w": access.workspace.id, "i": memory_id})
    return {"archived": True}


# --- Realtime Latency Observability ---

@router.get("/latency")
def get_latency_report(access: Authorized, db: DB, is_simulation: bool | None = None):
    access.require("calls.read")
    conds = ["workspace_id=:w"]
    params: dict = {"w": access.workspace.id}
    if is_simulation is not None:
        conds.append("is_simulation=:sim")
        params["sim"] = is_simulation
    rows = db.execute(text(f"""
        SELECT ttfa_ms, provider_ms, app_overhead_ms, barge_in_stop_ms, tool_latency_ms,
               premature_response, interrupted, language_leakage, is_simulation
        FROM voice_latency_metrics WHERE {' AND '.join(conds)}
        ORDER BY recorded_at DESC LIMIT 500
    """), params).mappings().all()
    total = len(rows)
    return {
        "total_turns": total,
        "ttfa_ms": compute_latency_percentiles([float(r["ttfa_ms"]) if r["ttfa_ms"] is not None else None for r in rows]),
        "barge_in_stop_ms": compute_latency_percentiles([float(r["barge_in_stop_ms"]) if r["barge_in_stop_ms"] is not None else None for r in rows]),
        "tool_latency_ms": compute_latency_percentiles([float(r["tool_latency_ms"]) if r["tool_latency_ms"] is not None else None for r in rows]),
        "premature_response_rate_pct": round((sum(1 for r in rows if r["premature_response"]) / total) * 100, 2) if total else None,
        "language_leakage_events": sum(1 for r in rows if r["language_leakage"]),
        "interrupted_turns": sum(1 for r in rows if r["interrupted"]),
    }


@router.post("/latency", status_code=201)
def record_latency(body: LatencyInput, access: Authorized, db: DB):
    access.require("agents.manage")
    lid = uuid4()
    db.execute(text("""
        INSERT INTO voice_latency_metrics(
            workspace_id, id, employee_id, call_id, turn_id, generation_id, provider, voice_id,
            language, is_simulation, source_kind, ttfa_ms, provider_ms, app_overhead_ms,
            barge_in_stop_ms, tool_latency_ms, premature_response, interrupted, language_leakage
        ) VALUES (
            :w, :i, :e, :c, :t, :g, :p, :v,
            :l, :sim, :sk, :ttfa, :pm, :ao,
            :bi, :tl, :pr, :intr, :ll
        )
    """), {
        "w": access.workspace.id, "i": lid, "e": body.employee_id, "c": body.call_id,
        "t": body.turn_id, "g": body.generation_id, "p": body.provider, "v": body.voice_id,
        "l": body.language, "sim": body.is_simulation, "sk": body.source_kind,
        "ttfa": body.ttfa_ms, "pm": body.provider_ms, "ao": body.app_overhead_ms,
        "bi": body.barge_in_stop_ms, "tl": body.tool_latency_ms,
        "pr": body.premature_response, "intr": body.interrupted, "ll": body.language_leakage,
    })
    return {"id": str(lid)}


# --- Voice Testing Playground Scenarios ---

@router.get("/scenarios")
def list_scenarios(access: Authorized, db: DB):
    access.require("agents.manage")
    rows = db.execute(text("""
        SELECT id, employee_id, name, description, language, turns, expected_assertions, last_result, updated_at
        FROM voice_test_scenarios WHERE workspace_id=:w ORDER BY updated_at DESC
    """), {"w": access.workspace.id}).mappings().all()
    return {"items": [dict(r, id=str(r["id"]), employee_id=str(r["employee_id"]) if r["employee_id"] else None) for r in rows]}


@router.post("/scenarios", status_code=201)
def create_scenario(body: ScenarioInput, access: Authorized, db: DB):
    access.require("agents.manage")
    sid = uuid4()
    db.execute(text("""
        INSERT INTO voice_test_scenarios(workspace_id, id, employee_id, name, description, language, turns, expected_assertions, created_by)
        VALUES (:w, :i, :e, :n, :d, :l, CAST(:t AS jsonb), CAST(:a AS jsonb), :u)
    """), {"w": access.workspace.id, "i": sid, "e": body.employee_id, "n": body.name,
           "d": body.description, "l": body.language, "t": json.dumps(body.turns),
           "a": json.dumps(body.expected_assertions), "u": access.membership.user_id})
    return {"id": str(sid), "name": body.name}


@router.post("/scenarios/{scenario_id}/run")
def run_scenario(scenario_id: UUID, access: Authorized, db: DB):
    access.require("agents.manage")
    wid = access.workspace.id
    sc = db.execute(text("SELECT * FROM voice_test_scenarios WHERE workspace_id=:w AND id=:i"),
                    {"w": wid, "i": scenario_id}).mappings().first()
    if not sc:
        raise HTTPException(404, "Scenario not found.")
    rt = ConversationRuntimeState(
        call_id=f"sim-{scenario_id}", workspace_id=str(wid),
        employee_id=str(sc["employee_id"] or "sim"), employee_version_id="sim-v1",
        committed_output_language=sc["language"],
    )
    rt.transition("CONNECTING")
    rt.transition("LISTENING")
    trace = []
    for idx, turn_text in enumerate(sc["turns"] or []):
        gen = rt.start_generation()
        unfinished = is_unfinished_utterance(turn_text)
        term = classify_termination(turn_text)
        ambig_time = needs_am_pm_clarification(turn_text)
        low = (turn_text or "").lower()
        detected = "en" if any(k in low for k in ("english", "cardiology", "confirm", "doctor", "book")) else sc["language"]
        requested = "en" if "english" in low and ("speak" in low or "lo" in low) else None
        if requested:
            rt.request_language_switch(requested, explicit=True)
        elif detected != rt.committed_output_language and len(turn_text.split()) >= 3:
            rt.request_language_switch(detected, explicit=False)
        if term == "TERMINATE":
            rt.termination_requested = True
            rt.transition("CALL_ENDING")
            playback = "suppressed_termination"
            completion = "terminate"
        elif unfinished:
            playback = "hold_customer_speaking"
            completion = "incomplete_wait"
        else:
            playback = "admitted_simulated"
            completion = "complete"
        consent_state = "clarify_am_pm" if ambig_time else ("awaiting_confirmation" if "confirm" in low else "none")
        trace.append({
            "turn": idx + 1, "turn_id": idx + 1, "generation_id": gen,
            "input": turn_text, "utterance": turn_text,
            "detected_language": detected, "requested_language": requested,
            "committed_language": rt.committed_output_language,
            "conversation_state": rt.state,
            "completion_decision": completion,
            "tool_invocation": None,
            "consent_state": consent_state,
            "playback_decision": playback,
            "latency_ms": None,
            "interruption": False,
            "unfinished": unfinished, "termination": term, "needs_am_pm": ambig_time,
        })
        if term == "TERMINATE":
            break
    rt.cleanup()
    result = {"mode": "offline_simulation", "live_provider": False, "final_state": rt.state, "trace": trace}
    db.execute(text("UPDATE voice_test_scenarios SET last_result=CAST(:r AS jsonb), updated_at=now() WHERE workspace_id=:w AND id=:i"),
               {"w": wid, "i": scenario_id, "r": json.dumps(result)})
    return result
