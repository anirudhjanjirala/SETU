"""Phase 17 — Deterministic 20-state conversation engine, generation fencing, action consent & latency stats."""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Literal

VoiceState = Literal[
    "IDLE", "CONNECTING", "GREETING", "LISTENING", "CUSTOMER_SPEAKING",
    "CUSTOMER_PAUSED", "CUSTOMER_THINKING", "TURN_COMPLETION_PENDING",
    "LANGUAGE_CONFIRMATION_PENDING", "PROCESSING", "TOOL_EXECUTION",
    "RESPONSE_READY", "AGENT_SPEAKING", "INTERRUPTED", "WAITING_FOR_CUSTOMER",
    "ACTION_CONFIRMATION_PENDING", "HANDOFF_REQUESTED", "CALL_ENDING", "ENDED", "FAILED",
]

ActionConsentState = Literal[
    "DETAILS_PREPARED", "CONFIRMATION_PLAYING", "AWAITING_CUSTOMER_CONFIRMATION",
    "CONFIRMATION_RECEIVED", "ACTION_EXECUTING", "ACTION_CONFIRMED",
    "ACTION_FAILED", "ACTION_CANCELLED", "ACTION_EXPIRED",
]

CAPABILITY_MATRIX = {
    "preferred_voice": "provider_native",
    "barge_in_interruption": "provider_native",
    "vad_endpointing": "provider_native",
    "speaking_pace": "application_enforced",
    "interruption_policy": "application_enforced",
    "silence_handling": "application_enforced",
    "action_confirmation": "application_enforced",
    "language_preference_lock": "application_enforced",
    "allowed_tools": "application_enforced",
    "personality": "prompt_guided",
    "conversation_formality": "prompt_guided",
    "warmth": "prompt_guided",
    "empathy_behaviour": "prompt_guided",
    "response_length": "prompt_guided",
    "pronunciation_dictionary": "prompt_guided",
    "greeting_behaviour": "prompt_guided",
    "closing_behaviour": "prompt_guided",
    "ssml_phonemes": "unsupported",
    "hardware_pitch_control": "unsupported",
    "voice_cloning": "requires_provider",
    "live_audio_preview": "requires_provider",
}

ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    "IDLE": {"CONNECTING", "FAILED", "ENDED"},
    "CONNECTING": {"GREETING", "LISTENING", "FAILED", "ENDED"},
    "GREETING": {"AGENT_SPEAKING", "LISTENING", "INTERRUPTED", "CALL_ENDING", "FAILED"},
    "LISTENING": {"CUSTOMER_SPEAKING", "WAITING_FOR_CUSTOMER", "LANGUAGE_CONFIRMATION_PENDING",
                  "ACTION_CONFIRMATION_PENDING", "PROCESSING", "HANDOFF_REQUESTED", "CALL_ENDING", "ENDED", "FAILED"},
    "CUSTOMER_SPEAKING": {"CUSTOMER_PAUSED", "CUSTOMER_THINKING", "TURN_COMPLETION_PENDING",
                          "INTERRUPTED", "WAITING_FOR_CUSTOMER", "PROCESSING", "CALL_ENDING", "ENDED", "FAILED"},
    "CUSTOMER_PAUSED": {"CUSTOMER_SPEAKING", "CUSTOMER_THINKING", "TURN_COMPLETION_PENDING",
                        "WAITING_FOR_CUSTOMER", "PROCESSING", "LISTENING", "CALL_ENDING", "FAILED"},
    "CUSTOMER_THINKING": {"CUSTOMER_SPEAKING", "WAITING_FOR_CUSTOMER", "TURN_COMPLETION_PENDING",
                          "LISTENING", "CALL_ENDING", "FAILED"},
    "TURN_COMPLETION_PENDING": {"CUSTOMER_SPEAKING", "PROCESSING", "LANGUAGE_CONFIRMATION_PENDING",
                                "WAITING_FOR_CUSTOMER", "LISTENING", "CALL_ENDING", "FAILED"},
    "LANGUAGE_CONFIRMATION_PENDING": {"CUSTOMER_SPEAKING", "PROCESSING", "LISTENING", "AGENT_SPEAKING", "CALL_ENDING", "FAILED"},
    "PROCESSING": {"TOOL_EXECUTION", "RESPONSE_READY", "ACTION_CONFIRMATION_PENDING",
                   "HANDOFF_REQUESTED", "INTERRUPTED", "LISTENING", "CALL_ENDING", "FAILED"},
    "TOOL_EXECUTION": {"PROCESSING", "RESPONSE_READY", "ACTION_CONFIRMATION_PENDING",
                       "HANDOFF_REQUESTED", "INTERRUPTED", "FAILED"},
    "RESPONSE_READY": {"AGENT_SPEAKING", "INTERRUPTED", "CUSTOMER_SPEAKING", "ACTION_CONFIRMATION_PENDING", "CALL_ENDING", "FAILED"},
    "AGENT_SPEAKING": {"LISTENING", "INTERRUPTED", "CUSTOMER_SPEAKING", "ACTION_CONFIRMATION_PENDING",
                       "WAITING_FOR_CUSTOMER", "CALL_ENDING", "ENDED", "FAILED"},
    "INTERRUPTED": {"CUSTOMER_SPEAKING", "LISTENING", "PROCESSING", "CALL_ENDING", "ENDED", "FAILED"},
    "WAITING_FOR_CUSTOMER": {"CUSTOMER_SPEAKING", "LISTENING", "CALL_ENDING", "ENDED", "FAILED"},
    "ACTION_CONFIRMATION_PENDING": {"CUSTOMER_SPEAKING", "TOOL_EXECUTION", "AGENT_SPEAKING", "LISTENING", "INTERRUPTED", "CALL_ENDING", "FAILED"},
    "HANDOFF_REQUESTED": {"CALL_ENDING", "ENDED", "LISTENING", "FAILED"},
    "CALL_ENDING": {"ENDED", "FAILED"},
    "ENDED": set(),
    "FAILED": {"ENDED"},
}

