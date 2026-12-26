"""Phase 20 — Universal Business Integration Engine schema (connections, mappings, sync, webhooks, calendar sim)."""

from alembic import op

revision = "0016"
down_revision = "0015"


def upgrade():
    op.execute("""
        CREATE TABLE int_connections (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            branch_id UUID,
            connector_key VARCHAR(60) NOT NULL,
            category VARCHAR(40) NOT NULL,
            display_name VARCHAR(150) NOT NULL,
            connection_status VARCHAR(24) NOT NULL DEFAULT 'UNCONFIGURED',
            source_of_truth VARCHAR(20) NOT NULL DEFAULT 'internal',
            config JSONB NOT NULL DEFAULT '{}'::jsonb,
            secret_digest VARCHAR(64),
            last_sync_at TIMESTAMPTZ,
            last_error TEXT,
            version INTEGER NOT NULL DEFAULT 1,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            FOREIGN KEY (workspace_id, branch_id) REFERENCES branches(workspace_id, id) ON DELETE RESTRICT,
            CHECK (connection_status IN ('UNCONFIGURED','CONFIGURED','MOCK','SANDBOX','CONNECTED','DEGRADED','DISCONNECTED','PROVIDER_BLOCKED')),
            CHECK (source_of_truth IN ('internal','external','merge'))
        )
    """)

    op.execute("""
        CREATE TABLE int_field_mappings (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            connection_id UUID,
            name VARCHAR(150) NOT NULL,
            source_object VARCHAR(60) NOT NULL,
            destination_object VARCHAR(60) NOT NULL,
            rules JSONB NOT NULL DEFAULT '[]'::jsonb,
            version INTEGER NOT NULL DEFAULT 1,
            active BOOLEAN NOT NULL DEFAULT true,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE
        )
    """)

    op.execute("""
        CREATE TABLE int_sync_jobs (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            connection_id UUID NOT NULL,
            sync_mode VARCHAR(20) NOT NULL DEFAULT 'incremental',
            direction VARCHAR(16) NOT NULL DEFAULT 'one_way',
            status VARCHAR(20) NOT NULL DEFAULT 'queued',
            cursor_value VARCHAR(240),
            records_processed INTEGER NOT NULL DEFAULT 0,
            records_failed INTEGER NOT NULL DEFAULT 0,
            idempotency_key VARCHAR(160) NOT NULL,
            error_summary TEXT,
            started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            ended_at TIMESTAMPTZ,
            PRIMARY KEY (workspace_id, id),
            UNIQUE (workspace_id, idempotency_key),
            FOREIGN KEY (workspace_id, connection_id) REFERENCES int_connections(workspace_id, id) ON DELETE CASCADE,
            CHECK (status IN ('queued','running','completed','partial','failed','dead_letter','cancelled'))
        )
    """)

    op.execute("""
        CREATE TABLE int_sync_records (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            connection_id UUID NOT NULL,
            object_type VARCHAR(40) NOT NULL,
            external_id VARCHAR(180) NOT NULL,
            internal_id VARCHAR(80),
            status VARCHAR(20) NOT NULL DEFAULT 'synced',
            error_detail TEXT,
            synced_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            UNIQUE (workspace_id, connection_id, object_type, external_id),
            FOREIGN KEY (workspace_id, connection_id) REFERENCES int_connections(workspace_id, id) ON DELETE CASCADE
        )
    """)

    op.execute("""
        CREATE TABLE int_webhooks (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            branch_id UUID,
            name VARCHAR(150) NOT NULL,
            direction VARCHAR(12) NOT NULL DEFAULT 'outgoing',
            target_url VARCHAR(500) NOT NULL DEFAULT '',
            event_subscriptions JSONB NOT NULL DEFAULT '[]'::jsonb,
            secret_digest VARCHAR(64),
            status VARCHAR(16) NOT NULL DEFAULT 'active',
            retry_count INTEGER NOT NULL DEFAULT 0,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE,
            CHECK (direction IN ('incoming','outgoing')),
            CHECK (status IN ('active','paused','dead_letter'))
        )
    """)

    op.execute("""
        CREATE TABLE int_webhook_deliveries (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            webhook_id UUID NOT NULL,
            event_key VARCHAR(160) NOT NULL,
            event_type VARCHAR(60) NOT NULL,
            status VARCHAR(20) NOT NULL DEFAULT 'queued',
            payload_redacted JSONB NOT NULL DEFAULT '{}'::jsonb,
            attempts INTEGER NOT NULL DEFAULT 1,
            last_error TEXT,
            occurred_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            UNIQUE (workspace_id, webhook_id, event_key),
            FOREIGN KEY (workspace_id, webhook_id) REFERENCES int_webhooks(workspace_id, id) ON DELETE CASCADE
        )
    """)

    op.execute("""
        CREATE TABLE int_calendar_events (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            connection_id UUID,
            appointment_id UUID,
            external_event_id VARCHAR(180) NOT NULL,
            title VARCHAR(200) NOT NULL,
            start_at TIMESTAMPTZ NOT NULL,
            end_at TIMESTAMPTZ NOT NULL,
            timezone VARCHAR(80) NOT NULL DEFAULT 'Asia/Kolkata',
            status VARCHAR(20) NOT NULL DEFAULT 'confirmed',
            is_simulated BOOLEAN NOT NULL DEFAULT true,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            UNIQUE (workspace_id, external_event_id),
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE,
            CHECK (status IN ('confirmed','cancelled','tentative'))
        )
    """)

    tables = (
        "int_connections", "int_field_mappings", "int_sync_jobs",
        "int_sync_records", "int_webhooks", "int_webhook_deliveries",
        "int_calendar_events",
    )
    for table in tables:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"""
            CREATE POLICY tenant_scope ON {table}
            USING (workspace_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
            WITH CHECK (workspace_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
        """)
        op.execute(f"""
            CREATE POLICY platform_read ON {table} FOR SELECT
            USING (current_setting('app.platform_mode', true) = 'true')
        """)

    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON int_connections, int_field_mappings, int_sync_jobs, int_sync_records, int_webhooks, int_calendar_events TO voice_runtime")
    op.execute("GRANT SELECT, INSERT ON int_webhook_deliveries TO voice_runtime")


def downgrade():
    for table in (
        "int_calendar_events", "int_webhook_deliveries", "int_webhooks",
        "int_sync_records", "int_sync_jobs", "int_field_mappings", "int_connections",
    ):
        op.drop_table(table)
