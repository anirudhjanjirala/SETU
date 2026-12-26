"""Phase 25 — Distributed coordination: optional Redis status/boundary + PostgreSQL LISTEN/NOTIFY cross-process WebSocket revocation bus."""

from __future__ import annotations

import json
import logging
import os
import select as py_select
import threading
from typing import Any
from uuid import UUID

import psycopg
from sqlalchemy import text
from sqlalchemy.orm import Session

from server.ws_registry import registry as ws_registry

logger = logging.getLogger("voice-agent.coordination")
REVOCATION_CHANNEL = "voice_agent_revocations"


def redis_status() -> dict[str, Any]:
    url = os.getenv("REDIS_URL", "").strip()
    if not url:
        return {
            "status": "UNCONFIGURED",
            "configured": False,
            "note": "REDIS_URL not set. Using PostgreSQL LISTEN/NOTIFY for cross-process coordination.",
        }
    try:
        import redis  # type: ignore
        client = redis.from_url(url, socket_connect_timeout=2, socket_timeout=2)
        client.ping()
        return {"status": "HEALTHY", "configured": True}
    except ImportError:
        return {
            "status": "DEGRADED",
            "configured": True,
            "note": "REDIS_URL is set but the optional 'redis' package is not installed.",
        }
    except Exception as exc:
        return {
            "status": "OFFLINE",
            "configured": True,
            "note": f"Redis unreachable ({type(exc).__name__}).",
        }


def publish_revocation(
    db: Session,
    *,
    scope: str,
    session_digest: str | None = None,
    user_id: str | UUID | None = None,
    workspace_id: str | UUID | None = None,
    keep_session_digest: str | None = None,
    reason: str = "revoked",
) -> None:
    """Publish a cross-process revocation event on PostgreSQL NOTIFY inside the current DB transaction."""
    payload = {
        "scope": scope,
        "session_digest": session_digest,
        "user_id": str(user_id) if user_id else None,
        "workspace_id": str(workspace_id) if workspace_id else None,
        "keep_session_digest": keep_session_digest,
        "reason": reason,
    }
    db.execute(
        text("SELECT pg_notify(:chan, :payload)"),
        {"chan": REVOCATION_CHANNEL, "payload": json.dumps(payload)},
    )


def dispatch_revocation_payload(raw_payload: str) -> int:
    """Apply a received revocation notification to the local WebSocketRegistry."""
    try:
        data = json.loads(raw_payload)
    except Exception:
        return 0
    scope = data.get("scope")
    reason = str(data.get("reason") or "revoked")
    if scope == "session" and data.get("session_digest"):
        return ws_registry.revoke_session(str(data["session_digest"]), reason)
    if scope == "user" and data.get("user_id"):
        return ws_registry.revoke_user(
            UUID(str(data["user_id"])),
            keep_session_digest=data.get("keep_session_digest"),
            reason=reason,
        )
    if scope == "workspace" and data.get("workspace_id"):
        return ws_registry.revoke_workspace(UUID(str(data["workspace_id"])), reason)
    return 0


class PostgresRevocationListener:
    """Background thread listening to PostgreSQL LISTEN/NOTIFY for cross-process WS invalidation."""

    def __init__(self, database_url: str) -> None:
        self._dsn = database_url.replace("postgresql+psycopg://", "postgresql://")
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self.received_events: list[str] = []

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, name="pg-revocation-listener", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=timeout)

    def _run(self) -> None:
        while not self._stop_event.is_set():
            try:
                with psycopg.connect(self._dsn, autocommit=True) as conn:
                    conn.execute(f"LISTEN {REVOCATION_CHANNEL}")
                    while not self._stop_event.is_set():
                        gen = conn.notifies(timeout=0.25, stop_after=1)
                        for notify in gen:
                            self.received_events.append(notify.payload)
                            dispatch_revocation_payload(notify.payload)
            except Exception as exc:
                logger.debug("PG revocation listener reconnecting after %s", type(exc).__name__)
                self._stop_event.wait(0.5)
