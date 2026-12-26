"""Phase 23 — Deterministic RULE_BASED conversation intelligence, mistake detection,
explainable lead scoring, grounding checks & stable A/B experiment bucketing.

Zero paid AI calls; zero heavyweight local models.
Every result explicitly carries analysis_method='RULE_BASED' (never masquerades as LLM understanding).
"""

from __future__ import annotations

import hashlib
import re

INTENT_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("appointment_request", re.compile(r"\b(book|appointment|slot|consult|schedule|repu|kal|naalaiku)\b", re.I)),
    ("appointment_cancellation", re.compile(r"\b(cancel|call off|radd)\b", re.I)),
    ("reschedule_request", re.compile(r"\b(reschedule|postpone|move|change time|change date)\b", re.I)),
    ("pricing_enquiry", re.compile(r"\b(fee|price|cost|charge|rate|entha|kitna|evlo|quote|quotation)\b", re.I)),
    ("availability_enquiry", re.compile(r"\b(available|availability|timing|hours|open|when)\b", re.I)),
    ("complaint", re.compile(r"\b(complaint|bad|worst|disappointed|angry|rude|delay|not happy)\b", re.I)),
    ("followup_request", re.compile(r"\b(call me back|callback|follow up|followup|later)\b", re.I)),
    ("human_assistance", re.compile(r"\b(human|agent|manager|reception|transfer|person)\b", re.I)),
    ("language_change", re.compile(r"\b(telugu|hindi|tamil|english)\s*(lo|mein|me|la|please)?\b", re.I)),
    ("opt_out", re.compile(r"\b(stop messaging|unsubscribe|do not call|opt out|dnc)\b", re.I)),
    ("call_termination", re.compile(r"\b(call cut chey|phone rakhiye|cut pannunga|bye|end the call|disconnect)\b", re.I)),
    ("purchase_interest", re.compile(r"\b(buy|purchase|demo|interested|sign up|order)\b", re.I)),
    ("product_enquiry", re.compile(r"\b(product|service|course|package|plan|mri|scan)\b", re.I)),
]

POSITIVE_RE = re.compile(r"\b(thank|thanks|great|good|happy|wonderful|nice|perfect|helpful|shukriya|nandri)\b", re.I)
NEGATIVE_RE = re.compile(r"\b(bad|worst|frustrated|angry|annoyed|upset|wrong|complaint|terrible|useless|problem)\b", re.I)
ACK_START_RE = re.compile(r"^\s*(?:haa+\s+andi|ji\s+bilkul|of\s+course|certainly|absolutely|sure|okay\s+andi)", re.I)
FAKE_BOOKING_RE = re.compile(r"\b(ysh[-\s]*[a-z0-9]{4,}|appointment\s+confirmed|booking\s+confirmed)\b", re.I)
DOCTOR_COUNT_BAD_RE = re.compile(r"\b(100\+|500\+|1000\+)\s*doctors?\b", re.I)
AM_PM_GUESS_RE = re.compile(r"\b10:10\s*(am|pm)\b", re.I)

DEFAULT_SCORING_WEIGHTS = {
    "purchase_interest": 30,
    "appointment_request": 25,
    "pricing_enquiry": 15,
    "followup_request": 15,
    "product_enquiry": 10,
    "has_explicit_timeline": 10,
    "recency_within_7d": 10,
}


