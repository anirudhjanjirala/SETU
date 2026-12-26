"""Provider-neutral telephony boundary. No real provider is bundled."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
from dataclasses import dataclass
from datetime import datetime, time
from typing import Protocol
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class TelephonyError(RuntimeError):
    pass


class ProviderUnavailable(TelephonyError):
    pass


@dataclass(frozen=True)
class ProviderCall:
    provider_call_id: str
    status: str
    mock: bool


@dataclass(frozen=True)
class InboundCallEvent:
    event_id: str
    provider_call_id: str
    called_e164: str
    caller_e164: str | None = None


@dataclass(frozen=True)
class StatusEvent:
    event_id: str
    provider_call_id: str
    status: str
    opted_out: bool = False
    refused: bool = False
    retryable: bool = False
    failure_category: str | None = None


class TelephonyProvider(Protocol):
    provider_id: str
    mock: bool

    def normalize_inbound(self, payload: dict) -> InboundCallEvent: ...
    def normalize_status(self, payload: dict) -> StatusEvent: ...
    def request_outbound(self, *, idempotency_key: str, from_e164: str, to_e164: str) -> ProviderCall: ...
    def accept_inbound(self, *, provider_call_id: str, called_e164: str) -> ProviderCall: ...
    def verify_callback(self, workspace_id: UUID, raw_body: bytes, signature: str) -> bool: ...
    def connect_media_stream(self, *, provider_call_id: str, workspace_id: UUID,
                             employee_id: UUID, employee_version_id: UUID) -> bool: ...
    def transfer(self, *, provider_call_id: str, destination: str) -> bool: ...
    def terminate(self, *, provider_call_id: str) -> bool: ...


class MockTelephonyProvider:
    """Deterministic test adapter. It never dials, receives, or streams real audio."""

    provider_id = "mock"
    mock = True

    def normalize_inbound(self, payload: dict) -> InboundCallEvent:
        try:
            return InboundCallEvent(str(payload["event_id"]), str(payload["provider_call_id"]),
                                    str(payload["called_e164"]), payload.get("caller_e164"))
        except (KeyError, TypeError):
            raise TelephonyError("Mock inbound event is missing required fields.") from None

    def request_outbound(self, *, idempotency_key: str, from_e164: str, to_e164: str) -> ProviderCall:
        return ProviderCall(f"mock-{uuid4()}", "queued", True)

    def accept_inbound(self, *, provider_call_id: str, called_e164: str) -> ProviderCall:
        return ProviderCall(provider_call_id, "ringing", True)

    def normalize_status(self, payload: dict) -> StatusEvent:
        try:
            return StatusEvent(str(payload["event_id"]), str(payload["provider_call_id"]),
                               str(payload["status"]), payload.get("opt_out") is True,
                               payload.get("refused") is True, payload.get("retryable") is True,
                               str(payload["failure_category"])[:64] if payload.get("failure_category") else None)
        except (KeyError, TypeError):
            raise TelephonyError("Mock status event is missing required fields.") from None

    def verify_callback(self, workspace_id: UUID, raw_body: bytes, signature: str) -> bool:
        secret = os.getenv("TELEPHONY_CALLBACK_SECRET", "")
        if not secret or not signature.startswith("sha256="):
            return False
        message = str(workspace_id).encode() + b"\n" + raw_body
        expected = hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, signature[7:])

    def connect_media_stream(self, *, provider_call_id: str, workspace_id: UUID,
                             employee_id: UUID, employee_version_id: UUID) -> bool:
        return False

    def transfer(self, *, provider_call_id: str, destination: str) -> bool:
        return False

    def terminate(self, *, provider_call_id: str) -> bool:
        return True


def get_provider() -> TelephonyProvider:
    selected = os.getenv("TELEPHONY_PROVIDER", "").strip().lower()
    if selected == "mock":
        return MockTelephonyProvider()
    raise ProviderUnavailable("No real telephony provider or authorised sandbox is configured.")


def calling_window_allows(timezone: str, hours: dict, now: datetime | None = None) -> bool:
    try:
        local = (now or datetime.now(ZoneInfo("UTC"))).astimezone(ZoneInfo(timezone))
    except (ZoneInfoNotFoundError, ValueError):
        return False
    defaults = {"mon": ["09:00", "18:00"], "tue": ["09:00", "18:00"],
                "wed": ["09:00", "18:00"], "thu": ["09:00", "18:00"],
                "fri": ["09:00", "18:00"]}
    config = hours or defaults
    keys = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
    window = config.get(keys[local.weekday()]) if isinstance(config, dict) else None
    if not isinstance(window, list) or len(window) != 2:
        return False
    try:
        opening, closing = (time.fromisoformat(str(value)) for value in window)
    except ValueError:
        return False
    return opening <= local.time().replace(tzinfo=None) < closing


def signature_for_test(workspace_id: UUID, raw_body: bytes, secret: str) -> str:
    """Fixture helper; runtime verifies only signatures generated by the provider."""
    value = hmac.new(secret.encode(), str(workspace_id).encode() + b"\n" + raw_body, hashlib.sha256).hexdigest()
    return "sha256=" + value


def webhook_digest(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()
