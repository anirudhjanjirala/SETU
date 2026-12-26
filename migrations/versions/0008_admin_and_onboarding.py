"""Phase 11 platform administration and Phase 12 business onboarding schema.

Adds extensible platform roles/permissions, dedicated platform sessions and
login throttling, append-only platform audit, workspace lifecycle metadata,
database-backed feature entitlements, and resumable workspace profiles for
onboarding and branding. Preserves forced PostgreSQL RLS and least privilege.
"""

from alembic import op

revision = "0008"
down_revision = "0007"


def upgrade():
    # --- Phase 11: Platform Roles & Permissions ---
    op.execute("""
        CREATE TABLE platform_role_permissions (
            role VARCHAR NOT NULL REFERENCES platform_roles(name) ON DELETE CASCADE,
            permission VARCHAR NOT NULL,
            PRIMARY KEY (role, permission)
        )
    """)
    op.execute("""
        INSERT INTO platform_roles(name, permission) VALUES
            ('Super Admin', 'platform.access'),
            ('Operations Admin', 'platform.access'),
            ('Support Admin', 'platform.access'),
            ('Finance Admin', 'platform.access'),
            ('Read-only Analyst', 'platform.access')
        ON CONFLICT (name) DO NOTHING
    """)
    all_perms = (
        "platform.access", "platform.dashboard",
        "platform.businesses.read", "platform.businesses.manage",
        "platform.users.read", "platform.users.manage",
        "platform.employees.read", "platform.employees.manage",
        "platform.telephony.read",
        "platform.health.read",
        "platform.features.read", "platform.features.manage",
        "platform.audit.read",
        "platform.settings.read",
    )
    role_map = {
        "Platform Super Admin": all_perms,
        "Super Admin": all_perms,
        "Operations Admin": (
            "platform.access", "platform.dashboard",
            "platform.businesses.read", "platform.businesses.manage",
            "platform.employees.read", "platform.employees.manage",
            "platform.telephony.read", "platform.health.read",
            "platform.audit.read", "platform.settings.read",
        ),
        "Support Admin": (
            "platform.access", "platform.dashboard",
            "platform.businesses.read", "platform.users.read",
            "platform.employees.read", "platform.telephony.read",
            "platform.audit.read",
        ),
        "Finance Admin": (
            "platform.access", "platform.dashboard",
            "platform.businesses.read", "platform.features.read",
            "platform.audit.read",
        ),
        "Read-only Analyst": (
            "platform.access", "platform.dashboard",
            "platform.businesses.read", "platform.employees.read",
            "platform.telephony.read", "platform.health.read",
            "platform.audit.read",
        ),
    }
    for role, perms in role_map.items():
        for perm in perms:
            op.execute(
                f"INSERT INTO platform_role_permissions(role, permission) VALUES ('{role}', '{perm}') ON CONFLICT DO NOTHING"
            )

    op.execute("ALTER TABLE platform_staff ADD COLUMN active BOOLEAN NOT NULL DEFAULT true")
    op.execute("ALTER TABLE platform_staff ADD COLUMN created_at TIMESTAMPTZ NOT NULL DEFAULT now()")

    # Dedicated platform session store (separate from business login_sessions)
    op.execute("""
        CREATE TABLE platform_sessions (
            digest VARCHAR(64) PRIMARY KEY,
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            expires BIGINT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute("CREATE INDEX ix_platform_sessions_user ON platform_sessions(user_id)")
    op.execute("CREATE INDEX ix_platform_sessions_expires ON platform_sessions(expires)")

    # Login throttling for platform admin sign-in
    op.execute("""
        CREATE TABLE platform_login_attempts (
            key VARCHAR(320) PRIMARY KEY,
            failed_count INTEGER NOT NULL DEFAULT 0,
            locked_until BIGINT,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)

    # Append-only platform audit trail
    op.execute("""
        CREATE TABLE platform_audit (
            id UUID PRIMARY KEY,
            occurred_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            actor_id UUID REFERENCES users(id),
            event VARCHAR(120) NOT NULL,
            target_type VARCHAR(60),
            target_id UUID,
            workspace_id UUID REFERENCES workspaces(id),
            reason TEXT,
            details JSONB NOT NULL DEFAULT '{}'::jsonb
        )
    """)
    op.execute("CREATE INDEX ix_platform_audit_time ON platform_audit(occurred_at DESC)")
    op.execute("CREATE INDEX ix_platform_audit_actor ON platform_audit(actor_id)")
    op.execute("CREATE INDEX ix_platform_audit_workspace ON platform_audit(workspace_id)")

    # Workspace lifecycle columns
    op.execute("ALTER TABLE workspaces ADD COLUMN industry VARCHAR(80) NOT NULL DEFAULT 'custom'")
    op.execute("ALTER TABLE workspaces ADD COLUMN suspension_reason TEXT")
    op.execute("ALTER TABLE workspaces ADD COLUMN suspended_at TIMESTAMPTZ")
    op.execute("ALTER TABLE workspaces ADD COLUMN admin_notes TEXT NOT NULL DEFAULT ''")

    # Feature entitlements (global defaults + workspace overrides)
    op.execute("""
        CREATE TABLE feature_defaults (
            feature_key VARCHAR(64) PRIMARY KEY,
            enabled BOOLEAN NOT NULL DEFAULT true,
            description VARCHAR(240) NOT NULL DEFAULT '',
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute("""
        INSERT INTO feature_defaults(feature_key, enabled, description) VALUES
            ('crm', true, 'Universal CRM entities, pipelines, tasks and timelines'),
            ('ai_employees', true, 'Workspace AI employee configuration and releases'),
            ('voice_calls', true, 'Browser/employee voice calling (mock telephony only)'),
            ('campaigns', true, 'Outbound campaign queue and instant-lead webhooks'),
            ('knowledge_base', true, 'Text, FAQ, CSV and JSON knowledge sources'),
            ('recording_retention', true, 'Policy-gated call recording and transcript retention'),
            ('data_export', true, 'Authorised CSV contact exports'),
            ('custom_objects', true, 'Custom CRM objects and dynamic fields'),
            ('future_integrations', false, 'External carrier and connector integrations (not implemented)')
    """)
    op.execute("""
        CREATE TABLE workspace_features (
            workspace_id UUID NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
            feature_key VARCHAR(64) NOT NULL REFERENCES feature_defaults(feature_key) ON DELETE CASCADE,
            enabled BOOLEAN NOT NULL,
            updated_by UUID REFERENCES users(id),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, feature_key)
        )
    """)
    op.execute("ALTER TABLE workspace_features ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE workspace_features FORCE ROW LEVEL SECURITY")
    op.execute("""
        CREATE POLICY tenant_scope ON workspace_features
        USING (workspace_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
        WITH CHECK (workspace_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    """)

    # --- Phase 12: Dynamic Business Onboarding & Personalisation ---
    op.execute("""
        CREATE TABLE workspace_profiles (
            workspace_id UUID PRIMARY KEY REFERENCES workspaces(id) ON DELETE CASCADE,
            category VARCHAR(80) NOT NULL DEFAULT 'general',
            industry VARCHAR(80) NOT NULL DEFAULT 'custom',
            description TEXT NOT NULL DEFAULT '',
            logo_url VARCHAR(500) NOT NULL DEFAULT '',
            brand_color VARCHAR(20) NOT NULL DEFAULT '#116b59',
            accent_color VARCHAR(20) NOT NULL DEFAULT '#d9f1e6',
            website VARCHAR(300) NOT NULL DEFAULT '',
            country VARCHAR(80) NOT NULL DEFAULT '',
            currency VARCHAR(3) NOT NULL DEFAULT 'INR',
            timezone VARCHAR(80) NOT NULL DEFAULT 'Asia/Kolkata',
            default_language VARCHAR(8) NOT NULL DEFAULT 'en',
            contact_email VARCHAR(320) NOT NULL DEFAULT '',
            contact_phone VARCHAR(40) NOT NULL DEFAULT '',
            business_hours JSONB NOT NULL DEFAULT '{}'::jsonb,
            working_days JSONB NOT NULL DEFAULT '["mon","tue","wed","thu","fri","sat"]'::jsonb,
            holidays JSONB NOT NULL DEFAULT '[]'::jsonb,
            departments JSONB NOT NULL DEFAULT '[]'::jsonb,
            objectives JSONB NOT NULL DEFAULT '[]'::jsonb,
            enabled_modules JSONB NOT NULL DEFAULT '["crm","ai_employees","knowledge_base","voice_calls","campaigns"]'::jsonb,
            default_branch_id UUID,
            notification_prefs JSONB NOT NULL DEFAULT '{}'::jsonb,
            onboarding_step INTEGER NOT NULL DEFAULT 1,
            onboarding_completed BOOLEAN NOT NULL DEFAULT false,
            onboarding_completed_at TIMESTAMPTZ,
            applied_template VARCHAR(80),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute("ALTER TABLE workspace_profiles ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE workspace_profiles FORCE ROW LEVEL SECURITY")
    op.execute("""
        CREATE POLICY tenant_scope ON workspace_profiles
        USING (workspace_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
        WITH CHECK (workspace_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    """)

    # --- Narrowly scoped platform RLS policies (never bypasses RLS globally) ---
    platform_read_tables = (
        "workspaces", "memberships", "branches", "workspace_audit",
        "crm_contacts", "ai_employees", "ai_employee_versions",
        "employee_call_records", "employee_call_handoffs",
        "outbound_campaigns", "business_phone_numbers",
        "telephony_call_attempts", "workspace_features", "workspace_profiles",
    )
    for table in platform_read_tables:
        op.execute(f"""
            CREATE POLICY platform_read ON {table} FOR SELECT
            USING (current_setting('app.platform_mode', true) = 'true')
        """)
    for table in ("workspaces", "ai_employees", "workspace_features"):
        op.execute(f"""
            CREATE POLICY platform_manage ON {table} FOR ALL
            USING (current_setting('app.platform_mode', true) = 'true')
            WITH CHECK (current_setting('app.platform_mode', true) = 'true')
        """)

    # --- Least-privilege grants for voice_runtime ---
    op.execute("GRANT SELECT ON platform_role_permissions TO voice_runtime")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON platform_sessions, platform_login_attempts, workspace_features, workspace_profiles TO voice_runtime")
    op.execute("GRANT SELECT, INSERT ON platform_audit TO voice_runtime")
    op.execute("GRANT SELECT, UPDATE ON feature_defaults TO voice_runtime")
    op.execute("GRANT SELECT ON workspace_audit TO voice_runtime")
    op.execute("GRANT UPDATE (active) ON users TO voice_runtime")


def downgrade():
    op.execute("REVOKE UPDATE (active) ON users FROM voice_runtime")
    op.execute("REVOKE SELECT ON workspace_audit FROM voice_runtime")
    platform_read_tables = (
        "workspaces", "memberships", "branches", "workspace_audit",
        "crm_contacts", "ai_employees", "ai_employee_versions",
        "employee_call_records", "employee_call_handoffs",
        "outbound_campaigns", "business_phone_numbers",
        "telephony_call_attempts", "workspace_features", "workspace_profiles",
    )
    for table in ("workspaces", "ai_employees", "workspace_features"):
        op.execute(f"DROP POLICY IF EXISTS platform_manage ON {table}")
    for table in platform_read_tables:
        op.execute(f"DROP POLICY IF EXISTS platform_read ON {table}")
    op.drop_table("workspace_profiles")
    op.drop_table("workspace_features")
    op.drop_table("feature_defaults")
    op.execute("ALTER TABLE workspaces DROP COLUMN admin_notes")
    op.execute("ALTER TABLE workspaces DROP COLUMN suspended_at")
    op.execute("ALTER TABLE workspaces DROP COLUMN suspension_reason")
    op.execute("ALTER TABLE workspaces DROP COLUMN industry")
    op.drop_table("platform_audit")
    op.drop_table("platform_login_attempts")
    op.drop_table("platform_sessions")
    op.execute("ALTER TABLE platform_staff DROP COLUMN created_at")
    op.execute("ALTER TABLE platform_staff DROP COLUMN active")
    op.drop_table("platform_role_permissions")
    op.execute("DELETE FROM platform_roles WHERE name IN ('Super Admin','Operations Admin','Support Admin','Finance Admin','Read-only Analyst')")
