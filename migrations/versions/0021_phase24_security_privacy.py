"""Phase 24 enterprise security, sessions, MFA, custom roles, privacy & encrypted storage.

Revision ID: 0021
Revises: 0020
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None

TENANT_TABLES = [
    "custom_roles",
    "workspace_role_assignments",
    "workspace_security_policies",
    "privacy_consents",
    "privacy_requests",
    "privacy_retention_policies",
    "privacy_retention_runs",
    "encrypted_objects",
    "storage_access_audit",
]

PLATFORM_READ_TABLES = [
    "privacy_retention_policies",
    "privacy_retention_runs",
    "encrypted_objects",
    "storage_access_audit",
    "privacy_requests",
]


def upgrade():
    # --- Alter existing auth tables for rich session metadata & verification ---
    op.add_column("login_sessions", sa.Column("public_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.execute("UPDATE login_sessions SET public_id = gen_random_uuid() WHERE public_id IS NULL")
    op.alter_column("login_sessions", "public_id", nullable=False, server_default=sa.text("gen_random_uuid()"))
    op.create_unique_constraint("uq_login_sessions_public_id", "login_sessions", ["public_id"])
    op.add_column("login_sessions", sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")))
    op.add_column("login_sessions", sa.Column("last_active_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")))
    op.add_column("login_sessions", sa.Column("device_label", sa.String(160), nullable=False, server_default=""))
    op.add_column("login_sessions", sa.Column("user_agent", sa.String(256), nullable=False, server_default=""))
    op.add_column("login_sessions", sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("login_sessions", sa.Column("revoked_reason", sa.String(120), nullable=True))

    op.add_column("platform_sessions", sa.Column("public_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.execute("UPDATE platform_sessions SET public_id = gen_random_uuid() WHERE public_id IS NULL")
    op.alter_column("platform_sessions", "public_id", nullable=False, server_default=sa.text("gen_random_uuid()"))
    op.create_unique_constraint("uq_platform_sessions_public_id", "platform_sessions", ["public_id"])
    op.add_column("platform_sessions", sa.Column("last_active_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")))
    op.add_column("platform_sessions", sa.Column("device_label", sa.String(160), nullable=False, server_default=""))
    op.add_column("platform_sessions", sa.Column("user_agent", sa.String(256), nullable=False, server_default=""))
    op.add_column("platform_sessions", sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("platform_sessions", sa.Column("revoked_reason", sa.String(120), nullable=True))

    op.add_column("users", sa.Column("email_verified", sa.Boolean(), nullable=False, server_default=sa.text("false")))
    op.add_column("users", sa.Column("email_verified_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("users", sa.Column("password_changed_at", sa.DateTime(timezone=True), nullable=True))

    # --- Identity & platform security tables ---
    op.create_table(
        "user_mfa",
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("status", sa.String(24), nullable=False, server_default="disabled"),
        sa.Column("totp_secret_enc", sa.Text(), nullable=True),
        sa.Column("enrolled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("pending_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_step", sa.BigInteger(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )
    op.create_table(
        "user_mfa_recovery_codes",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=False, index=True),
        sa.Column("code_hash", sa.String(128), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )
    op.create_table(
        "user_auth_tokens",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=False, index=True),
        sa.Column("purpose", sa.String(32), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )
    op.create_table(
        "auth_policies",
        sa.Column("policy_key", sa.String(64), primary_key=True),
        sa.Column("scope_type", sa.String(24), nullable=False, server_default="global"),
        sa.Column("config", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("updated_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )
    op.create_table(
        "dev_email_outbox",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("recipient", sa.String(320), nullable=False, index=True),
        sa.Column("purpose", sa.String(40), nullable=False),
        sa.Column("subject", sa.String(200), nullable=False),
        sa.Column("body_preview", sa.Text(), nullable=False, server_default=""),
        sa.Column("token_ref", sa.String(120), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )
    op.create_table(
        "support_access_requests",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("workspaces.id"), nullable=False, index=True),
        sa.Column("requested_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("approved_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("purpose", sa.String(120), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.String(24), nullable=False, server_default="REQUESTED"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )

    # Seed global default auth policy (non-secret operational defaults)
    op.execute("""
        INSERT INTO auth_policies (policy_key, scope_type, config)
        VALUES ('global', 'global', '{"max_failed_attempts": 5, "lockout_seconds": 900, "session_ttl_minutes": 480, "idle_timeout_minutes": 120, "max_active_sessions": 10, "reauth_window_minutes": 15, "recovery_ttl_minutes": 30, "verify_ttl_minutes": 60, "resend_cooldown_seconds": 60, "require_platform_mfa": false}'::jsonb)
        ON CONFLICT (policy_key) DO NOTHING
    """)

    # --- Workspace-scoped tenant tables (RLS enforced) ---
    op.create_table(
        "custom_roles",
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False, server_default=sa.text("gen_random_uuid()")),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("permissions", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("branch_scoped", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("archived", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("workspace_id", "id"),
        sa.UniqueConstraint("workspace_id", "name", name="uq_custom_roles_workspace_name"),
    )
    op.create_table(
        "workspace_role_assignments",
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("custom_role_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("assigned_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("workspace_id", "user_id", "custom_role_id"),
        sa.ForeignKeyConstraint(["workspace_id", "custom_role_id"], ["custom_roles.workspace_id", "custom_roles.id"]),
    )
    op.create_table(
        "workspace_security_policies",
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("workspaces.id"), primary_key=True),
        sa.Column("require_mfa", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("session_ttl_minutes", sa.Integer(), nullable=False, server_default="480"),
        sa.Column("idle_timeout_minutes", sa.Integer(), nullable=False, server_default="120"),
        sa.Column("max_active_sessions", sa.Integer(), nullable=False, server_default="10"),
        sa.Column("reauth_window_minutes", sa.Integer(), nullable=False, server_default="15"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )
    op.create_table(
        "privacy_consents",
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False, server_default=sa.text("gen_random_uuid()")),
        sa.Column("contact_id", postgresql.UUID(as_uuid=True), nullable=True, index=True),
        sa.Column("call_id", sa.String(120), nullable=True, index=True),
        sa.Column("purpose", sa.String(48), nullable=False),
        sa.Column("state", sa.String(24), nullable=False, server_default="UNKNOWN"),
        sa.Column("source", sa.String(64), nullable=False, server_default="staff"),
        sa.Column("evidence", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("recorded_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("workspace_id", "id"),
    )
    op.create_table(
        "privacy_requests",
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False, server_default=sa.text("gen_random_uuid()")),
        sa.Column("request_type", sa.String(24), nullable=False),
        sa.Column("contact_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("subject_label", sa.String(200), nullable=False, server_default=""),
        sa.Column("status", sa.String(24), nullable=False, server_default="SUBMITTED"),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("legal_hold", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("result_summary", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("requested_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("reviewed_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("workspace_id", "id"),
    )
    op.create_table(
        "privacy_retention_policies",
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("workspaces.id"), primary_key=True),
        sa.Column("recordings_days", sa.Integer(), nullable=False, server_default="30"),
        sa.Column("transcripts_days", sa.Integer(), nullable=False, server_default="90"),
        sa.Column("analyses_days", sa.Integer(), nullable=False, server_default="180"),
        sa.Column("exports_days", sa.Integer(), nullable=False, server_default="14"),
        sa.Column("legal_hold_enabled", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("updated_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )
    op.create_table(
        "privacy_retention_runs",
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False, server_default=sa.text("gen_random_uuid()")),
        sa.Column("mode", sa.String(16), nullable=False, server_default="dry_run"),
        sa.Column("status", sa.String(24), nullable=False, server_default="completed"),
        sa.Column("preview_counts", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("deleted_counts", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("error_summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("actor_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("workspace_id", "id"),
    )
    op.create_table(
        "encrypted_objects",
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False, server_default=sa.text("gen_random_uuid()")),
        sa.Column("object_kind", sa.String(32), nullable=False),
        sa.Column("object_ref", sa.String(200), nullable=False, index=True),
        sa.Column("storage_backend", sa.String(32), nullable=False, server_default="encrypted_local"),
        sa.Column("storage_key", sa.String(300), nullable=False),
        sa.Column("key_version", sa.String(24), nullable=False, server_default="v1"),
        sa.Column("sha256_hex", sa.String(64), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("content_type", sa.String(100), nullable=False, server_default="application/octet-stream"),
        sa.Column("retention_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("legal_hold", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("workspace_id", "id"),
    )
    op.create_table(
        "storage_access_audit",
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False, server_default=sa.text("gen_random_uuid()")),
        sa.Column("object_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("actor_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("action", sa.String(32), nullable=False),
        sa.Column("allowed", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("reason", sa.String(120), nullable=False, server_default=""),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("workspace_id", "id"),
    )

    # --- Grants for voice_runtime ---
    op.execute("GRANT UPDATE (email_verified, email_verified_at, password_changed_at) ON users TO voice_runtime")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON user_mfa, user_mfa_recovery_codes, user_auth_tokens, auth_policies, dev_email_outbox, support_access_requests TO voice_runtime")
    op.execute("GRANT UPDATE (expires, last_active_at, device_label, user_agent, revoked_at, revoked_reason) ON login_sessions, platform_sessions TO voice_runtime")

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
        if tbl == "storage_access_audit":
            op.execute(f"GRANT SELECT, INSERT ON {tbl} TO voice_runtime")
        else:
            op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {tbl} TO voice_runtime")


def downgrade():
    for tbl in reversed(TENANT_TABLES):
        op.execute(f"DROP TABLE IF EXISTS {tbl} CASCADE")

    op.execute("DROP TABLE IF EXISTS support_access_requests CASCADE")
    op.execute("DROP TABLE IF EXISTS dev_email_outbox CASCADE")
    op.execute("DROP TABLE IF EXISTS auth_policies CASCADE")
    op.execute("DROP TABLE IF EXISTS user_auth_tokens CASCADE")
    op.execute("DROP TABLE IF EXISTS user_mfa_recovery_codes CASCADE")
    op.execute("DROP TABLE IF EXISTS user_mfa CASCADE")

    op.execute("REVOKE UPDATE (email_verified, email_verified_at, password_changed_at) ON users FROM voice_runtime")
    op.drop_column("users", "password_changed_at")
    op.drop_column("users", "email_verified_at")
    op.drop_column("users", "email_verified")

    for col in ("revoked_reason", "revoked_at", "user_agent", "device_label", "last_active_at"):
        op.drop_column("platform_sessions", col)
    op.drop_constraint("uq_platform_sessions_public_id", "platform_sessions", type_="unique")
    op.drop_column("platform_sessions", "public_id")

    for col in ("revoked_reason", "revoked_at", "user_agent", "device_label", "last_active_at", "created_at"):
        op.drop_column("login_sessions", col)
    op.drop_constraint("uq_login_sessions_public_id", "login_sessions", type_="unique")
    op.drop_column("login_sessions", "public_id")