UNFINISHED_CUES_RE = re.compile(
    r"^\s*(?:naaku|oka\s+nimisham|actually\s+nenu|doctor\s+peru|one\s+second|"
    r"let\s+me\s+think|wait|hmm+|aa+|umm+|uh+|ek\s+minute|oru\s+nimisham)"
    r"[.…,\s]*$|(?:\.\.\.|…)\s*$",
    re.IGNORECASE,
)
NEGATED_TERMINATION_RE = re.compile(
    r"\b(?:cut\s+chey+akandi|cut\s+chey+aku|cut\s+mat\s+karo|cut\s+pannadheenga|"
    r"don'?t\s+(?:cut|end|hang\s+up|disconnect)|do\s+not\s+(?:cut|end|hang\s+up|disconnect)|"
    r"pet+ey+akandi|rakho\s+mat)\b",
    re.IGNORECASE,
)
TERMINATION_RE = re.compile(
    r"\b(?:call\s+cut\s+chey(?:andi|i)?|phone\s+pet+ey(?:andi|i)?|call\s+kaat\s+di(?:jiye|o)|"
    r"phone\s+rakhiye|call\s+cut\s+pannunga|end\s+the\s+call|disconnect|hang\s+up|bye)\b",
    re.IGNORECASE,
)
AMBIGUOUS_TIME_RE = re.compile(r"^\s*(\d{1,2})(?::(\d{2}))?\s*$")


def is_unfinished_utterance(text: str) -> bool:
    t = (text or "").strip()
    if not t:
        return True
    return bool(UNFINISHED_CUES_RE.search(t))


def classify_termination(text: str) -> str:
    """Returns 'NEGATED', 'TERMINATE', or 'CONTINUE'."""
    t = (text or "").strip()
    if NEGATED_TERMINATION_RE.search(t):
        return "NEGATED"
    if TERMINATION_RE.search(t):
        return "TERMINATE"
    return "CONTINUE"


def needs_am_pm_clarification(text: str) -> bool:
    m = AMBIGUOUS_TIME_RE.fullmatch((text or "").strip())
    if not m:
        return False
    hour = int(m.group(1))
    return 1 <= hour <= 12


