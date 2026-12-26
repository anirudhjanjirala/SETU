"""In-process active WebSocket registry & DB revalidation for immediate revocation.

Designed with clean interfaces so Phase 25 can plug in Redis/PostgreSQL LISTEN-NOTIFY
for multi-worker fan-out without changing call handlers.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Awaitable, Callable
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from server.models import BranchGrant, LoginSession, Membership, User, Workspace

logger = logging.getLogger("voice-agent.ws-registry")

CloseCallback = Callable[[str], Awaitable[None]]


@dataclass
class ActiveWsEntry:
    user_id: UUID
    session_digest: str
    workspace_id: UUID
    close_cb: CloseCallback
    registered_at: float = field(default_factory=time.time)


class WebSocketRegistry:
    def __init__(self) -> None:
        self._entries: dict[int, ActiveWsEntry] = {}

    def register(self, key: int, user_id: UUID, session_digest: str, workspace_id: UUID, close_cb: CloseCallback) -> None:
        self._entries[key] = ActiveWsEntry(
            user_id=user_id,
            session_digest=session_digest,
            workspace_id=workspace_id,
            close_cb=close_cb,
        )

    def unregister(self, key: int) -> None:
        self._entries.pop(key, None)

    def active_count(self) -> int:
        return len(self._entries)

    def _schedule_close(self, entry: ActiveWsEntry, reason: str) -> None:
        try:
            loop = asyncio.get_running_loop()
            loop.create_task(self._safe_close(entry, reason))
        except RuntimeError:
            pass

    async def _safe_close(self, entry: ActiveWsEntry, reason: str) -> None:
        try:
            await entry.close_cb(reason)
        except Exception:
            logger.debug("WS close callback error during revocation (%s)", reason)

    def revoke_session(self, session_digest: str, reason: str = "session_revoked") -> int:
        targets = [e for e in self._entries.values() if e.session_digest == session_digest]
        for entry in targets:
            self._schedule_close(entry, reason)
        return len(targets)

    def revoke_user(self, user_id: UUID, *, keep_session_digest: str | None = None, reason: str = "user_revoked") -> int:
        targets = [
            e for e in self._entries.values()
            if e.user_id == user_id and (keep_session_digest is None or e.session_digest != keep_session_digest)
        ]
        for entry in targets:
            self._schedule_close(entry, reason)
        return len(targets)

    def revoke_workspace(self, workspace_id: UUID, reason: str = "workspace_suspended") -> int:
        targets = [e for e in self._entries.values() if e.workspace_id == workspace_id]
        for entry in targets:
            self._schedule_close(entry, reason)
        return len(targets)


registry = WebSocketRegistry()


def revalidate_ws_auth(
    engine,
    *,
    user_id: UUID,
    session_digest: str,
    workspace_id: UUID,
    branch_id: UUID | None = None,
) -> tuple[bool, str]:
    """Check DB that session, user, workspace, membership, and branch remain authorized."""
    now = int(time.time())
    with Session(engine) as db:
        from server.database import scope
        session = db.get(LoginSession, session_digest)
        if not session or session.revoked_at is not None or session.expires <= now:
            return False, "session_revoked_or_expired"
        if session.user_id != user_id:
            return False, "session_mismatch"
        user = db.get(User, user_id)
        if not user or not user.active:
            return False, "account_disabled"
        scope(db, "app.user_id", user_id)
        scope(db, "app.tenant_id", workspace_id)
        ws = db.get(Workspace, workspace_id)
        if not ws or not ws.active:
            return False, "workspace_suspended"
        mem = db.get(Membership, (workspace_id, user_id))
        if not mem or not mem.active:
            return False, "membership_revoked"
        if branch_id and mem.role not in {"Owner", "Admin"}:
            if not db.get(BranchGrant, (workspace_id, user_id, branch_id)):
                return False, "branch_access_revoked"
    return True, "ok"
