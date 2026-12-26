"""Phase 25 & 26: durable job platform, capacity limits, operational alerts, report runs, payment simulator, PDF invoices, white-label branding & workspace lifecycle.

Revision ID: 0022
Revises: 0021
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None

TENANT_TABLES = [
    "platform_jobs",
    "capacity_limits",
    "bi_scheduled_report_runs",
    "payment_orders",
    "payment_events",
    "billing_invoices",
    "billing_invoice_items",
    "white_label_configs",
    "workspace_lifecycle_events",
]

PLATFORM_READ_TABLES = [
    "platform_jobs",
    "capacity_limits",
    "payment_orders",
    "billing_invoices",
    "workspace_lifecycle_events",
]


def upgrade():
    # --- Phase 25: Unified durable background job platform ---
    op.create_table(
        "platform_jobs",
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False, server_default=sa.text("gen_random_uuid()")),
        sa.Column("job_type", sa.String(64), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False, server_default="100"),
        sa.Column("status", sa.String(24), nullable=False, server_default="queued"),
        sa.Column("payload", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("result", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("idempotency_key", sa.String(160), nullable=False),
        sa.Column("run_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("locked_by", sa.String(120), nullable=True),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("workspace_id", "id"),
        sa.UniqueConstraint("workspace_id", "idempotency_key", name="uq_platform_jobs_ws_idem"),
    )
    op.create_index("ix_platform_jobs_poll", "platform_jobs", ["status", "run_at", "priority"])

    op.create_table(
        "capacity_limits",
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False, server_default=sa.text("gen_random_uuid()")),
        sa.Column("scope_type", sa.String(32), nullable=False),
        sa.Column("scope_ref", sa.String(120), nullable=False, server_default="default"),
        sa.Column("max_concurrent", sa.Integer(), nullable=False, server_default="5"),
        sa.Column("max_per_minute", sa.Integer(), nullable=False, server_default="60"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("workspace_id", "id"),
        sa.UniqueConstraint("workspace_id", "scope_type", "scope_ref", name="uq_capacity_limits_scope"),
    )

    op.create_table(
        "operational_alerts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("severity", sa.String(16), nullable=False, server_default="info"),
        sa.Column("source", sa.String(64), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("details", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("status", sa.String(24), nullable=False, server_default="open"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_table(
        "bi_scheduled_report_runs",
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False, server_default=sa.text("gen_random_uuid()")),
        sa.Column("schedule_id", postgresql.UUID(as_uuid=True), nullable=False, index=True),
        sa.Column("report_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="completed"),
        sa.Column("export_format", sa.String(16), nullable=False, server_default="csv"),
        sa.Column("row_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("error_summary", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("workspace_id", "id"),
    )

    # Justified performance indexes on Phase 24 tables
    op.create_index("ix_login_sessions_active", "login_sessions", ["user_id", "revoked_at", "expires"])
    op.create_index("ix_privacy_consents_lookup", "privacy_consents", ["workspace_id", "call_id", "purpose"])
    op.create_index("ix_encrypted_objects_retention", "encrypted_objects", ["workspace_id", "deleted_at", "retention_expires_at"])

    # --- Phase 26: Payments, PDF Invoices, White-Label Branding & Workspace Lifecycle ---
    op.create_table(
        "payment_orders",
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False, server_default=sa.text("gen_random_uuid()")),
        sa.Column("provider", sa.String(32), nullable=False, server_default="simulator"),
        sa.Column("provider_order_id", sa.String(160), nullable=False),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False, server_default="INR"),
        sa.Column("credits_to_grant", sa.Numeric(18, 4), nullable=False, server_default="0"),
        sa.Column("status", sa.String(24), nullable=False, server_default="created"),
        sa.Column("idempotency_key", sa.String(160), nullable=False),
        sa.Column("is_simulated", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("meta", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("workspace_id", "id"),
        sa.UniqueConstraint("workspace_id", "idempotency_key", name="uq_payment_orders_ws_idem"),
    )

    op.create_table(
        "payment_events",
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False, server_default=sa.text("gen_random_uuid()")),
        sa.Column("order_id", postgresql.UUID(as_uuid=True), nullable=False, index=True),
        sa.Column("provider_event_id", sa.String(160), nullable=False),
        sa.Column("event_type", sa.String(48), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("workspace_id", "id"),
        sa.UniqueConstraint("workspace_id", "provider_event_id", name="uq_payment_events_dedup"),
    )

    op.create_table(
        "billing_invoices",
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False, server_default=sa.text("gen_random_uuid()")),
        sa.Column("invoice_number", sa.String(64), nullable=False),
        sa.Column("period_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("period_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False, server_default="INR"),
        sa.Column("subtotal_minor", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("tax_minor", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("discount_minor", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("total_minor", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("paid_minor", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(24), nullable=False, server_default="issued"),
        sa.Column("is_test_document", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("business_tax_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("platform_identity", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("business_identity", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("workspace_id", "id"),
        sa.UniqueConstraint("workspace_id", "invoice_number", name="uq_billing_invoices_num"),
    )

    op.create_table(
        "billing_invoice_items",
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False, server_default=sa.text("gen_random_uuid()")),
        sa.Column("invoice_id", postgresql.UUID(as_uuid=True), nullable=False, index=True),
        sa.Column("description", sa.String(240), nullable=False),
        sa.Column("quantity", sa.Numeric(18, 4), nullable=False, server_default="1"),
        sa.Column("unit_price_minor", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("item_type", sa.String(32), nullable=False, server_default="subscription"),
        sa.PrimaryKeyConstraint("workspace_id", "id"),
        sa.ForeignKeyConstraint(["workspace_id", "invoice_id"], ["billing_invoices.workspace_id", "billing_invoices.id"]),
    )

    op.create_table(
        "white_label_configs",
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("workspaces.id"), primary_key=True),
        sa.Column("display_name", sa.String(160), nullable=False, server_default=""),
        sa.Column("logo_url", sa.String(500), nullable=False, server_default=""),
        sa.Column("favicon_url", sa.String(500), nullable=False, server_default=""),
        sa.Column("primary_color", sa.String(20), nullable=False, server_default="#116b59"),
        sa.Column("secondary_color", sa.String(20), nullable=False, server_default="#d9f1e6"),
        sa.Column("theme_default", sa.String(16), nullable=False, server_default="system"),
        sa.Column("invoice_brand_name", sa.String(160), nullable=False, server_default=""),
        sa.Column("report_brand_name", sa.String(160), nullable=False, server_default=""),
        sa.Column("comm_brand_name", sa.String(160), nullable=False, server_default=""),
        sa.Column("support_email", sa.String(320), nullable=False, server_default=""),
        sa.Column("support_phone", sa.String(40), nullable=False, server_default=""),
        sa.Column("custom_domain", sa.String(255), nullable=False, server_default=""),
        sa.Column("custom_domain_status", sa.String(32), nullable=False, server_default="unconfigured"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )

    op.create_table(
        "workspace_lifecycle_events",
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False, server_default=sa.text("gen_random_uuid()")),
        sa.Column("from_state", sa.String(32), nullable=False, server_default=""),
        sa.Column("to_state", sa.String(32), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("actor_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("workspace_id", "id"),
    )

    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON operational_alerts TO voice_runtime")

    for tbl in TENANT_TABLES:
        op.execute(f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {tbl} FORCE ROW LEVEL SECURITY")
        op.execute(f"""
            CREATE POLICY {tbl}_tenant ON {tbl}
            USING (workspace_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
            WITH CHECK (workspace_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
        """)
        if tbl in PLATFORM_READ_TABLES:
            op.execute(f"""
                CREATE POLICY {tbl}_platform_read ON {tbl}
                FOR SELECT
                USING (current_setting('app.platform_mode', true) = 'true')
            """)
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {tbl} TO voice_runtime")


def downgrade():
    for tbl in reversed(TENANT_TABLES):
        op.execute(f"DROP TABLE IF EXISTS {tbl} CASCADE")
    op.drop_index("ix_encrypted_objects_retention", table_name="encrypted_objects")
    op.drop_index("ix_privacy_consents_lookup", table_name="privacy_consents")
    op.drop_index("ix_login_sessions_active", table_name="login_sessions")
    op.execute("DROP TABLE IF EXISTS operational_alerts CASCADE")
