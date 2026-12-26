"""Explicit PostgreSQL mode, checked before serving requests."""

import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session


def database_mode():
    env = os.getenv("APP_ENV", "development").strip().lower()
    mode = os.getenv("DATABASE_MODE", "local").strip().lower()
    if env not in {"development", "testing", "production"} or mode not in {"local", "postgres"}:
        raise RuntimeError("Invalid APP_ENV or DATABASE_MODE.")
    if env == "production" and mode != "postgres":
        raise RuntimeError("Production requires DATABASE_MODE=postgres.")
    return mode


def make_engine(url: str):
    try:
        parsed = make_url(url)
        if parsed.drivername not in {"postgresql", "postgresql+psycopg"} or not parsed.database:
            raise ValueError
        return create_engine(parsed.set(drivername="postgresql+psycopg"), pool_pre_ping=True,
                             hide_parameters=True, connect_args={"connect_timeout": 5})
    except Exception:
        raise RuntimeError("Provide a valid PostgreSQL connection URL.") from None


def check_database(engine):
    with engine.connect() as connection:
        safe = connection.scalar(text("""
            SELECT NOT (rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb)
              AND NOT EXISTS (SELECT FROM pg_auth_members WHERE member = r.oid)
              AND current_user = session_user AND current_user = 'voice_runtime'
              AND NOT has_table_privilege(current_user, 'public.platform_staff', 'INSERT,UPDATE,DELETE')
              AND NOT has_table_privilege(current_user, 'public.role_permissions', 'INSERT,UPDATE,DELETE')
              AND current_setting('row_security') = 'on'
            FROM pg_roles r WHERE rolname = current_user
        """))
        if not safe:
            raise RuntimeError("Use a dedicated unprivileged runtime login with RLS enabled.")
        from server.crm_models import MODELS
        from server.employee_models import MODELS as EMPLOYEE_MODELS
        from server.telephony_models import MODELS as TELEPHONY_MODELS
        tables = ["workspaces", "memberships", "branches", "branch_grants", "workspace_audit"]
        tables.extend(model.__tablename__ for model in MODELS.values())
        tables.extend(model.__tablename__ for model in EMPLOYEE_MODELS)
        tables.extend(model.__tablename__ for model in TELEPHONY_MODELS)
        tables.extend(["workspace_features", "workspace_profiles",
                       "workspace_subscriptions", "subscription_history",
                       "workspace_wallets", "wallet_ledger",
                       "wallet_reservations", "usage_events",
                       "ai_knowledge_versions", "ai_knowledge_chunks",
                       "ai_knowledge_aliases", "ai_knowledge_processing_log",
                       "ops_categories", "ops_catalog_items", "ops_resources",
                       "ops_inventory", "ops_inventory_movements",
                       "ops_booking_settings", "ops_appointments",
                       "ops_appointment_history",
                       "voice_favourites", "employee_voice_profiles",
                       "pronunciation_entries", "customer_memory_entries",
                       "voice_latency_metrics", "voice_test_scenarios",
                       "wf_definitions", "wf_versions", "wf_runs",
                       "wf_node_executions", "wf_jobs", "wf_approvals", "wf_events",
                       "worker_heartbeats", "wf_notifications",
                       "comm_channel_accounts", "comm_conversations", "comm_messages",
                       "comm_delivery_events", "comm_templates", "comm_scheduled_messages",
                       "comm_preferences", "comm_suppression_records",
                       "int_connections", "int_field_mappings", "int_sync_jobs",
                       "int_sync_records", "int_webhooks", "int_webhook_deliveries",
                       "int_calendar_events",
                       "tel_routing_rules", "tel_call_transfers",
                       "tel_capacity_leases", "tel_call_dispositions",
                       "bi_saved_reports", "bi_scheduled_reports", "bi_dashboard_layouts",
                       "intel_analyses", "intel_lead_scoring_rules", "intel_knowledge_gaps",
                       "intel_recommendations", "intel_experiments", "intel_experiment_assignments",
                       "custom_roles", "workspace_role_assignments", "workspace_security_policies",
                       "privacy_consents", "privacy_requests", "privacy_retention_policies",
                       "privacy_retention_runs", "encrypted_objects", "storage_access_audit",
                       "platform_jobs", "capacity_limits", "bi_scheduled_report_runs",
                       "payment_orders", "payment_events", "billing_invoices",
                       "billing_invoice_items", "white_label_configs", "workspace_lifecycle_events"])
        count = connection.scalar(text("""
            SELECT count(*) FROM pg_class
            WHERE relnamespace = 'public'::regnamespace
              AND relname = ANY(:tables)
              AND relrowsecurity AND relforcerowsecurity AND row_security_active(oid)
              AND relowner <> current_user::regrole
        """), {"tables": tables})
        if count != len(tables) or connection.scalar(text("SELECT version_num FROM alembic_version")) != "0022":
            raise RuntimeError("Apply the latest workspace migrations and verify runtime RLS.")


@asynccontextmanager
async def lifespan(app: FastAPI):
    if app.state.mode == "local":
        yield
        return
    db_url = os.getenv("DATABASE_URL", "")
    engine = make_engine(db_url)
    listener = None
    try:
        try:
            check_database(engine)
        except SQLAlchemyError:
            raise RuntimeError("Database unavailable. Check DATABASE_URL, grants and migrations.") from None
        app.state.engine = engine
        try:
            from server.coordination import PostgresRevocationListener
            listener = PostgresRevocationListener(db_url)
            listener.start()
            app.state.revocation_listener = listener
        except Exception:
            listener = None
        yield
    finally:
        if listener is not None:
            listener.stop()
        engine.dispose()


def transaction(request: Request):
    with Session(request.app.state.engine, expire_on_commit=False) as db:
        with db.begin():
            yield db


def scope(db: Session, key: str, value):
    db.execute(text("SELECT set_config(:key, :value, true)"), {"key": key, "value": str(value)})


def health(request: Request):
    if request.app.state.mode == "postgres":
        try:
            check_database(request.app.state.engine)
        except (SQLAlchemyError, RuntimeError):
            return JSONResponse({"status": "unavailable"}, status_code=503)
    return {"status": "ok", "database": request.app.state.mode}

