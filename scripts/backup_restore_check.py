"""Phase 28 — Real backup & restore verification drill using pg_dump + psql on disposable PostgreSQL 17 containers."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _docker(*args: str, input_bytes: bytes | None = None) -> bytes:
    return subprocess.check_output(["docker", *args], input=input_bytes, stderr=subprocess.STDOUT)


def run_drill() -> dict:
    cid_src = _docker(
        "run", "--pull=never", "-d",
        "-e", "POSTGRES_USER=postgres", "-e", "POSTGRES_PASSWORD=testpw", "-e", "POSTGRES_DB=srcdb",
        "-p", "0:5432", "postgres:17-alpine",
    ).decode().strip()
    cid_dst = _docker(
        "run", "--pull=never", "-d",
        "-e", "POSTGRES_USER=postgres", "-e", "POSTGRES_PASSWORD=testpw", "-e", "POSTGRES_DB=dstdb",
        "-p", "0:5432", "postgres:17-alpine",
    ).decode().strip()

    try:
        src_port = _docker("port", cid_src, "5432/tcp").decode().strip().splitlines()[0].split(":")[-1]
        time.sleep(3)
        _docker("exec", cid_src, "psql", "-U", "postgres", "-d", "srcdb", "-c",
                "CREATE ROLE voice_runtime LOGIN PASSWORD 'rtpw' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;")
        _docker("exec", cid_dst, "psql", "-U", "postgres", "-d", "dstdb", "-c",
                "CREATE ROLE voice_runtime LOGIN PASSWORD 'rtpw' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;")

        env = os.environ.copy()
        env["MIGRATION_DATABASE_URL"] = f"postgresql+psycopg://postgres:testpw@127.0.0.1:{src_port}/srcdb"
        subprocess.check_call([str(ROOT / ".venv" / "Scripts" / "alembic.exe"), "upgrade", "head"], cwd=ROOT, env=env)

        # Insert synthetic workspace, user, invoice & wallet entry
        uid = str(uuid4())
        wid = str(uuid4())
        inv_id = str(uuid4())
        _docker("exec", cid_src, "psql", "-U", "postgres", "-d", "srcdb", "-c",
                f"INSERT INTO users (id, email, password_hash, active) VALUES ('{uid}', 'drill@example.com', 'hash', true); "
                f"INSERT INTO workspaces (id, name, active, call_recording_enabled, call_transcript_enabled, call_retention_days, industry, admin_notes) "
                f"VALUES ('{wid}', 'Backup Drill Corp', true, false, false, 30, 'custom', ''); "
                f"INSERT INTO billing_invoices (workspace_id, id, invoice_number, period_start, period_end, currency, subtotal_minor, tax_minor, discount_minor, total_minor, paid_minor, status, is_test_document, business_tax_id, platform_identity, business_identity) "
                f"VALUES ('{wid}', '{inv_id}', 'TEST-DRILL-001', now(), now(), 'INR', 50000, 0, 0, 50000, 0, 'issued', true, '', '{{}}'::jsonb, '{{}}'::jsonb);")

        t0 = time.perf_counter()
        dump = _docker("exec", cid_src, "pg_dump", "-U", "postgres", "-d", "srcdb", "--clean", "--if-exists")
        dump_ms = round((time.perf_counter() - t0) * 1000, 1)

        t1 = time.perf_counter()
        _docker("exec", "-i", cid_dst, "psql", "-U", "postgres", "-d", "dstdb", input_bytes=dump)
        restore_ms = round((time.perf_counter() - t1) * 1000, 1)

        def _count(cid: str, db: str, table: str) -> int:
            out = _docker("exec", cid, "psql", "-U", "postgres", "-d", db, "-tAc", f"SELECT count(*) FROM {table};").decode().strip()
            return int(out)

        tables = ["users", "workspaces", "billing_invoices", "alembic_version"]
        src_counts = {t: _count(cid_src, "srcdb", t) for t in tables}
        dst_counts = {t: _count(cid_dst, "dstdb", t) for t in tables}
        dst_rev = _docker("exec", cid_dst, "psql", "-U", "postgres", "-d", "dstdb", "-tAc", "SELECT version_num FROM alembic_version;").decode().strip()

        ok = (src_counts == dst_counts) and dst_counts["billing_invoices"] == 1
        return {
            "ok": ok,
            "dump_bytes": len(dump),
            "dump_ms": dump_ms,
            "restore_ms": restore_ms,
            "src_counts": src_counts,
            "dst_counts": dst_counts,
            "restored_revision": dst_rev,
        }
    finally:
        subprocess.call(["docker", "rm", "-f", cid_src, cid_dst], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


if __name__ == "__main__":
    import json
    result = run_drill()
    print(json.dumps(result, indent=2))
    sys.exit(0 if result["ok"] else 1)