@dataclass
class ActionConsentRecord:
    workspace_id: str
    employee_id: str
    call_id: str
    utterance_id: str
    action_type: str
    canonical_payload: dict
    generation_id: int
    customer_id: str | None = None
    state: ActionConsentState = "DETAILS_PREPARED"
    expires_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc) + timedelta(minutes=3))
    digest: str = ""

    def __post_init__(self):
        encoded = json.dumps({
            "w": self.workspace_id, "e": self.employee_id, "c": self.call_id,
            "cust": self.customer_id or "", "a": self.action_type, "p": self.canonical_payload,
        }, sort_keys=True, separators=(",", ":"))
        self.digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()

    def matches(self, payload: dict) -> bool:
        encoded = json.dumps({
            "w": self.workspace_id, "e": self.employee_id, "c": self.call_id,
            "cust": self.customer_id or "", "a": self.action_type, "p": payload,
        }, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest() == self.digest

    def can_execute(self, *, active_generation: int, is_echo: bool = False,
                    is_stale_turn: bool = False, payload: dict | None = None) -> tuple[bool, str]:
        if is_echo:
            return False, "confirmation_from_assistant_echo_rejected"
        if is_stale_turn:
            return False, "confirmation_from_stale_turn_rejected"
        if self.generation_id != active_generation:
            return False, "confirmation_from_cancelled_generation_rejected"
        if datetime.now(timezone.utc) >= self.expires_at:
            self.state = "ACTION_EXPIRED"
            return False, "confirmation_expired"
        if self.state != "CONFIRMATION_RECEIVED":
            return False, f"invalid_consent_state:{self.state}"
        if payload is not None and not self.matches(payload):
            self.state = "ACTION_CANCELLED"
            return False, "payload_changed_invalidates_confirmation"
        return True, "ok"


@dataclass
class ConversationRuntimeState:
    call_id: str
    workspace_id: str
    employee_id: str
    employee_version_id: str
    branch_id: str | None = None
    active_voice: str = "te-in-csagent-5"
    state: VoiceState = "IDLE"
    turn_id: int = 0
    utterance_id: int = 0
    generation_id: int = 0
    cancelled_generations: set[int] = field(default_factory=set)
    playback_id: int = 0
    committed_output_language: str = "te"
    previous_output_language: str = "te"
    detected_input_language: str = "te"
    requested_output_language: str | None = None
    pending_language_confirmation: str | None = None
    language_preference_source: str = "default"
    customer_turn_ownership: bool = False
    assistant_turn_ownership: bool = False
    current_intent: str | None = None
    collected_entities: dict = field(default_factory=dict)
    confirmed_entities: dict = field(default_factory=dict)
    pending_action: ActionConsentRecord | None = None
    silence_prompts_sent: int = 0
    termination_requested: bool = False
    executed_idempotency_keys: set[str] = field(default_factory=set)

    def transition(self, target: VoiceState) -> None:
        if target == self.state:
            return
        allowed = ALLOWED_TRANSITIONS.get(self.state, set())
        if target not in allowed:
            raise ValueError(f"Invalid voice state transition: {self.state} -> {target}")
        self.state = target
        self.customer_turn_ownership = target in {"CUSTOMER_SPEAKING", "CUSTOMER_PAUSED", "CUSTOMER_THINKING", "WAITING_FOR_CUSTOMER"}
        self.assistant_turn_ownership = target in {"AGENT_SPEAKING", "GREETING"}

    def start_generation(self) -> int:
        self.generation_id += 1
        return self.generation_id

    def interrupt(self) -> int:
        self.cancelled_generations.add(self.generation_id)
        self.playback_id += 1
        self.silence_prompts_sent = 0
        if self.state not in {"ENDED", "CALL_ENDING", "INTERRUPTED"}:
            self.transition("INTERRUPTED")
        return self.generation_id

    def accept_generation(self, gen_id: int) -> bool:
        return gen_id == self.generation_id and gen_id not in self.cancelled_generations

    def should_admit_assistant_audio(self, gen_id: int) -> bool:
        return (
            not self.customer_turn_ownership
            and not self.termination_requested
            and self.accept_generation(gen_id)
        )

    def request_language_switch(self, target: str, *, explicit: bool) -> str:
        if explicit:
            self.previous_output_language = self.committed_output_language
            self.committed_output_language = target
            self.requested_output_language = target
            self.pending_language_confirmation = None
            self.language_preference_source = "explicit_customer_request"
            return "switched"
        if target == self.committed_output_language:
            return "unchanged"
        self.pending_language_confirmation = target
        return "confirmation_pending"

    def resolve_language_confirmation(self, accepted: bool) -> str:
        target = self.pending_language_confirmation
        self.pending_language_confirmation = None
        if accepted and target:
            self.previous_output_language = self.committed_output_language
            self.committed_output_language = target
            self.language_preference_source = "confirmed_switch"
            return "switched"
        return "retained"

    def cleanup(self) -> None:
        self.cancelled_generations.add(self.generation_id)
        self.pending_action = None
        if self.state != "ENDED":
            self.state = "ENDED"
        self.customer_turn_ownership = False
        self.assistant_turn_ownership = False


def compute_latency_percentiles(samples: list[float | None]) -> dict:
    valid = sorted(float(s) for s in samples if s is not None and math.isfinite(float(s)) and float(s) >= 0)
    invalid = len(samples) - len(valid)
    if not valid:
        return {"count": 0, "invalid_count": invalid, "avg": None, "max": None,
                "p50": None, "p90": None, "p95": None, "p99": None}

    def pct(p: float) -> float:
        idx = min(len(valid) - 1, max(0, int(round((p / 100.0) * (len(valid) - 1)))))
        return round(valid[idx], 2)

    return {
        "count": len(valid),
        "invalid_count": invalid,
        "avg": round(sum(valid) / len(valid), 2),
        "max": round(valid[-1], 2),
        "p50": pct(50),
        "p90": pct(90),
        "p95": pct(95),
        "p99": pct(99),
    }
