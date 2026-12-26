"""Phase 19 — Channel provider contracts, safe template renderer, SMS segment estimator & HTML sanitiser."""

from __future__ import annotations

import html
import os
import re
from dataclasses import dataclass
from typing import Protocol
from uuid import uuid4

VAR_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_.]+)\s*\}\}")
SCRIPT_TAG_RE = re.compile(r"<\s*(script|iframe|object|embed|style)[^>]*>.*?</\s*\1\s*>", re.IGNORECASE | re.DOTALL)
EVENT_ATTR_RE = re.compile(r"\s+on[a-z]+\s*=\s*(['\"]).*?\1", re.IGNORECASE | re.DOTALL)
JS_HREF_RE = re.compile(r"(href|src)\s*=\s*(['\"])\s*javascript:.*?\2", re.IGNORECASE | re.DOTALL)
GSM7_RE = re.compile(r"^[\x20-\x7E\n\r]*$")


@dataclass(frozen=True)
class SendResult:
    status: str  # 'sent' | 'provider_blocked' | 'failed'
    provider: str
    provider_message_id: str | None
    is_simulated: bool
    reason: str = ""


class ChannelProvider(Protocol):
    name: str
    mode: str

    def send(self, *, channel: str, recipient: str, subject: str, body: str, metadata: dict) -> SendResult: ...


class MockChannelProvider:
    name = "mock"
    mode = "MOCK"

    def send(self, *, channel: str, recipient: str, subject: str, body: str, metadata: dict) -> SendResult:
        return SendResult(
            status="sent",
            provider="mock",
            provider_message_id=f"mock-{channel}-{uuid4().hex[:12]}",
            is_simulated=True,
            reason="Simulated local delivery only (no real message sent).",
        )


class UnconfiguredChannelProvider:
    name = "unconfigured"
    mode = "PROVIDER_BLOCKED"

    def send(self, *, channel: str, recipient: str, subject: str, body: str, metadata: dict) -> SendResult:
        return SendResult(
            status="provider_blocked",
            provider="unconfigured",
            provider_message_id=None,
            is_simulated=False,
            reason=f"Channel '{channel}' has no authorised external provider configured.",
        )


def get_channel_provider(channel_account_status: str | None = None) -> ChannelProvider:
    if (channel_account_status or "").upper() == "MOCK":
        return MockChannelProvider()
    if os.getenv("COMM_PROVIDER_MODE", "unconfigured").strip().lower() == "mock":
        return MockChannelProvider()
    return UnconfiguredChannelProvider()


def render_template(body: str, context: dict[str, str]) -> tuple[str, list[str]]:
    """Safely substitute {{dotted.key}} placeholders; report any unresolved variables."""
    missing: list[str] = []

    def repl(match: re.Match) -> str:
        key = match.group(1)
        if key in context and context[key] is not None and str(context[key]).strip() != "":
            return str(context[key])
        if key not in missing:
            missing.append(key)
        return match.group(0)

    rendered = VAR_RE.sub(repl, body or "")
    return rendered, missing


def estimate_sms_segments(text: str) -> dict:
    """Accurate GSM-7 vs Unicode UCS-2 segment estimation."""
    s = text or ""
    is_ascii = bool(GSM7_RE.match(s))
    single_limit = 160 if is_ascii else 70
    multi_limit = 153 if is_ascii else 67
    length = len(s)
    if length == 0:
        segments = 0
    elif length <= single_limit:
        segments = 1
    else:
        segments = (length + multi_limit - 1) // multi_limit
    return {
        "encoding": "GSM-7" if is_ascii else "UCS-2",
        "characters": length,
        "segments": segments,
        "per_segment_limit": single_limit if segments <= 1 else multi_limit,
    }


def sanitize_html(raw_html: str) -> str:
    """Strip unsafe tags, inline JS handlers, and javascript: URIs from email HTML."""
    if not raw_html:
        return ""
    cleaned = SCRIPT_TAG_RE.sub("", raw_html)
    cleaned = EVENT_ATTR_RE.sub("", cleaned)
    cleaned = JS_HREF_RE.sub("", cleaned)
    # Fallback escape if still contains script-like tokens
    if "<script" in cleaned.lower():
        return html.escape(cleaned)
    return cleaned
