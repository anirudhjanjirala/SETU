"""Phase 13 — Plans, subscriptions, wallets, immutable ledger, rate versions, and usage metering."""

from alembic import op

revision = "0009"
down_revision = "0008"


def upgrade():
    # Platform finance permissions
    for role in ("Platform Super Admin", "Super Admin", "Finance Admin"):
        for perm in ("platform.finance.read", "platform.finance.manage"):
            op.execute(f"INSERT INTO platform_role_permissions(role, permission) VALUES ('{role}', '{perm}') ON CONFLICT DO NOTHING")
    op.execute("INSERT INTO platform_role_permissions(role, permission) VALUES ('Read-only Analyst', 'platform.finance.read') ON CONFLICT DO NOTHING")

    op.execute("""
        CREATE TABLE subscription_plans (
            id UUID PRIMARY KEY,
            plan_key VARCHAR(64) NOT NULL,
            version INTEGER NOT NULL,
            name VARCHAR(120) NOT NULL,
            category VARCHAR(32) NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            currency VARCHAR(3) NOT NULL DEFAULT 'INR',
            monthly_price_minor BIGINT NOT NULL DEFAULT 0 CHECK (monthly_price_minor >= 0),
            annual_price_minor BIGINT NOT NULL DEFAULT 0 CHECK (annual_price_minor >= 0),
            included_credits NUMERIC(18,4) NOT NULL DEFAULT 0 CHECK (included_credits >= 0),
            limits JSONB NOT NULL DEFAULT '{}'::jsonb,
            entitlements JSONB NOT NULL DEFAULT '{}'::jsonb,
            trial_days INTEGER NOT NULL DEFAULT 0 CHECK (trial_days >= 0),
            active BOOLEAN NOT NULL DEFAULT true,
            archived BOOLEAN NOT NULL DEFAULT false,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (plan_key, version),
            CHECK (category IN ('free','starter','growth','professional','enterprise','custom'))
        )
    """)

    op.execute("""
        CREATE TABLE rate_versions (
            id UUID PRIMARY KEY,
            version_key VARCHAR(64) NOT NULL UNIQUE,
            provider VARCHAR(40) NOT NULL DEFAULT 'gemini_live',
            model_id VARCHAR(100) NOT NULL DEFAULT '',
            voice_id VARCHAR(100) NOT NULL DEFAULT '',
            unit VARCHAR(32) NOT NULL DEFAULT 'minute',
            per_minute_rate NUMERIC(18,4) NOT NULL DEFAULT 0 CHECK (per_minute_rate >= 0),
            per_second_rate NUMERIC(18,4) NOT NULL DEFAULT 0 CHECK (per_second_rate >= 0),
            min_billable_seconds INTEGER NOT NULL DEFAULT 0 CHECK (min_billable_seconds >= 0),
            increment_seconds INTEGER NOT NULL DEFAULT 1 CHECK (increment_seconds >= 1),
            storage_rate_per_gb NUMERIC(18,4) NOT NULL DEFAULT 0 CHECK (storage_rate_per_gb >= 0),
            currency VARCHAR(3) NOT NULL DEFAULT 'INR',
            effective_from TIMESTAMPTZ NOT NULL DEFAULT now(),
            effective_until TIMESTAMPTZ,
            active BOOLEAN NOT NULL DEFAULT true,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)

    op.execute("""
        CREATE TABLE workspace_subscriptions (
            workspace_id UUID PRIMARY KEY REFERENCES workspaces(id) ON DELETE CASCADE,
            id UUID NOT NULL,
            plan_id UUID NOT NULL REFERENCES subscription_plans(id) ON DELETE RESTRICT,
            plan_version INTEGER NOT NULL,
            status VARCHAR(24) NOT NULL,
            billing_cycle VARCHAR(16) NOT NULL DEFAULT 'monthly',
            agreed_price_minor BIGINT NOT NULL DEFAULT 0 CHECK (agreed_price_minor >= 0),
            currency VARCHAR(3) NOT NULL DEFAULT 'INR',
            trial_ends_at TIMESTAMPTZ,
            current_period_start TIMESTAMPTZ NOT NULL DEFAULT now(),
            current_period_end TIMESTAMPTZ,
            grace_ends_at TIMESTAMPTZ,
            cancelled_at TIMESTAMPTZ,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CHECK (status IN ('TRIAL','ACTIVE','PAST_DUE','GRACE_PERIOD','SUSPENDED','CANCELLED','EXPIRED')),
            CHECK (billing_cycle IN ('monthly','annual'))
        )
    """)

    op.execute("""
        CREATE TABLE subscription_history (
            workspace_id UUID NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
            id UUID NOT NULL,
            subscription_id UUID NOT NULL,
            from_status VARCHAR(24),
            to_status VARCHAR(24) NOT NULL,
            plan_id UUID NOT NULL REFERENCES subscription_plans(id) ON DELETE RESTRICT,
            plan_version INTEGER NOT NULL,
            actor_id UUID REFERENCES users(id),
            reason TEXT,
            occurred_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id)
        )
    """)

    op.execute("""
        CREATE TABLE workspace_wallets (
            workspace_id UUID PRIMARY KEY REFERENCES workspaces(id) ON DELETE CASCADE,
            currency VARCHAR(3) NOT NULL DEFAULT 'INR',
            available_credits NUMERIC(18,4) NOT NULL DEFAULT 0 CHECK (available_credits >= 0),
            reserved_credits NUMERIC(18,4) NOT NULL DEFAULT 0 CHECK (reserved_credits >= 0),
            total_added NUMERIC(18,4) NOT NULL DEFAULT 0 CHECK (total_added >= 0),
            total_consumed NUMERIC(18,4) NOT NULL DEFAULT 0 CHECK (total_consumed >= 0),
            promo_credits NUMERIC(18,4) NOT NULL DEFAULT 0 CHECK (promo_credits >= 0),
            low_balance_threshold NUMERIC(18,4) NOT NULL DEFAULT 0 CHECK (low_balance_threshold >= 0),
            credit_expiry_days INTEGER CHECK (credit_expiry_days IS NULL OR credit_expiry_days >= 1),
            daily_spend_limit NUMERIC(18,4) CHECK (daily_spend_limit IS NULL OR daily_spend_limit >= 0),
            monthly_spend_limit NUMERIC(18,4) CHECK (monthly_spend_limit IS NULL OR monthly_spend_limit >= 0),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)

    op.execute("""
        CREATE TABLE wallet_ledger (
            workspace_id UUID NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
            id UUID NOT NULL,
            entry_type VARCHAR(32) NOT NULL,
            amount NUMERIC(18,4) NOT NULL,
            currency VARCHAR(3) NOT NULL DEFAULT 'INR',
            unit VARCHAR(24) NOT NULL DEFAULT 'credits',
            source_ref VARCHAR(160) NOT NULL DEFAULT '',
            idempotency_key VARCHAR(160) NOT NULL,
            actor_id UUID REFERENCES users(id),
            reason TEXT NOT NULL DEFAULT '',
            reversal_of UUID,
            billable BOOLEAN NOT NULL DEFAULT false,
            occurred_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            UNIQUE (workspace_id, idempotency_key),
            CHECK (entry_type IN ('credit_grant','promo_credit','adjustment','refund','reservation','release','settlement','reversal'))
        )
    """)
    op.execute("CREATE INDEX ix_wallet_ledger_time ON wallet_ledger(workspace_id, occurred_at DESC)")

    op.execute("""
        CREATE TABLE wallet_reservations (
            workspace_id UUID NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
            id UUID NOT NULL,
            call_ref VARCHAR(160) NOT NULL,
            amount NUMERIC(18,4) NOT NULL CHECK (amount > 0),
            settled_amount NUMERIC(18,4) CHECK (settled_amount IS NULL OR settled_amount >= 0),
            status VARCHAR(24) NOT NULL DEFAULT 'reserved',
            idempotency_key VARCHAR(160) NOT NULL,
            expires_at TIMESTAMPTZ NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            resolved_at TIMESTAMPTZ,
            PRIMARY KEY (workspace_id, id),
            UNIQUE (workspace_id, idempotency_key),
            CHECK (status IN ('reserved','settled','released','uncertain','expired'))
        )
    """)

    op.execute("""
        CREATE TABLE usage_events (
            workspace_id UUID NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
            id UUID NOT NULL,
            branch_id UUID,
            employee_id UUID,
            resource_ref VARCHAR(160) NOT NULL DEFAULT '',
            metric_key VARCHAR(64) NOT NULL,
            quantity NUMERIC(18,4) NOT NULL CHECK (quantity >= 0),
            unit VARCHAR(24) NOT NULL,
            source VARCHAR(40) NOT NULL,
            pricing_version_id UUID REFERENCES rate_versions(id) ON DELETE RESTRICT,
            billable BOOLEAN NOT NULL DEFAULT false,
            provider_cost_minor BIGINT,
            provider_cost_currency VARCHAR(3),
            idempotency_key VARCHAR(160) NOT NULL,
            measured_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            UNIQUE (workspace_id, idempotency_key),
            CHECK (source IN ('measured','estimated','mock','provider_confirmed'))
        )
    """)
    op.execute("CREATE INDEX ix_usage_events_time ON usage_events(workspace_id, measured_at DESC)")

    tenant_tables = (
        "workspace_subscriptions", "subscription_history",
        "workspace_wallets", "wallet_ledger",
        "wallet_reservations", "usage_events",
    )
    for table in tenant_tables:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"""
            CREATE POLICY tenant_scope ON {table}
            USING (workspace_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
            WITH CHECK (workspace_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
        """)
        op.execute(f"""
            CREATE POLICY platform_manage ON {table} FOR ALL
            USING (current_setting('app.platform_mode', true) = 'true')
            WITH CHECK (current_setting('app.platform_mode', true) = 'true')
        """)

    # Grants: wallet_ledger, subscription_history, usage_events are INSERT/SELECT (immutable)
    op.execute("GRANT SELECT, INSERT, UPDATE ON subscription_plans, rate_versions, workspace_subscriptions, workspace_wallets, wallet_reservations TO voice_runtime")
    op.execute("GRANT SELECT, INSERT ON wallet_ledger, subscription_history, usage_events TO voice_runtime")


def downgrade():
    for table in ("usage_events", "wallet_reservations", "wallet_ledger", "workspace_wallets",
                  "subscription_history", "workspace_subscriptions", "rate_versions", "subscription_plans"):
        op.drop_table(table)
    op.execute("DELETE FROM platform_role_permissions WHERE permission IN ('platform.finance.read','platform.finance.manage')")
