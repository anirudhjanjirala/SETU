"""Phase 18 (Part 1.1) — Tenant-scoped polling workflow worker with persistent heartbeats,
atomic SKIP LOCKED job claims, lease expiry, and graceful OFFLINE shutdown.

Run: WORKFLOW_WORKER_WORKSPACE_ID=<uuid> python -m server.workflow_worker
"""

from __future__ import annotations

import os
import signal
import socket
import time
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from server.database import check_database, make_engine, scope
from server.workflow_engine import claim_next_job, execute_run

WORKER_VERSION = "0.14.0"


def worker_workspace_ids() -> list[UUID]:
    raw = os.getenv("WORKFLOW_WORKER_WORKSPACE_IDS", "") or os.getenv("WORKFLOW_WORKER_WORKSPACE_ID", "")
    ids = [part.strip() for part in raw.split(",") if part.strip()]
    if not ids:
        raise RuntimeError("Set WORKFLOW_WORKER_WORKSPACE_ID (or comma-separated WORKFLOW_WORKER_WORKSPACE_IDS).")
    return [UUID(v) for v in ids]


def record_heartbeat(engine, wid: UUID, worker_id: str, status: str, *,
                     active_jobs: int = 0, failed_jobs: int = 0,
                     completed_job: bool = False, started_at: datetime | None = None) -> None:
    now = datetime.now(timezone.utc)
    with Session(engine, expire_on_commit=False) as db, db.begin():
        scope(db, "app.tenant_id", wid)
        queue_depth = int(db.scalar(text("""
            SELECT count(*) FROM wf_jobs WHERE workspace_id=:w AND status='queued'
        """), {"w": wid}) or 0)
        last_done = now if completed_job else None
        db.execute(text("""
            INSERT INTO worker_heartbeats(
                workspace_id, worker_id, worker_type, started_at, last_heartbeat,
                last_completed_job_at, active_jobs, failed_jobs, queue_depth, worker_version, health_status
            ) VALUES (
                :w, :id, 'workflow', COALESCE(:st, now()), now(),
                :done, :act, :fail, :qd, :ver, :hs
            )
            ON CONFLICT (workspace_id, worker_id) DO UPDATE SET
                last_heartbeat=now(),
                last_completed_job_at=COALESCE(:done, worker_heartbeats.last_completed_job_at),
                active_jobs=:act,
                failed_jobs=worker_heartbeats.failed_jobs + :fail,
                queue_depth=:qd,
                health_status=:hs
        """), {
            "w": wid, "id": worker_id, "st": started_at, "done": last_done,
            "act": active_jobs, "fail": failed_jobs, "qd": queue_depth,
            "ver": WORKER_VERSION, "hs": status,
        })


def process_one_for_workspace(engine, wid: UUID, worker_id: str) -> dict | None:
    with Session(engine, expire_on_commit=False) as db, db.begin():
        scope(db, "app.tenant_id", wid)
        claimed = claim_next_job(db, worker_id, workspace_id=wid)
        if not claimed:
            return None
        db.execute(text("""
            UPDATE wf_node_executions SET status='completed', ended_at=now()
            WHERE workspace_id=:w AND run_id=:r AND node_id=:n AND status='waiting'
        """), {"w": wid, "r": claimed["run_id"], "n": claimed["node_id"]})
        result = execute_run(db, wid, claimed["run_id"])
        db.execute(text("UPDATE wf_jobs SET status='completed', updated_at=now() WHERE workspace_id=:w AND id=:i"),
                   {"w": wid, "i": claimed["id"]})
        return {"worker": worker_id, "workspace_id": str(wid), "job_id": str(claimed["id"]), "result": result}


def main():
    worker_id = os.getenv("WORKFLOW_WORKER_ID") or f"{socket.gethostname()}:{os.getpid()}"
    once = os.getenv("WORKFLOW_WORKER_ONCE", "false").lower() in {"1", "true", "yes"}
    ws_ids = worker_workspace_ids()
    started_at = datetime.now(timezone.utc)
    stopping = False

    def _stop(*_):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

    engine = make_engine(os.getenv("DATABASE_URL", ""))
    try:
        check_database(engine)
        for wid in ws_ids:
            record_heartbeat(engine, wid, worker_id, "ONLINE", started_at=started_at)
        while not stopping:
            did_work = False
            for wid in ws_ids:
                try:
                    out = process_one_for_workspace(engine, wid, worker_id)
                    if out:
                        did_work = True
                        record_heartbeat(engine, wid, worker_id, "BUSY", completed_job=True, started_at=started_at)
                        print(out, flush=True)
                    else:
                        record_heartbeat(engine, wid, worker_id, "IDLE", started_at=started_at)
                except Exception as exc:
                    record_heartbeat(engine, wid, worker_id, "DEGRADED", failed_jobs=1, started_at=started_at)
                    print({"worker": worker_id, "workspace_id": str(wid), "error": type(exc).__name__}, flush=True)
            if once:
                return
            if not did_work:
                time.sleep(2)
    finally:
        for wid in ws_ids:
            try:
                record_heartbeat(engine, wid, worker_id, "OFFLINE", started_at=started_at)
            except Exception:
                pass
        engine.dispose()


if __name__ == "__main__":
    main()
