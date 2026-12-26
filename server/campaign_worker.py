"""Tenant-scoped PostgreSQL campaign worker entry point.

Configure CAMPAIGN_WORKER_WORKSPACE_ID, CAMPAIGN_WORKER_USER_ID and
CAMPAIGN_WORKER_CAMPAIGN_ID. The user must be an active workspace member with
campaigns.execute; the worker uses the normal RLS runtime role.
"""

from __future__ import annotations

import os
import time
from uuid import UUID

from server.database import check_database, make_engine
from server.telephony_api import run_campaign_once


def worker_config():
    try:
        return (UUID(os.environ["CAMPAIGN_WORKER_WORKSPACE_ID"]),
                UUID(os.environ["CAMPAIGN_WORKER_USER_ID"]),
                UUID(os.environ["CAMPAIGN_WORKER_CAMPAIGN_ID"]))
    except (KeyError, ValueError):
        raise RuntimeError("Set valid workspace, active member user and campaign UUID worker settings.") from None


def main():
    workspace_id, user_id, campaign_id = worker_config()
    engine = make_engine(os.getenv("DATABASE_URL", ""))
    try:
        check_database(engine)
        once = os.getenv("CAMPAIGN_WORKER_ONCE", "false").lower() in {"1", "true", "yes"}
        while True:
            result = run_campaign_once(engine, workspace_id, user_id, campaign_id)
            print({"processed": result.get("processed"), "state": result.get("state"),
                   "reason": result.get("reason"),
                   "call_status": result.get("call", {}).get("status") if result.get("call") else None}, flush=True)
            if once or result.get("state") in {"completed", "cancelled", "paused"}:
                return
            time.sleep(2)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
