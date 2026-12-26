"""FastAPI WebSocket bridge: Browser mic <-> Gemini Live (gemini-live-1) <-> Browser speaker.

Authoritative backend for:
- Inbound / outbound call direction detection (runtime query param, default inbound)
- Two-stage dynamic language state (provisional vs committed) + raw-script detection
- Mid-session send_context_update steering (TE/HI/TA/EN) preserving full call context
- Customer speech priority / playback-admission gate driven by real voiced frames
- Duplicate booking confirmation guard (one confirmation prompt per slot/turn)
- Transaction-safe booking & Asia/Kolkata date/time validation (server/tools.py)
- Multilingual call termination (end_call tool + backend intent detector)
- Accurate per-turn monotonic telemetry (speech start, last voiced frame, TTFA, played)
- Cross-language leakage & repeated-acknowledgement audit logging
- Automatic session resumption reconnect on GoAway or transient WS drops
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import os
import re
import time
import uuid
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.exceptions import RequestValidationError
from fastapi.staticfiles import StaticFiles
from google.genai import types
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy import select
from sqlalchemy.orm import Session

from server.audio_health import AudioHealthMonitor
from server.call_state import (
    CallState,
    classify_language_intent,
    is_ambiguous_time,
    is_short_acknowledgement,
    is_termination_intent,
    is_wait_request,
)
from server.call_context import CallContext
from server.call_storage import CallRepository, JsonCallRepository, LocalRecordingStorage, RecordingStorage
from server.configuration import ConfigurationError, business_config
from server.database import database_mode, health, lifespan
from server.doctor_search import load_doctors
from server.environment import get_environment_config
from server.gemini_session import DEFAULT_MODEL, GeminiLiveProvider, VoiceProvider, build_live_config, employee_system_instruction
from server.prompt_loader import build_system_prompt
from server.recorder import CallRecorder, compute_pcm16_rms
from server.tenglish import to_roman_display
from server.tools import hospital_tools
from server.voice_runtime import ConversationRuntimeState, classify_termination, is_unfinished_utterance, needs_am_pm_clarification

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")
load_doctors()

PHONE_MASK_RE = re.compile(r"\b\d{6,}\b")
FAKE_BOOKING_CLAIM_RE = re.compile(
    r"(?:\bysh[\-\s]*[a-z0-9]{4,}\b|vai[\.\s]*es[\.\s]*hech|వై[\.\s]*ఎస్[\.\s]*హెచ్|"
    r"appointment\s+confirm\s+ayindi|booking\s+confirm\s+ayindi|अपॉइंटमेंट\s+कन्फर्म\s+हो\s+गया|அப்பாயிண்ட்மென்ட்\s+கன்ஃபார்ம்\s+ஆயிடுச்சு)",
    re.IGNORECASE,
)
CONFIRM_PROMPT_RE = re.compile(
    r"(?:confirm\s*(?:chey|ches|cheyy|kar|pann)|కన్ఫర్మ్\s*చేయ|कन्फर्म\s*कर|கன்ஃபர்ம்\s*பண்)",
    re.IGNORECASE,
)
LOGS_DIR = business_config.load().files.directory
LOGS_DIR.mkdir(parents=True, exist_ok=True)
MAX_RECONNECTS = 3


def employee_calls_enabled() -> bool:
    return os.getenv("EMPLOYEE_CALLS_ENABLED", "true").strip().lower() in {"1", "true", "yes", "on"}

app = FastAPI(title="Neha · Yashoda Hospitals Secunderabad", lifespan=lifespan)
app.state.mode = database_mode()
app.get("/health")(health)


@app.middleware("http")
async def security_headers_middleware(request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), geolocation=(), payment=()")
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: https:; media-src 'self' blob:; connect-src 'self' ws: wss:; "
        "frame-ancestors 'none'; base-uri 'self'",
    )
    if os.getenv("APP_ENV", "development").strip().lower() == "production":
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    return response


if app.state.mode == "postgres":
    from server.billing import admin_router as billing_admin_router, user_router as billing_user_router
    from server.crm import router as crm_router
    from server.knowledge_api import router as knowledge_router
    from server.operations_api import router as ops_router
    from server.voice_studio_api import router as voice_studio_router
    from server.workflow_api import router as workflow_router, templates_router as wf_templates_router
    from server.omnichannel_api import router as omnichannel_router
    from server.integrations_api import catalog_router as int_catalog_router, router as integrations_router
    from server.telephony_ops_api import router as telephony_ops_router
    from server.analytics_api import router as analytics_router
    from server.intelligence_api import router as intelligence_router
    from server.security_privacy_api import router as security_privacy_router
    from server.platform_security_api import router as platform_security_router
    from server.phase25_api import platform_ops_router, ws_ops_router
    from server.phase26_commercial import platform_fin_router, ws_comm_router
    from server.ai_employees import router as employee_router
    from server.calls import router as calls_router
    from server.telephony_api import campaign_router, instant_router, provider_router, router as telephony_router
    from server.identity import router as auth_router
    from server.onboarding import router as onboarding_router, templates_router as onboarding_templates_router
    from server.platform_admin import router as platform_admin_router
    from server.workspaces import platform, router as workspace_router

    app.include_router(auth_router)
    app.include_router(workspace_router)
    app.include_router(platform)
    app.include_router(platform_admin_router)
    app.include_router(billing_admin_router)
    app.include_router(billing_user_router)
    app.include_router(onboarding_templates_router)
    app.include_router(onboarding_router)
    app.include_router(crm_router)
    app.include_router(knowledge_router)
    app.include_router(ops_router)
    app.include_router(voice_studio_router)
    app.include_router(wf_templates_router)
    app.include_router(workflow_router)
    app.include_router(omnichannel_router)
    app.include_router(int_catalog_router)
    app.include_router(integrations_router)
    app.include_router(telephony_ops_router)
    app.include_router(analytics_router)
    app.include_router(intelligence_router)
    app.include_router(security_privacy_router)
    app.include_router(platform_security_router)
    app.include_router(platform_ops_router)
    app.include_router(ws_ops_router)
    app.include_router(ws_comm_router)
    app.include_router(platform_fin_router)
    app.include_router(employee_router)
    app.include_router(calls_router)
    app.include_router(telephony_router)
    app.include_router(campaign_router)
    app.include_router(provider_router)
    app.include_router(instant_router)

    @app.exception_handler(RequestValidationError)
    async def invalid_input(request, error):
        return JSONResponse({"detail": "Invalid request fields."}, status_code=422)

    @app.exception_handler(SQLAlchemyError)
    async def database_error(request, error):
        return JSONResponse({"detail": "Database operation failed."}, status_code=503)


def _mask_phones(text: str) -> str:
    return PHONE_MASK_RE.sub(lambda m: m.group(0)[:2] + "****" + m.group(0)[-2:], text)


def _percentile(samples: list[int], pct: float) -> int | None:
    if not samples:
        return None
    s = sorted(samples)
    idx = min(len(s) - 1, max(0, int(round((pct / 100.0) * (len(s) - 1)))))
    return s[idx]


def _friendly_error(exc: Exception) -> str:
    msg = str(exc)
    if "401" in msg or "API_KEY_INVALID" in msg or "API key" in msg:
        return "Invalid GEMINI_API_KEY. Check voice-agent/.env and restart."
    if "429" in msg or "RESOURCE_EXHAUSTED" in msg or "quota" in msg.lower():
        return "Rate limit reached (429). Wait a few seconds and retry."
    if "404" in msg:
        return "Model not found on v1beta. Check GEMINI_MODEL in .env."
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError)):
        return "Connection timed out reaching Gemini Live. Check internet and click Start again."
    return f"Connection error: {type(exc).__name__}"


def execute_live_employee_tool(ticket, context, tool_id: str, arguments: dict):
    """Rebuild membership and tenant authorization inside a fresh RLS transaction."""
    from server.ai_employees import AgentToolRuntime
    from server.database import scope
    from server.employee_models import EmployeeCallActionApproval, EmployeeCallHandoff, EmployeeCallRecord, EmployeeVersion
    from server.models import LoginSession, Membership, RolePermission, User, Workspace, WorkspaceAudit
    from server.workspaces import Access

    failure = None
    value = None
    with Session(app.state.engine, expire_on_commit=False) as db:
        with db.begin():
            scope(db, "app.user_id", ticket.user_id)
            user = db.get(User, ticket.user_id)
            login = db.get(LoginSession, ticket.session_digest)
            membership = db.get(Membership, (ticket.workspace_id, ticket.user_id))
            if not user or not user.active or not login or login.user_id != ticket.user_id or login.expires <= int(time.time()) or not membership or not membership.active:
                raise HTTPException(403, "Workspace call access is no longer active.")
            scope(db, "app.tenant_id", ticket.workspace_id)
            workspace = db.get(Workspace, ticket.workspace_id)
            if not workspace or not workspace.active:
                raise HTTPException(403, "Workspace call access is no longer active.")
            permissions = frozenset(db.scalars(select(RolePermission.permission).where(RolePermission.role == membership.role)))
            access = Access(workspace, membership, permissions)
            access.require("workspace.read")
            call = db.get(EmployeeCallRecord, (ticket.workspace_id, UUID(ticket.call_id)))
            if not call or call.session_status != "connected":
                raise HTTPException(409, "Call context is no longer active.")
            context.customer_id = call.customer_id if call.identity_status == "verified" else None
            context.customer_access_consent = call.crm_access_consent == "granted" and call.purpose_disclosed_at is not None
            context.crm_write_consent = context.customer_access_consent
            version = db.get(EmployeeVersion, (ticket.workspace_id, ticket.version_id))
            if not version or tool_id not in version.config.get("enabled_tools", []):
                raise HTTPException(403, "Tool is not enabled for this employee version.")
            if ticket.branch_id:
                from server.workspaces import read_branch
                read_branch(db, access, ticket.branch_id)
            approval = None
            if not isinstance(arguments, dict) or arguments.keys() - {"email", "phone", "customer_id", "name", "note", "task", "due_at"}:
                raise HTTPException(422, "Tool arguments are invalid.")
            encoded_arguments = json.dumps(arguments, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
            if len(encoded_arguments.encode("utf-8")) > 16000:
                raise HTTPException(422, "Tool arguments exceed the allowed size.")
            argument_digest = hashlib.sha256(encoded_arguments.encode("utf-8")).hexdigest()
            if tool_id in {"crm.upsert_lead", "crm.add_note", "crm.create_followup"}:
                approval = db.scalar(select(EmployeeCallActionApproval).where(
                    EmployeeCallActionApproval.workspace_id == ticket.workspace_id,
                    EmployeeCallActionApproval.call_id == UUID(ticket.call_id),
                    EmployeeCallActionApproval.tool_id == tool_id,
                    EmployeeCallActionApproval.argument_digest == argument_digest).with_for_update())
                now = datetime.now(timezone.utc)
                if not approval or approval.status != "authorized" or approval.expires_at <= now:
                    if approval and approval.status == "consumed":
                        return {"error": "This confirmed action was already processed."}
                    if not approval or approval.status in {"expired", "denied"} or approval.expires_at <= now:
                        if approval:
                            approval.status = "pending"
                            approval.arguments = arguments
                            approval.expires_at = now + timedelta(minutes=5)
                            approval.authorized_by = None
                            approval.authorized_at = None
                        else:
                            approval = EmployeeCallActionApproval(workspace_id=ticket.workspace_id,
                                call_id=UUID(ticket.call_id), tool_id=tool_id, argument_digest=argument_digest,
                                arguments=arguments, status="pending", expires_at=now + timedelta(minutes=5))
                            db.add(approval)
                        db.flush()
                    call.tool_outcomes = (call.tool_outcomes or []) + [{"tool_id": tool_id, "outcome": "confirmation_pending"}]
                    return {"confirmation_required": True, "approval_id": str(approval.id),
                            "message": "A workspace operator must confirm that the caller approved this action."}
                context.mark_action_confirmed(tool_id, arguments)
            if tool_id == "human.handoff":
                handoff = db.scalar(select(EmployeeCallHandoff).where(
                    EmployeeCallHandoff.workspace_id == ticket.workspace_id,
                    EmployeeCallHandoff.call_id == UUID(ticket.call_id)).with_for_update())
                if not handoff:
                    next_step = str(ticket.config.get("escalation", {}).get("next_step", "Contact the business reception team."))[:500]
                    handoff = EmployeeCallHandoff(workspace_id=ticket.workspace_id,
                        call_id=UUID(ticket.call_id), status="requested", next_step=next_step)
                    db.add(handoff)
                    call.tool_outcomes = (call.tool_outcomes or []) + [{"tool_id": tool_id, "outcome": "requested"}]
                    return {"status": "requested", "human_connected": False,
                            "message": "Your request was recorded. A human connection is not available from this call; " + next_step}
            try:
                value = AgentToolRuntime().execute(db, access, context, tool_id, arguments, pinned_active=True)
                outcome = "allowed"
            except HTTPException:
                outcome = "denied"
                db.add(WorkspaceAudit(workspace_id=ticket.workspace_id, actor_id=ticket.user_id,
                                      event="call.tool.denied", target_id=ticket.employee_id,
                                      branch_id=ticket.branch_id, role=f"tool:{tool_id}"))
                failure = HTTPException(403, "Tool request was denied by workspace policy.")
            else:
                db.add(WorkspaceAudit(workspace_id=ticket.workspace_id, actor_id=ticket.user_id,
                                      event="call.tool.executed", target_id=ticket.employee_id,
                                      branch_id=ticket.branch_id, role=f"tool:{tool_id}:{outcome}"))
                call.tool_outcomes = (call.tool_outcomes or []) + [{"tool_id": tool_id, "outcome": outcome}]
                if approval:
                    approval.status = "consumed"
                    approval.consumed_at = datetime.now(timezone.utc)
                    approval.arguments = {}
                    call.tool_outcomes = (call.tool_outcomes or []) + [{"tool_id": tool_id, "outcome": "confirmation_consumed"}]
    if failure:
        raise failure
    return value


def update_employee_call(ticket, *, status: str | None = None, connected: bool = False,
                         error_category: str | None = None, recording_ref: str | None = None,
                         transcript: list | None = None):
    from server.database import scope
    from server.employee_models import EmployeeCallRecord
    with Session(app.state.engine, expire_on_commit=False) as db:
        with db.begin():
            scope(db, "app.user_id", ticket.user_id)
            scope(db, "app.tenant_id", ticket.workspace_id)
            call = db.get(EmployeeCallRecord, (ticket.workspace_id, UUID(ticket.call_id)))
            if not call:
                return
            now = datetime.now(timezone.utc)
            if status:
                call.session_status = status
            if connected:
                call.connected_at = now
            if status in {"ended", "failed", "disconnected"}:
                call.ended_at = now
            if error_category:
                call.error_category = error_category[:64]
            if recording_ref:
                call.recording_ref = recording_ref[:500]
            if transcript is not None and call.transcript_enabled and call.recording_consent == "granted":
                call.transcript = transcript
            if status in {"ended", "failed"}:
                from server.workflow_engine import dispatch_business_event
                ev_type = "call.completed" if status == "ended" else "call.failed"
                dispatch_business_event(db, ticket.workspace_id, ev_type, f"{ev_type}:{ticket.call_id}", {
                    "call_id": ticket.call_id, "contact_id": str(call.customer_id) if call.customer_id else None,
                    "employee_id": str(ticket.employee_id), "status": status, "error_category": error_category,
                }, branch_id=ticket.branch_id, actor_id=ticket.user_id)
@app.get("/api/config")
async def get_config():
    try:
        settings = business_config.load()
    except ConfigurationError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from None
    biz = settings.settings
    return {
        "agent_name": settings.agent.name,
        "company": settings.business.company,
        "default_voice": settings.voice.default,
        "voices": list(settings.voice.options),
        "model": os.getenv("GEMINI_MODEL", DEFAULT_MODEL),
        "default_direction": "inbound",
        "supported_languages": list(settings.languages),
        "vad_silence_ms": biz.get("vad", {}).get("silence_duration_ms", 1000),
        "employee_call_runtime": app.state.mode == "postgres" and employee_calls_enabled(),
        "telephony_provider": os.getenv("TELEPHONY_PROVIDER", "unconfigured").strip().lower() or "unconfigured",
        **get_environment_config().public_summary(),
    }


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    return await handle_ws_session(ws)


async def handle_ws_session(ws: WebSocket, *, provider_override: VoiceProvider | None = None, api_key_override: str | None = None):
    employee_ticket = None
    if app.state.mode == "postgres" and not employee_calls_enabled():
        await ws.close(code=1008)
        return
    if app.state.mode == "local" and os.getenv("APP_ENV", "development").strip().lower() == "development":
        await ws.accept()
    elif app.state.mode == "postgres":
        await ws.accept()
        try:
            message = await asyncio.wait_for(ws.receive_json(), timeout=10)
            token = message.get("ticket", "") if isinstance(message, dict) and message.get("type") == "call_ticket" else ""
            if not token:
                raise HTTPException(401, "Sign in and select a published AI employee before starting a call.")
            from server.live_calls import consume_call_ticket
            with Session(app.state.engine, expire_on_commit=False) as db:
                with db.begin():
                    employee_ticket = consume_call_ticket(db, token)
        except HTTPException as exc:
            await ws.send_json({"type": "error", "message": exc.detail})
            await ws.close(code=1008)
            return
        except Exception:
            await ws.send_json({"type": "error", "message": "Could not validate call admission. Please select the employee and retry."})
            await ws.close(code=1011)
            return
    else:
        await ws.close(code=1008)
        return
    api_key = (api_key_override if api_key_override is not None else os.getenv("GEMINI_API_KEY", "")).strip()
    if not provider_override and (not api_key or api_key == "your_gemini_api_key_here"):
        if employee_ticket:
            update_employee_call(employee_ticket, status="failed", error_category="ProviderConfigurationError")
        await ws.send_json(
            {"type": "error", "message": "GEMINI_API_KEY missing in voice-agent/.env"}
        )
        await ws.close()
        return

    voice = employee_ticket.config["voice_id"] if employee_ticket else ws.query_params.get("voice") or None
    direction = employee_ticket.direction if employee_ticket else ("outbound" if ws.query_params.get("direction", "inbound").lower() == "outbound" else "inbound")
    model = os.getenv("GEMINI_MODEL", DEFAULT_MODEL).strip()
    try:
        settings = business_config.load()
    except ConfigurationError as exc:
        if employee_ticket:
            update_employee_call(employee_ticket, status="failed", error_category="BusinessConfigurationError")
        await ws.send_json({"type": "error", "message": str(exc)})
        await ws.close()
        return
    biz = settings.settings

    call_id = employee_ticket.call_id if employee_ticket else time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:10]
    call_t0 = time.monotonic()
    state = CallState(call_direction=direction, call_status="CONNECTING")
    if employee_ticket:
        state.active_language = employee_ticket.config["preferred_language"]
    rt = ConversationRuntimeState(
        call_id=call_id,
        workspace_id=str(employee_ticket.workspace_id) if employee_ticket else "local",
        branch_id=str(employee_ticket.branch_id) if employee_ticket and employee_ticket.branch_id else None,
        employee_id=str(employee_ticket.employee_id) if employee_ticket else "neha",
        employee_version_id=str(employee_ticket.version_id) if employee_ticket else "local-v1",
        active_voice=voice or settings.voice.default,
        committed_output_language=state.active_language,
    )
    rt.transition("CONNECTING")
    context = CallContext.from_config(settings, call_id, state.active_language)
    call_files = settings.files
    if employee_ticket:
        from server.calls import STORAGE_ROOT
        call_files = replace(settings.files, directory=STORAGE_ROOT / str(employee_ticket.workspace_id),
                             recording_enabled=employee_ticket.recording_enabled)
        call_files.directory.mkdir(parents=True, exist_ok=True)
    recordings: RecordingStorage = LocalRecordingStorage(call_files)
    calls: CallRepository = JsonCallRepository(call_files)
    recorder = CallRecorder(call_id=context.call_id, logs_dir=call_files.directory)
    health = AudioHealthMonitor(expected_sr=24000)
    recovery_events: list[dict] = []
    language_update_events: list[dict] = []
    turn_metrics: list[dict] = []
    missing_latency_reasons: list[dict] = []
    turn_id = 0
    transcript_log: list[dict] = []
    latency_samples: list[int] = []
    interruption_stop_samples: list[int] = []
    current_turn = {"role": None, "text": "", "raw": ""}
    pending_user_raw = ""
    pending_user_ten = ""
    pending_user_finalized = True
    resumption_handle: str | None = None
    reconnect_count = 0
    caller_ended = False
    greeted = False
    end_after_turn = False
    last_sent_conv_state: str | None = None
    context_update_supported = True

    # Real-time speech / turn ownership telemetry
    customer_voice_active = False
    customer_speech_start_mono: float | None = None
    customer_last_voiced_mono: float | None = None
    user_barge_in_count = 0
    premature_agent_response_count = 0
    agent_speaking_now = False
    confirmation_sent_for_turn: dict[str, str] = {}
    current_turn_metric: dict | None = None
    consent_withdrawn = False
    ws_registry_key = id(ws)

    def _recording_allowed() -> bool:
        return (not consent_withdrawn) and (not employee_ticket or employee_ticket.recording_enabled)

    def _transcript_allowed() -> bool:
        return (not consent_withdrawn) and (not employee_ticket or employee_ticket.transcript_enabled)

    if employee_ticket:
        from server.ws_registry import registry as _ws_registry

        async def _revoke_active_ws(reason: str) -> None:
            nonlocal caller_ended
            caller_ended = True
            with contextlib.suppress(Exception):
                await ws.send_json({"type": "clear"})
                await ws.send_json({"type": "error", "message": f"Session terminated: {reason}"})
                await ws.close(code=1008)

        _ws_registry.register(
            ws_registry_key,
            employee_ticket.user_id,
            employee_ticket.session_digest,
            employee_ticket.workspace_id,
            _revoke_active_ws,
        )

    def _rel_ms(mono_ts: float | None = None) -> int:
        ts = mono_ts if mono_ts is not None else time.monotonic()
        return max(0, round((ts - call_t0) * 1000))

    def _flush_turn(interrupted: bool = False) -> None:
        if current_turn["role"] and current_turn["text"].strip():
            role = current_turn["role"]
            ten_text = current_turn["text"].strip()
            raw_text = current_turn["raw"].strip()
            entry = {
                "role": role,
                "tenglish": ten_text,
                "raw": raw_text,
                "language": state.active_language,
                "turn_id": state.current_customer_turn_id,
            }
            if interrupted:
                entry["interrupted"] = True
                if role == "assistant":
                    state.record_interruption(ten_text)
            elif role == "assistant":
                state.observe_assistant_text(raw_text)
                state.last_audible_agent_response = ten_text
            if _transcript_allowed():
                transcript_log.append(entry)
        current_turn["role"] = None
        current_turn["text"] = ""
        current_turn["raw"] = ""

    def _append_log(role: str, raw_text: str, ten_text: str) -> None:
        if current_turn["role"] == role:
            sep = "" if raw_text.startswith((".", ",", "!", "?")) else " "
            current_turn["text"] += sep + ten_text
            current_turn["raw"] += sep + raw_text
        else:
            _flush_turn()
            current_turn["role"] = role
            current_turn["text"] = ten_text
            current_turn["raw"] = raw_text

    async def safe_send_json(payload: dict) -> None:
        with contextlib.suppress(Exception):
            await ws.send_json(payload)

    async def safe_send_bytes(data: bytes) -> None:
        with contextlib.suppress(Exception):
            await ws.send_bytes(data)

    async def emit_conv_state(new_state: str | None = None, *, recommended_wait_ms: int | None = None) -> None:
        nonlocal last_sent_conv_state
        if new_state:
            state.transition(new_state)  # type: ignore[arg-type]
            with contextlib.suppress(ValueError):
                rt.transition(new_state)  # type: ignore[arg-type]
        if state.conversation_state != last_sent_conv_state or recommended_wait_ms is not None:
            last_sent_conv_state = state.conversation_state
            payload: dict = {
                "type": "conv_state",
                "state": state.conversation_state,
                "generation_id": rt.generation_id,
                "turn_id": state.current_customer_turn_id,
            }
            if recommended_wait_ms is not None:
                payload["recommended_wait_ms"] = recommended_wait_ms
            await safe_send_json(payload)

    async def push_language_context_update(session, reason: str) -> None:
        nonlocal context_update_supported, context
        if context.active_language != state.active_language:
            context = replace(context, active_language=state.active_language)
        if not state.language_switch_pending or state.termination_requested:
            return
        directive = state.language_directive()
        if context_update_supported:
            try:
                await session.send_context_update(
                    system_instruction=(
                        employee_system_instruction(employee_ticket.config, direction, context.active_language, directive)
                        if employee_ticket else build_system_prompt(
                            biz, call_direction=direction,
                            active_language=context.active_language, state_context=directive)
                    )
                )
                language_update_events.append(
                    {
                        "turn_id": state.current_customer_turn_id,
                        "from": state.previous_language,
                        "to": state.active_language,
                        "reason": reason,
                        "method": "send_context_update",
                        "ok": True,
                    }
                )
            except Exception as exc:
                context_update_supported = False
                language_update_events.append(
                    {
                        "turn_id": state.current_customer_turn_id,
                        "from": state.previous_language,
                        "to": state.active_language,
                        "reason": reason,
                        "method": "send_context_update",
                        "ok": False,
                        "error": f"{type(exc).__name__}: {exc}",
                    }
                )
        state.acknowledge_language_switch()
        await safe_send_json(
            {
                "type": "language",
                "code": state.active_language,
                "previous": state.previous_language,
                "explicit": state.customer_language_preference == state.active_language,
            }
        )

    async def finalize_pending_user_turn(session, trigger: str) -> None:
        nonlocal pending_user_raw, pending_user_ten, pending_user_finalized, end_after_turn
        nonlocal current_turn_metric, customer_speech_start_mono, customer_last_voiced_mono
        if pending_user_finalized or not pending_user_raw.strip():
            return
        utterance_raw = pending_user_raw.strip()
        pending_user_finalized = True
        pending_user_raw = ""
        pending_user_ten = ""
        # Mid-call multilingual recording/transcript consent withdrawal check
        nonlocal consent_withdrawn
        if not consent_withdrawn:
            from server.security_crypto import detect_recording_withdrawal
            matched_phrase = detect_recording_withdrawal(utterance_raw)
            if matched_phrase:
                consent_withdrawn = True
                if employee_ticket:
                    try:
                        from server.database import scope as _scope
                        from server.security_models import PrivacyConsent
                        with Session(app.state.engine, expire_on_commit=False) as _pdb:
                            with _pdb.begin():
                                _scope(_pdb, "app.tenant_id", employee_ticket.workspace_id)
                                _pdb.add(PrivacyConsent(
                                    workspace_id=employee_ticket.workspace_id,
                                    call_id=call_id,
                                    purpose="recording",
                                    state="WITHDRAWN",
                                    source="mid_call_voice",
                                    evidence={"matched_phrase": matched_phrase},
                                    recorded_by=employee_ticket.user_id,
                                ))
                    except Exception as exc:
                        print(f"[consent] failed to persist mid-call withdrawal for {call_id}: {type(exc).__name__}", flush=True)
                await safe_send_json({
                    "type": "consent_withdrawn",
                    "purpose": "recording",
                    "phrase": matched_phrase,
                })
        prev_lang = state.active_language
        # CRITICAL: pass RAW script (not transliterated!) so తెలుగులో / हिंदी में / தமிழ்ல match!
        assessment = state.observe_user_utterance(utterance_raw)
        await push_language_context_update(session, reason=f"final_{trigger}")
        if state.active_language != prev_lang and not state.language_switch_pending:
            await safe_send_json(
                {
                    "type": "language",
                    "code": state.active_language,
                    "previous": prev_lang,
                    "explicit": state.customer_language_preference == state.active_language,
                }
            )
        if state.termination_requested and not end_after_turn:
            end_after_turn = True
        # Start a new monotonic metric record for this eligible customer turn
        current_turn_metric = {
            "turn_id": state.current_customer_turn_id,
            "customer_speech_start_ms": _rel_ms(customer_speech_start_mono) if customer_speech_start_mono else None,
            "customer_last_voiced_ms": _rel_ms(customer_last_voiced_mono) if customer_last_voiced_mono else None,
            "semantic_endpoint_decision": assessment.status,
            "recommended_window_ms": assessment.recommended_window_ms,
            "first_audio_received_ms": None,
            "first_audio_played_ms": None,
            "tool_execution_ms": 0.0,
            "latency_ms": None,
            "missing_reason": None,
        }
        # Clear turn-scoped voiced timestamps so next turn never reuses stale values (fixes 024339 10.7s outlier)
        customer_speech_start_mono = None
        customer_last_voiced_mono = None
        turn_metrics.append(current_turn_metric)
        await emit_conv_state(recommended_wait_ms=assessment.recommended_window_ms)

    provider: VoiceProvider = provider_override or GeminiLiveProvider(api_key)
    employee_call_context = None
    if employee_ticket:
        from server.ai_employees import AgentCallContext
        employee_call_context = AgentCallContext(
            employee_ticket.workspace_id, employee_ticket.branch_id, employee_ticket.employee_id,
            employee_ticket.version_id, employee_ticket.call_id, active_language=employee_ticket.config["preferred_language"],
        )
    await safe_send_json({"type": "status", "state": "connecting"})

    session_start_result = "pending"
    try:
        while not caller_ended:
            config = build_live_config(
                voice_name=voice,
                resumption_handle=resumption_handle,
                biz=biz,
                call_direction=direction,
                active_language=context.active_language,
                enabled_tool_ids=context.enabled_tool_ids,
                state_context=state.language_directive() if state.user_turn_count > 0 else "",
                employee_config=employee_ticket.config if employee_ticket else None,
            )
            model_audio_started_in_turn = False
            needs_reconnect = False
            active_turn_generation = 0

            async with provider.connect(model=model, config=config) as session:
                if session_start_result == "pending":
                    session_start_result = "connected"
                    if employee_ticket:
                        update_employee_call(employee_ticket, status="connected", connected=True)
                state.call_status = "ACTIVE"
                await safe_send_json({"type": "status", "state": "listening"})
                await emit_conv_state("LISTENING")

                if not greeted:
                    greeted = True
                    greeting_prompt = (employee_ticket.config.get("greeting") or
                        (f"Inbound call just connected. Greet the caller naturally and identify yourself as {employee_ticket.config.get('business_role', 'an AI employee')}."
                         if direction == "inbound" else
                         f"Outbound call just connected. Identify yourself as {employee_ticket.config.get('business_role', 'an AI employee')} and ask whether now is a good time to speak.")) if employee_ticket else (
                        "Inbound call just connected. Greet naturally in one short sentence without asking permission to speak: 'Hello, Yashoda Hospitals Secunderabad. Neha maatlaadutunnaanu, cheppandi?'"
                        if direction == "inbound" else
                        "Outbound call just connected. Say warmly: 'Hello, Yashoda Hospitals Secunderabad nunchi Neha maatlaadutunnaanu. Appointment gurinchi ippudu maatlaadochaa?' Do not assume an existing booking.")
                    await session.send_realtime_input(text=greeting_prompt)

                async def recv_from_gemini() -> None:
                    nonlocal model_audio_started_in_turn, agent_speaking_now, premature_agent_response_count
                    nonlocal resumption_handle, needs_reconnect, caller_ended, end_after_turn, turn_id
                    nonlocal pending_user_raw, pending_user_ten, pending_user_finalized, active_turn_generation
                    nonlocal current_turn_metric, customer_speech_start_mono, customer_last_voiced_mono
                    while True:
                        async for response in session.receive():
                            if response.session_resumption_update:
                                upd = response.session_resumption_update
                                if upd.new_handle:
                                    resumption_handle = upd.new_handle

                            if response.go_away:
                                needs_reconnect = True
                                await safe_send_json(
                                    {"type": "info", "message": "Refreshing connection seamlessly..."}
                                )
                                return

                            if response.tool_call and response.tool_call.function_calls:
                                await finalize_pending_user_turn(session, trigger="tool_call")
                                _flush_turn()
                                await emit_conv_state("TOOL_EXECUTION")
                                await safe_send_json({"type": "tool_busy", "busy": True})
                                func_responses = []
                                for fc in response.tool_call.function_calls:
                                    args = dict(fc.args or {})
                                    if (
                                        fc.name in {"get_consultation_fee", "get_doctor_schedule", "get_doctor_details"}
                                        and not str(args.get("doctor_name", "")).strip()
                                        and state.doctor_name
                                    ):
                                        args["doctor_name"] = state.doctor_name
                                    t_tool = time.perf_counter()
                                    try:
                                        if employee_ticket and employee_call_context:
                                            result = execute_live_employee_tool(employee_ticket, employee_call_context, fc.name, args)
                                            if fc.name == "call.end" and result.get("end_requested"):
                                                end_after_turn = True
                                        elif employee_ticket:
                                            raise HTTPException(403, "Tool is not enabled for this employee.")
                                        else:
                                            result = hospital_tools.execute(fc.name, args, context.enabled_tool_ids)
                                    except HTTPException as tool_error:
                                        result = {"error": tool_error.detail}
                                    except Exception:
                                        result = {"error": "Tool unavailable. The request was not confirmed as successful."}
                                    tool_ms = round((time.perf_counter() - t_tool) * 1000, 2)
                                    if current_turn_metric is not None:
                                        current_turn_metric["tool_execution_ms"] = round(
                                            current_turn_metric["tool_execution_ms"] + tool_ms, 2
                                        )
                                    state.observe_tool(fc.name, args, result)
                                    if not employee_ticket or employee_ticket.transcript_enabled:
                                        transcript_log.append(
                                            {
                                                "role": "tool",
                                                "name": fc.name,
                                                "argument_fields": sorted(args),
                                                "tool_ms": tool_ms,
                                                "status": result.get("status"),
                                                "outcome": "error" if result.get("error") else "ok",
                                                "language": state.active_language,
                                                "turn_id": state.current_customer_turn_id,
                                            }
                                        )
                                    await safe_send_json(
                                        {"type": "info", "message": f"Checked: {fc.name} ({tool_ms} ms)"}
                                    )
                                    if fc.name == "end_call":
                                        end_after_turn = True
                                        state.termination_requested = True
                                        await emit_conv_state("CALL_ENDING")
                                    func_responses.append(
                                        types.FunctionResponse(
                                            id=fc.id,
                                            name=fc.name,
                                            response={"result": result},
                                        )
                                    )
                                await session.send_tool_response(function_responses=func_responses)
                                await safe_send_json({"type": "tool_busy", "busy": False})
                                if not end_after_turn:
                                    await emit_conv_state("PROCESSING")
                                continue

                            sc = response.server_content
                            if not sc:
                                continue

                            if sc.interrupted:
                                model_audio_started_in_turn = False
                                agent_speaking_now = False
                                active_turn_generation += 1
                                rt.interrupt()
                                state.stale_responses_discarded += 1
                                recorder.truncate_agent_on_interrupt()
                                _flush_turn(interrupted=True)
                                await emit_conv_state("INTERRUPTED")
                                await safe_send_json({"type": "interrupted", "turn_id": active_turn_generation, "generation_id": rt.generation_id})
                                await safe_send_json({"type": "status", "state": "listening"})

                            if sc.input_transcription and sc.input_transcription.text:
                                raw = _mask_phones(sc.input_transcription.text.strip())
                                if raw:
                                    ten = to_roman_display(raw)
                                    if pending_user_finalized:
                                        pending_user_raw = raw
                                        pending_user_ten = ten
                                        pending_user_finalized = False
                                    else:
                                        sep = "" if raw.startswith((".", ",", "!", "?")) else " "
                                        pending_user_raw = (pending_user_raw + sep + raw).strip()
                                        pending_user_ten = (pending_user_ten + sep + ten).strip()

                                    prev_lang = state.active_language
                                    # CRITICAL: use RAW script here too!
                                    intent, explicit_target = classify_language_intent(pending_user_raw)
                                    changed = state.update_language_from_text(
                                        pending_user_raw,
                                        is_final=bool(getattr(sc.input_transcription, "finished", False)),
                                    )
                                    if changed or (explicit_target is not None and intent in {"REQUEST", "COMPLAINT", "TRANSLATION"}):
                                        await push_language_context_update(session, reason=f"live_{intent.lower()}")

                                    term_cls = classify_termination(pending_user_raw)
                                    if is_wait_request(pending_user_raw):
                                        state.silence_state = "WAITING_CALLER"
                                        await emit_conv_state("WAITING_FOR_CUSTOMER", recommended_wait_ms=30000)
                                    elif term_cls == "TERMINATE" or (term_cls != "NEGATED" and is_termination_intent(pending_user_raw)):
                                        state.termination_requested = True
                                        rt.termination_requested = True
                                        end_after_turn = True
                                        model_audio_started_in_turn = False
                                        agent_speaking_now = False
                                        rt.interrupt()
                                        recorder.truncate_agent_on_interrupt()
                                        await emit_conv_state("CALL_ENDING", recommended_wait_ms=350)
                                        await safe_send_json({"type": "interrupted", "turn_id": active_turn_generation, "generation_id": rt.generation_id})
                                        await safe_send_json({"type": "call_ended", "reason": "caller_requested"})
                                    else:
                                        await emit_conv_state("CUSTOMER_SPEAKING")

                                    if is_ambiguous_time(pending_user_raw) or needs_am_pm_clarification(pending_user_raw):
                                        await safe_send_json(
                                            {"type": "info", "message": "Clarify AM vs PM for bare hour."}
                                        )

                                    _append_log("user", raw, ten)

                                    if getattr(sc.input_transcription, "finished", False):
                                        await finalize_pending_user_turn(session, trigger="sdk_finished")

                                    await safe_send_json(
                                        {
                                            "type": "user_transcript",
                                            "text": ten,
                                            "language": state.active_language,
                                            "wait_requested": state.silence_state == "WAITING_CALLER",
                                            "termination_requested": state.termination_requested,
                                        }
                                    )
                                    if state.active_language != prev_lang and not state.language_switch_pending:
                                        await safe_send_json(
                                            {
                                                "type": "language",
                                                "code": state.active_language,
                                                "previous": prev_lang,
                                                "explicit": state.customer_language_preference == state.active_language,
                                            }
                                        )

                            if sc.output_transcription and sc.output_transcription.text:
                                await finalize_pending_user_turn(session, trigger="assistant_output")
                                raw = _mask_phones(sc.output_transcription.text.strip())
                                if raw:
                                    # HARD ANTI-HALLUCINATION GUARD: never allow fake YSH booking ID or confirmed claim
                                    # when authoritative state.booking_status != "CONFIRMED" or booking_reference is missing!
                                    if FAKE_BOOKING_CLAIM_RE.search(raw) and (
                                        state.booking_status != "CONFIRMED" or not state.booking_reference
                                    ):
                                        model_audio_started_in_turn = False
                                        agent_speaking_now = False
                                        active_turn_generation += 1
                                        recorder.truncate_agent_on_interrupt()
                                        _flush_turn(interrupted=True)
                                        recovery_events.append(
                                            {
                                                "turn_id": state.current_customer_turn_id,
                                                "reason": "hallucinated_booking_confirmation_blocked",
                                                "sample": raw[:120],
                                            }
                                        )
                                        await safe_send_json({"type": "interrupted", "turn_id": active_turn_generation})
                                        await session.send_realtime_input(
                                            text=(
                                                "STOP! The booking is NOT confirmed yet (no booking_reference exists). "
                                                "Do NOT invent any YSH booking ID! Say honestly in "
                                                f"{state.active_language} that you are completing the confirmation step now, "
                                                "and call prepare_booking then create_booking with confirmed=true."
                                            )
                                        )
                                        continue

                                    # Duplicate booking confirmation guard within the same turn
                                    if state.pending_confirmation_id and CONFIRM_PROMPT_RE.search(raw):
                                        key = f"{state.current_customer_turn_id}:{state.pending_confirmation_id}"
                                        if key in confirmation_sent_for_turn:
                                            state.duplicate_response_count += 1
                                            state.duplicate_ai_turns_blocked += 1
                                            recovery_events.append(
                                                {
                                                    "turn_id": state.current_customer_turn_id,
                                                    "reason": "duplicate_booking_confirmation",
                                                    "action": "suppressed_duplicate_confirmation",
                                                }
                                            )
                                            await safe_send_json({"type": "interrupted", "turn_id": active_turn_generation})
                                            continue
                                        confirmation_sent_for_turn[key] = raw
                                        state.confirmation_prompted_in_turn = True

                                    ten = to_roman_display(raw)
                                    glitch_reason = health.inspect_transcript(ten, turn_id)
                                    if glitch_reason:
                                        model_audio_started_in_turn = False
                                        agent_speaking_now = False
                                        active_turn_generation += 1
                                        recorder.truncate_agent_on_interrupt()
                                        _flush_turn(interrupted=True)
                                        await safe_send_json({"type": "interrupted", "turn_id": active_turn_generation})
                                        await safe_send_json(
                                            {"type": "info", "message": "Audio glitch detected — recovering..."}
                                        )
                                        recovery_events.append(
                                            {
                                                "turn_id": turn_id,
                                                "reason": glitch_reason,
                                                "action": "flush_and_recover",
                                                "result": "sent_recovery_prompt",
                                            }
                                        )
                                        await session.send_realtime_input(
                                            text=(
                                                "Your previous audio output glitched. Stop and respond briefly "
                                                f"and clearly in {state.active_language} to the caller's last request without "
                                                "repeating any completed booking action."
                                            )
                                        )
                                        continue
                                    _append_log("assistant", raw, ten)
                                    await safe_send_json(
                                        {"type": "assistant_transcript", "text": ten, "language": state.active_language}
                                    )

                            if sc.model_turn and sc.model_turn.parts:
                                for part in sc.model_turn.parts:
                                    if part.inline_data and part.inline_data.data:
                                        audio_bytes = part.inline_data.data
                                        if (
                                            not model_audio_started_in_turn
                                            and len(audio_bytes) <= 4
                                            and all(b == 0 for b in audio_bytes)
                                        ):
                                            continue
                                        # Customer speech priority gate & generation fencing via ConversationRuntimeState
                                        if not model_audio_started_in_turn and customer_voice_active:
                                            premature_agent_response_count += 1
                                            state.stale_responses_discarded += 1
                                            continue
                                        if not model_audio_started_in_turn:
                                            rt.start_generation()
                                        if not rt.should_admit_assistant_audio(rt.generation_id):
                                            state.stale_responses_discarded += 1
                                            continue
                                        health.inspect_pcm24k(audio_bytes)
                                        if not model_audio_started_in_turn:
                                            await finalize_pending_user_turn(session, trigger="assistant_audio")
                                            model_audio_started_in_turn = True
                                            agent_speaking_now = True
                                            now_mono = time.monotonic()
                                            latency_ms = None
                                            if current_turn_metric is not None and current_turn_metric["first_audio_received_ms"] is None:
                                                current_turn_metric["first_audio_received_ms"] = _rel_ms(now_mono)
                                                lv_ms = current_turn_metric.get("customer_last_voiced_ms")
                                                if lv_ms is not None:
                                                    delta = current_turn_metric["first_audio_received_ms"] - lv_ms
                                                    if delta >= 100:
                                                        latency_ms = delta
                                                        current_turn_metric["latency_ms"] = latency_ms
                                                        latency_samples.append(latency_ms)
                                                    else:
                                                        reason = f"barge_in_overlap_{delta}ms"
                                                        current_turn_metric["missing_reason"] = reason
                                                        missing_latency_reasons.append(
                                                            {"turn_id": current_turn_metric["turn_id"], "reason": reason}
                                                        )
                                                else:
                                                    current_turn_metric["missing_reason"] = "no_voiced_frame_recorded"
                                                    missing_latency_reasons.append(
                                                        {"turn_id": current_turn_metric["turn_id"], "reason": "no_voiced_frame_recorded"}
                                                    )
                                            await emit_conv_state("AGENT_SPEAKING")
                                            await safe_send_json({"type": "status", "state": "speaking"})
                                            if latency_ms is not None:
                                                await safe_send_json({"type": "latency", "ms": latency_ms})
                                        if end_after_turn:
                                            continue
                                        if _recording_allowed():
                                            recorder.add_agent_pcm16(audio_bytes)
                                        await safe_send_bytes(audio_bytes)

                            if sc.turn_complete:
                                await finalize_pending_user_turn(session, trigger="turn_complete")
                                turn_id += 1
                                model_audio_started_in_turn = False
                                agent_speaking_now = False
                                _flush_turn()
                                if end_after_turn:
                                    state.call_status = "ENDED"
                                    caller_ended = True
                                    await emit_conv_state("CALL_ENDING")
                                    await safe_send_json({"type": "call_ended", "reason": "caller_requested"})
                                    return
                                next_conv = (
                                    "WAITING_FOR_CUSTOMER"
                                    if state.silence_state == "WAITING_CALLER"
                                    else "LISTENING"
                                )
                                wait_ms = state.last_turn_assessment.get("recommended_window_ms")
                                await emit_conv_state(next_conv, recommended_wait_ms=wait_ms)
                                await safe_send_json({"type": "turn_complete", "turn_id": turn_id})
                                await safe_send_json({"type": "status", "state": "listening"})

                async def recv_from_browser() -> None:
                    nonlocal caller_ended, customer_voice_active, customer_speech_start_mono, customer_last_voiced_mono
                    nonlocal user_barge_in_count
                    while True:
                        message = await ws.receive()
                        if message.get("type") == "websocket.disconnect":
                            caller_ended = True
                            break
                        if message.get("bytes") is not None:
                            pcm = message["bytes"]
                            if pcm and not end_after_turn:
                                voiced = compute_pcm16_rms(pcm) > 0.025
                                now_m = time.monotonic()
                                if voiced:
                                    if not customer_voice_active:
                                        customer_speech_start_mono = now_m
                                    customer_last_voiced_mono = now_m
                                if _recording_allowed():
                                    recorder.add_user_pcm16(pcm, voiced=voiced)
                                await session.send_realtime_input(
                                    audio=types.Blob(data=pcm, mime_type="audio/pcm;rate=16000")
                                )
                        elif message.get("text"):
                            event = json.loads(message["text"])
                            kind = event.get("type")
                            if kind == "vad":
                                speaking = bool(event.get("speaking"))
                                now_m = time.monotonic()
                                if speaking and not customer_voice_active:
                                    customer_voice_active = True
                                    rt.customer_turn_ownership = True
                                    customer_speech_start_mono = now_m
                                    customer_last_voiced_mono = now_m
                                    if agent_speaking_now:
                                        user_barge_in_count += 1
                                        rt.interrupt()
                                elif not speaking and customer_voice_active:
                                    customer_voice_active = False
                                    rt.customer_turn_ownership = False
                                    customer_last_voiced_mono = now_m
                            elif kind == "first_audio_played":
                                if current_turn_metric is not None and current_turn_metric["first_audio_played_ms"] is None:
                                    current_turn_metric["first_audio_played_ms"] = _rel_ms()
                            elif kind == "mute":
                                customer_voice_active = False
                                await session.send_realtime_input(audio_stream_end=True)
                            elif kind == "end":
                                state.call_status = "ENDED"
                                caller_ended = True
                                break
                            elif kind == "interruption_metric":
                                ms = event.get("stop_ms")
                                if isinstance(ms, (int, float)) and 0 <= ms <= 5000:
                                    interruption_stop_samples.append(round(ms))
                            elif kind == "prompt" and not state.termination_requested and not end_after_turn:
                                text = str(event.get("text", "")).strip()
                                if text:
                                    await session.send_realtime_input(text=text)

                t_gemini = asyncio.create_task(recv_from_gemini())
                t_browser = asyncio.create_task(recv_from_browser())
                done, pending = await asyncio.wait(
                    {t_gemini, t_browser}, return_when=asyncio.FIRST_COMPLETED
                )
                for task in pending:
                    task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await task
                for task in done:
                    exc = task.exception()
                    if exc and not isinstance(exc, (WebSocketDisconnect, asyncio.CancelledError)):
                        print(f"[WS {call_id}] Error in task: {type(exc).__name__}: {exc}", flush=True)
                        if isinstance(exc, (TypeError, NameError, UnboundLocalError, AttributeError, KeyError)):
                            raise exc
                        if resumption_handle and reconnect_count < MAX_RECONNECTS and not caller_ended:
                            needs_reconnect = True
                        else:
                            raise exc

            if needs_reconnect and not caller_ended and resumption_handle and reconnect_count < MAX_RECONNECTS:
                reconnect_count += 1
                await asyncio.sleep(0.3)
                continue
            break

    except WebSocketDisconnect:
        if session_start_result == "pending":
            session_start_result = "disconnected_before_connect"
    except Exception as exc:
        session_start_result = f"failed:{type(exc).__name__}"
        await safe_send_json({"type": "error", "message": _friendly_error(exc)})
    finally:
        if not pending_user_finalized and pending_user_raw.strip():
            state.observe_user_utterance(pending_user_raw.strip())
            context = replace(context, active_language=state.active_language)
            pending_user_finalized = True
        _flush_turn()
        state.call_status = "ENDED"
        rt.cleanup()
        audio_file: str | None = None
        if employee_ticket:
            if employee_ticket.recording_enabled and not consent_withdrawn:
                with contextlib.suppress(Exception):
                    audio_file = await asyncio.to_thread(recorder.save_mp3)
            final_status = ("failed" if session_start_result.startswith("failed:") else
                            "disconnected" if session_start_result == "disconnected_before_connect" else "ended")
            with contextlib.suppress(Exception):
                update_employee_call(employee_ticket, status=final_status,
                    error_category=session_start_result.split(":", 1)[1] if final_status == "failed" else None,
                    recording_ref=audio_file,
                    transcript=transcript_log if (employee_ticket.transcript_enabled and not consent_withdrawn) else None)
            with contextlib.suppress(Exception):
                from server.database import scope
                from sqlalchemy import text as sa_text
                with Session(app.state.engine, expire_on_commit=False) as mdb, mdb.begin():
                    scope(mdb, "app.tenant_id", employee_ticket.workspace_id)
                    for tm in turn_metrics:
                        mdb.execute(sa_text("""
                            INSERT INTO voice_latency_metrics(
                                workspace_id, id, employee_id, call_id, turn_id, generation_id,
                                provider, voice_id, language, is_simulation, source_kind,
                                ttfa_ms, tool_latency_ms, premature_response, interrupted
                            ) VALUES (
                                :w, :i, :e, :c, :t, :g,
                                'gemini_live', :v, :l, :sim, :sk,
                                :ttfa, :tl, :pr, :intr
                            )
                        """), {
                            "w": employee_ticket.workspace_id, "i": uuid.uuid4(),
                            "e": employee_ticket.employee_id, "c": call_id,
                            "t": int(tm.get("turn_id") or 0), "g": rt.generation_id,
                            "v": employee_ticket.config["voice_id"], "l": state.active_language,
                            "sim": provider_override is not None,
                            "sk": "estimated" if provider_override is not None else "measured",
                            "ttfa": tm.get("latency_ms"), "tl": tm.get("tool_execution_ms"),
                            "pr": premature_agent_response_count > 0, "intr": user_barge_in_count > 0,
                        })
        else:
            with contextlib.suppress(Exception):
                audio_file = await asyncio.to_thread(recordings.save, recorder)
        if not employee_ticket and (transcript_log or audio_file):
            eligible = len(turn_metrics)
            coverage_pct = round((len(latency_samples) / eligible) * 100, 1) if eligible > 0 else 0.0
            timeline = recorder.timeline_summary()
            with contextlib.suppress(Exception):
                calls.save(
                    context,
                    {
                        "call_id": call_id,
                        "audio_file": audio_file,
                        "model": model,
                        "voice": voice or settings.voice.default,
                        "metrics": {
                            "avg_response_ms": (
                                round(sum(latency_samples) / len(latency_samples))
                                if latency_samples
                                else None
                            ),
                            "p50_response_ms": _percentile(latency_samples, 50),
                            "p95_response_ms": _percentile(latency_samples, 95),
                            "min_response_ms": min(latency_samples) if latency_samples else None,
                            "max_response_ms": max(latency_samples) if latency_samples else None,
                            "samples_ms": latency_samples,
                            "eligible_turn_count": eligible,
                            "latency_sample_coverage_pct": coverage_pct,
                            "missing_latency_reasons": missing_latency_reasons,
                            "interruption_stop_ms": interruption_stop_samples,
                            "user_barge_in_count": user_barge_in_count,
                            "agent_interruption_count": state.interruption_count,
                            "premature_agent_response_count": premature_agent_response_count,
                            "duplicate_response_count": state.duplicate_response_count,
                            "reconnect_count": reconnect_count,
                            **timeline,
                        },
                        "turn_metrics": turn_metrics,
                        "language_audit": ({
                            "active_language": state.active_language,
                            "confirmed_language": state.confirmed_language,
                            "switch_count": len(state.language_switch_history),
                        } if employee_ticket else {
                            "current_language": state.current_language,
                            "detected_language": state.detected_language,
                            "active_language": state.active_language,
                            "confirmed_language": state.confirmed_language,
                            "previous_language": state.previous_language,
                            "provisional_language": state.provisional_language,
                            "requested_language": state.requested_language,
                            "pending_language": state.pending_language,
                            "language_confirmation_pending": state.language_confirmation_pending,
                            "customer_language_preference": state.customer_language_preference,
                            "code_switching_preference": state.code_switching_preference,
                            "switches": state.language_switch_history,
                            "preference_history": state.language_preference_history,
                            "context_updates": language_update_events,
                            "leakage_events": state.language_leakage_events,
                            "repeated_ack_events": state.repeated_ack_events,
                        }),
                        "environment": get_environment_config().public_summary(),
                        "turn_ownership": {
                            "conversation_state": state.conversation_state,
                            "user_turn_count": state.user_turn_count,
                            "interruption_count": state.interruption_count,
                            "stale_responses_discarded": state.stale_responses_discarded,
                            "duplicate_ai_turns_blocked": state.duplicate_ai_turns_blocked,
                            "last_turn_assessment": state.last_turn_assessment,
                        },
                        "state": {} if employee_ticket else state.snapshot(),
                        "audio_health": health.summary(),
                        "recovery_events": recovery_events,
                        "has_resumption_handle": bool(resumption_handle),
                        "transcript": [] if employee_ticket else transcript_log,
                        "employee_runtime": ({
                            "workspace_id": str(employee_ticket.workspace_id),
                            "branch_id": str(employee_ticket.branch_id) if employee_ticket.branch_id else None,
                            "employee_id": str(employee_ticket.employee_id),
                            "published_version_id": str(employee_ticket.version_id),
                            "provider": "gemini_live",
                            "model": model,
                            "voice_id": employee_ticket.config["voice_id"],
                            "enabled_tool_ids": list(employee_ticket.config.get("enabled_tools", [])),
                            "direction": employee_ticket.direction,
                            "session_start_result": session_start_result,
                        } if employee_ticket else None),
                    },
                )
        if employee_ticket:
            from server.ws_registry import registry as _ws_registry
            _ws_registry.unregister(ws_registry_key)
        with contextlib.suppress(Exception):
            await ws.close()


web_dir = ROOT / "web"
app.mount("/static", StaticFiles(directory=str(web_dir)), name="static")


@app.get("/admin")
@app.get("/admin/{path:path}")
async def admin_panel(path: str = ""):
    """Serve the independent platform super admin interface."""
    return FileResponse(str(web_dir / "admin.html"))


@app.get("/app")
@app.get("/app/{path:path}")
async def workspace_panel(path: str = ""):
    """Serve the independent authenticated CRM client without changing the call UI."""
    return FileResponse(str(web_dir / "workspace.html"))


@app.get("/")
async def index():
    return FileResponse(str(web_dir / "index.html"))
