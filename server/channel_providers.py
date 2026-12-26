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


_SAFE_HTML_TAGS = {
    "p", "br", "b", "strong", "i", "em", "u", "ul", "ol", "li",
    "a", "span", "div", "table", "thead", "tbody", "tr", "th", "td",
    "h1", "h2", "h3", "h4",
}
_VOID_HTML_TAGS = {"br"}
_DROP_CONTENT_TAGS = {"script", "style", "iframe", "object", "embed", "svg", "math"}


def sanitize_html(raw_html: str) -> str:
    """Allowlist HTML parser sanitizer: strips unsafe tags, event handlers, and non-http(s)/mailto URIs."""
    if not raw_html:
        return ""
    from html.parser import HTMLParser
    import urllib.parse

    class _AllowlistSanitizer(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.parts: list[str] = []
            self.drop_depth = 0

        def handle_starttag(self, tag: str, attrs):
            t = tag.lower()
            if t in _DROP_CONTENT_TAGS:
                self.drop_depth += 1
                return
            if self.drop_depth or t not in _SAFE_HTML_TAGS:
                return
            safe_attrs = []
            for k, v in attrs:
                kl = k.lower()
                if kl.startswith("on") or v is None:
                    continue
                if t == "a" and kl == "href":
                    scheme = urllib.parse.urlparse(v.strip()).scheme.lower()
                    if scheme in {"", "http", "https", "mailto"}:
                        safe_attrs.append(f'href="{html.escape(v.strip(), quote=True)}"')
                elif kl in {"title", "alt", "colspan", "rowspan"}:
                    safe_attrs.append(f'{kl}="{html.escape(v, quote=True)}"')
            attr_str = (" " + " ".join(safe_attrs)) if safe_attrs else ""
            self.parts.append(f"<{t}{attr_str}>")

        def handle_endtag(self, tag: str):
            t = tag.lower()
            if t in _DROP_CONTENT_TAGS and self.drop_depth > 0:
                self.drop_depth -= 1
                return
            if self.drop_depth or t not in _SAFE_HTML_TAGS or t in _VOID_HTML_TAGS:
                return
            self.parts.append(f"</{t}>")

        def handle_data(self, data: str):
            if not self.drop_depth:
                self.parts.append(html.escape(data, quote=False))

    parser = _AllowlistSanitizer()
    parser.feed(raw_html)
    parser.close()
    return "".join(parser.parts)
