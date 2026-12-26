"""Disposable synthetic fixture server for Phase 14 interactive browser verification.

Creates an isolated postgres:17-alpine container, applies migrations through 0009,
seeds synthetic workspaces (Healthcare/Neha, Construction/Kavya, Education/Priya,
Custom/Aria), a synthetic Platform Super Admin, and a synthetic Business Owner,
then serves on http://127.0.0.1:8765 with mock telephony and no Gemini API key.
"""

from __future__ import annotations

import os
import secrets
import signal
import subprocess
import sys
import time
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
import uvicorn
from argon2 import PasswordHasher
from psycopg import sql
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

PORT = int(os.getenv("FIXTURE_PORT", "8765"))
ADMIN_EMAIL = "admin@example.com"
ADMIN_PASS = "AdminSynthPass123!"
OWNER_EMAIL = "owner@example.com"
OWNER_PASS = "OwnerSynthPass123!"


def docker(*args):
    return subprocess.check_output(["docker", *args], text=True).strip()


def main():
    pg_pass = secrets.token_urlsafe(24)
    rt_pass = secrets.token_urlsafe(24)
    container = docker("run", "--pull=never", "--rm", "-d", "-e", f"POSTGRES_PASSWORD={pg_pass}",
                       "-p", "127.0.0.1::5432", "postgres:17-alpine")
    print(f"[fixture] started postgres container {container[:12]}", flush=True)

    def cleanup(*_):
        print("[fixture] stopping postgres container...", flush=True)
        subprocess.run(["docker", "rm", "-f", container], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        sys.exit(0)

    signal.signal(signal.SIGINT, cleanup)
    signal.signal(signal.SIGTERM, cleanup)

    try:
        address = docker("port", container, "5432/tcp")
        admin_url = f"postgresql://postgres:{pg_pass}@{address}/postgres"
        for _ in range(60):
            try:
                conn = psycopg.connect(admin_url, connect_timeout=2)
                break
            except psycopg.OperationalError:
                time.sleep(0.5)
        else:
            raise RuntimeError("PostgreSQL container did not become ready.")
        with conn:
            conn.execute(sql.SQL("CREATE ROLE voice_runtime LOGIN PASSWORD {}").format(sql.Literal(rt_pass)))
        conn.close()

        rt_url = f"postgresql://voice_runtime:{rt_pass}@{address}/postgres"
        os.environ.update(
            APP_ENV="development",
            DATABASE_MODE="postgres",
            MIGRATION_DATABASE_URL=admin_url,
            DATABASE_URL=rt_url,
            TELEPHONY_PROVIDER="mock",
            TELEPHONY_CALLBACK_SECRET=secrets.token_urlsafe(24),
            GEMINI_API_KEY="",
        )
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT, check=True)

        from server.database import make_engine, scope
        from server.billing import apply_wallet_credit
        from server.billing_models import SubscriptionPlan, WorkspaceSubscription
        from server.crm_models import Contact, Deal, Lead, Pipeline, Stage, Task
        from server.employee_models import Employee, KnowledgeSource
        from server.models import Branch, Membership, User, Workspace
        from server.onboarding import apply_template, ApplyTemplateInput, _get_or_create_profile
        from server.workspaces import Access
        from sqlalchemy.orm import Session

        engine = make_engine(admin_url)
        hasher = PasswordHasher()
        with engine.begin() as c:
            admin_id = uuid4()
            owner_id = uuid4()
            c.execute(text("INSERT INTO users(id, email, password_hash, active) VALUES (:i, :e, :h, true)"),
                      {"i": admin_id, "e": ADMIN_EMAIL, "h": hasher.hash(ADMIN_PASS)})
            c.execute(text("INSERT INTO users(id, email, password_hash, active) VALUES (:i, :e, :h, true)"),
                      {"i": owner_id, "e": OWNER_EMAIL, "h": hasher.hash(OWNER_PASS)})
            c.execute(text("INSERT INTO platform_staff(user_id, role, active) VALUES (:i, 'Platform Super Admin', true)"),
                      {"i": admin_id})
            plan_id = uuid4()
            c.execute(text("""INSERT INTO subscription_plans(
                id, plan_key, version, name, category, description, currency,
                monthly_price_minor, annual_price_minor, included_credits, limits, entitlements, trial_days)
                VALUES (:id, 'growth', 1, 'Growth Plan', 'growth', 'Synthetic plan for verification',
                        'INR', 499900, 4999000, 500.0000, CAST(:limits AS jsonb), CAST('{}' AS jsonb), 14)"""),
                      {"id": plan_id, "limits": '{"max_contacts":10000}'})

        rt_engine = make_engine(rt_url)
        workspaces_spec = [
            ("Yashoda Healthcare Demo", "healthcare", "Neha", "#116b59"),
            ("Apex Construction Demo", "construction", "Kavya", "#2a558c"),
            ("Bright Education Demo", "education", "Priya", "#6941c6"),
            ("Custom Business Demo", "custom", "Aria", "#1e293b"),
        ]
        for ws_name, tpl_key, emp_name, brand in workspaces_spec:
            with Session(rt_engine, expire_on_commit=False) as db, db.begin():
                ws_id = uuid4()
                scope(db, "app.tenant_id", ws_id)
                scope(db, "app.user_id", owner_id)
                ws = Workspace(id=ws_id, name=ws_name, industry=tpl_key)
                db.add(ws)
                db.flush()
                mem = Membership(workspace_id=ws_id, user_id=owner_id, role="Owner", active=True)
                db.add(mem)
                db.flush()
                br = Branch(workspace_id=ws_id, name="Main Branch")
                db.add(br)
                db.flush()
                perms = frozenset(db.scalars(text("SELECT permission FROM role_permissions WHERE role='Owner'")))
                access = Access(ws, mem, perms)
                prof = _get_or_create_profile(db, ws_id)
                prof.brand_color = brand
                prof.description = f"Synthetic {tpl_key} workspace for browser verification."
                apply_template(ApplyTemplateInput(
                    template_key=tpl_key, create_draft_employee=True,
                    employee_name=emp_name, preferred_language="en", supported_languages=["en", "te"],
                ), access, db)
                c1 = Contact(workspace_id=ws_id, branch_id=br.id, name=f"Sample Contact ({tpl_key})",
                             email=f"sample.{tpl_key}@example.com", phone="+919876543210", custom={})
                db.add(c1)
                db.flush()
                pipe = db.query(Pipeline).filter_by(workspace_id=ws_id).first()
                if pipe:
                    st = db.query(Stage).filter_by(workspace_id=ws_id, pipeline_id=pipe.id).order_by(Stage.position).first()
                    if st:
                        db.add(Deal(workspace_id=ws_id, branch_id=br.id, contact_id=c1.id,
                                    pipeline_id=pipe.id, stage_id=st.id, name=f"Sample Deal ({tpl_key})",
                                    value=Decimal("15000.00"), currency="INR", custom={}))
                db.add(Lead(workspace_id=ws_id, branch_id=br.id, contact_id=c1.id,
                            name=f"Sample Lead ({tpl_key})", source="web", status="new", priority="high", custom={}))
                db.add(WorkspaceSubscription(
                    workspace_id=ws_id, plan_id=plan_id, plan_version=1, status="TRIAL",
                    billing_cycle="monthly", agreed_price_minor=499900, currency="INR",
                ))
                apply_wallet_credit(db, ws_id, Decimal("250.0000"), "promo_credit",
                                    f"seed-promo-{ws_id}", actor_id=admin_id, reason="Synthetic test credit")

        engine.dispose()
        rt_engine.dispose()
        print(f"[fixture] READY on http://127.0.0.1:{PORT} (admin={ADMIN_EMAIL}, owner={OWNER_EMAIL})", flush=True)
        from server.main import app
        uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
    finally:
        subprocess.run(["docker", "rm", "-f", container], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


if __name__ == "__main__":
    main()