def analyze_transcript(
    turns: list[dict],
    *,
    tool_events: list[dict] | None = None,
    has_committed_booking: bool = False,
    has_task: bool = False,
    has_followup: bool = False,
    requested_language: str | None = None,
) -> dict:
    """Run deterministic RULE_BASED post-conversation analysis with explicit evidence."""
    if not turns:
        return {
            "analysis_method": "INSUFFICIENT_EVIDENCE",
            "analysis_version": "1.0",
            "summary": {"note": "No transcript turns supplied."},
            "intents": [],
            "sentiment": "unknown",
            "quality_score": None,
            "quality_breakdown": {},
            "mistakes": [],
            "grounding": [],
            "missed_opportunities": [],
            "language_audit": {},
        }

    user_texts = [str(t.get("text") or t.get("raw") or "") for t in turns if t.get("role") == "user"]
    asst_texts = [str(t.get("text") or t.get("raw") or "") for t in turns if t.get("role") == "assistant"]
    all_user = " ".join(user_texts)

    # 1. Multi-label intents
    intents = []
    for name, pat in INTENT_PATTERNS:
        m = pat.search(all_user)
        if m:
            intents.append({"intent": name, "evidence": m.group(0), "method": "RULE_BASED"})
    if not intents:
        intents.append({"intent": "unknown", "evidence": "", "method": "RULE_BASED"})

    # 2. Cautious sentiment (never infer psychological/medical traits)
    pos = bool(POSITIVE_RE.search(all_user))
    neg = bool(NEGATIVE_RE.search(all_user))
    sentiment = "mixed" if (pos and neg) else "positive" if pos else "negative" if neg else "neutral"

    # 3. Historical mistake detection
    mistakes = []
    repeated_acks = sum(1 for a in asst_texts if ACK_START_RE.search(a))
    if repeated_acks >= 2:
        mistakes.append({"code": "repeated_acknowledgement", "severity": "MEDIUM", "detail": f"Formulaic acknowledgement opener repeated {repeated_acks} times."})
    if any(FAKE_BOOKING_RE.search(a) for a in asst_texts) and not has_committed_booking:
        mistakes.append({"code": "premature_or_false_booking_claim", "severity": "CRITICAL", "detail": "Assistant claimed a confirmed booking without committed database evidence."})
    if any(DOCTOR_COUNT_BAD_RE.search(a) for a in asst_texts):
        mistakes.append({"code": "unsupported_doctor_count", "severity": "HIGH", "detail": "Assistant cited an unsupported exaggerated doctor count."})
    # Detect bare 10:10 assumed AM/PM
    user_bare_1010 = any(re.search(r"\b10:10\b(?!\s*(?:am|pm))", u, re.I) for u in user_texts)
    if user_bare_1010 and any(AM_PM_GUESS_RE.search(a) for a in asst_texts):
        mistakes.append({"code": "ambiguous_am_pm_assumption", "severity": "HIGH", "detail": "Assistant assumed AM/PM for bare '10:10' without clarification."})
    # Detect ignored termination
    term_idx = next((i for i, t in enumerate(turns) if t.get("role") == "user" and re.search(r"\b(call cut cheyi|phone rakhiye|cut pannunga|bye|end the call)\b", str(t.get("text", "")), re.I)), None)
    if term_idx is not None and any(t.get("role") == "assistant" for t in turns[term_idx + 1:]):
        mistakes.append({"code": "ignored_termination", "severity": "HIGH", "detail": "Assistant continued speaking after caller requested termination."})

    # 4. Factual grounding
    grounding = []
    if any(FAKE_BOOKING_RE.search(a) for a in asst_texts):
        grounding.append({
            "claim": "booking_confirmation",
            "status": "SUPPORTED" if has_committed_booking else "CONTRADICTED",
        })
    if tool_events:
        for ev in tool_events:
            grounding.append({"claim": ev.get("tool_id", "tool"), "status": "SUPPORTED" if ev.get("outcome") == "ok" else "UNVERIFIABLE"})

    # 5. Missed opportunity detection
    intent_names = {i["intent"] for i in intents}
    missed = []
    if "followup_request" in intent_names and not has_followup and not has_task:
        missed.append({"code": "missing_callback_task", "suggestion": "Create a callback follow-up task."})
    if "pricing_enquiry" in intent_names and len(asst_texts) == 0:
        missed.append({"code": "unanswered_pricing_enquiry", "suggestion": "Review pricing knowledge source and respond."})
    if "complaint" in intent_names and not has_task:
        missed.append({"code": "unresolved_complaint", "suggestion": "Create urgent escalation task for human review."})

    # 6. Quality score (honest rubric; penalise verified mistakes, never fake 100 without evidence)
    score = None
    breakdown = {}
    if user_texts and asst_texts:
        base = 100.0
        for m in mistakes:
            base -= 30.0 if m["severity"] == "CRITICAL" else 15.0 if m["severity"] == "HIGH" else 8.0
        score = round(max(0.0, base), 2)
        breakdown = {
            "mistake_penalties": len(mistakes),
            "intent_detected": "unknown" not in intent_names,
            "grounding_checked": len(grounding),
            "coverage": "partial_transcript_only",
        }

    # 7. Language audit
    lang_audit = {
        "requested_language": requested_language,
        "distinct_turn_languages": sorted({str(t.get("language")) for t in turns if t.get("language")}),
        "audible_pronunciation_verified": False,
    }

    return {
        "analysis_method": "RULE_BASED",
        "analysis_version": "1.0",
        "summary": {
            "customer_enquiry": user_texts[0][:240] if user_texts else "",
            "topics": [i["intent"] for i in intents if i["intent"] != "unknown"],
            "turn_count": len(turns),
            "has_committed_booking": has_committed_booking,
            "unresolved_count": len(missed),
        },
        "intents": intents,
        "sentiment": sentiment,
        "quality_score": score,
        "quality_breakdown": breakdown,
        "mistakes": mistakes,
        "grounding": grounding,
        "missed_opportunities": missed,
        "language_audit": lang_audit,
    }


def score_lead(signals: dict, weights: dict | None = None) -> dict:
    """Explainable, configurable, advisory-only lead scoring (zero sensitive traits)."""
    w = weights or DEFAULT_SCORING_WEIGHTS
    total = 0
    reasons = []
    for key, weight in w.items():
        if key in signals and signals[key]:
            total += int(weight)
            reasons.append({"signal": key, "points": int(weight)})
    capped = min(100, max(0, total))
    tier = "high" if capped >= 60 else "medium" if capped >= 30 else "low"
    return {
        "score": capped,
        "tier": tier,
        "advisory_only": True,
        "reasons": reasons,
        "method": "RULE_BASED",
    }


def assign_experiment_variant(experiment_id: str, subject_key: str, traffic_pct: int) -> str:
    """Deterministic SHA-256 bucketing so an active conversation never flips variants."""
    digest = hashlib.sha256(f"{experiment_id}:{subject_key}".encode("utf-8")).hexdigest()
    bucket = int(digest[:8], 16) % 100
    return "candidate" if bucket < int(traffic_pct) else "baseline"
