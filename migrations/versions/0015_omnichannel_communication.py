"""Phase 19 — Omnichannel Communication schema (inbox, channels, messages, templates, consent, scheduling)."""

from alembic import op

revision = "0015"
down_revision = "0014"


def upgrade():
    op.execute("""
        CREATE TABLE comm_channel_accounts (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            branch_id UUID,
            channel VARCHAR(24) NOT NULL,
            provider VARCHAR(40) NOT NULL DEFAULT 'unconfigured',
            display_name VARCHAR(150) NOT NULL,
            address_ref VARCHAR(180) NOT NULL DEFAULT '',
            connection_status VARCHAR(24) NOT NULL DEFAULT 'UNCONFIGURED',
            capabilities JSONB NOT NULL DEFAULT '{}'::jsonb,
            settings JSONB NOT NULL DEFAULT '{}'::jsonb,
            active BOOLEAN NOT NULL DEFAULT true,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            FOREIGN KEY (workspace_id, branch_id) REFERENCES branches(workspace_id, id) ON DELETE RESTRICT,
            CHECK (channel IN ('whatsapp','sms','email','voice','webchat','internal')),
            CHECK (connection_status IN ('UNCONFIGURED','CONFIGURED','MOCK','SANDBOX','CONNECTED','DEGRADED','DISCONNECTED','PROVIDER_BLOCKED'))
        )
    """)

    op.execute("""
        CREATE TABLE comm_conversations (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            branch_id UUID,
            channel_account_id UUID,
            channel VARCHAR(24) NOT NULL,
            contact_id UUID,
            external_thread_id VARCHAR(180),
            subject VARCHAR(250) NOT NULL DEFAULT '',
            status VARCHAR(24) NOT NULL DEFAULT 'open',
            ownership_state VARCHAR(28) NOT NULL DEFAULT 'UNASSIGNED',
            assigned_employee_id UUID,
            assigned_user_id UUID,
            ai_generation INTEGER NOT NULL DEFAULT 1,
            priority VARCHAR(16) NOT NULL DEFAULT 'normal',
            starred BOOLEAN NOT NULL DEFAULT false,
            unread_count INTEGER NOT NULL DEFAULT 0,
            last_message_at TIMESTAMPTZ,
            last_message_preview VARCHAR(240) NOT NULL DEFAULT '',
            escalation_reason VARCHAR(500),
            labels JSONB NOT NULL DEFAULT '[]'::jsonb,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            FOREIGN KEY (workspace_id, branch_id) REFERENCES branches(workspace_id, id) ON DELETE RESTRICT,
            FOREIGN KEY (workspace_id, contact_id) REFERENCES crm_contacts(workspace_id, id) ON DELETE SET NULL,
            CHECK (channel IN ('whatsapp','sms','email','voice','webchat','internal')),
            CHECK (status IN ('open','pending','resolved','closed')),
            CHECK (ownership_state IN ('UNASSIGNED','AI_ASSIGNED','AI_RESPONDING','HUMAN_REQUESTED','HUMAN_ASSIGNED','HUMAN_ACTIVE','WAITING_FOR_CUSTOMER','RESOLVED','CLOSED')),
            CHECK (priority IN ('low','normal','high','urgent'))
        )
    """)
    op.execute("CREATE INDEX ix_comm_conv_ws_status ON comm_conversations(workspace_id, status, last_message_at DESC)")

    op.execute("""
        CREATE TABLE comm_messages (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            conversation_id UUID NOT NULL,
            branch_id UUID,
            channel VARCHAR(24) NOT NULL,
            direction VARCHAR(16) NOT NULL,
            sender_type VARCHAR(16) NOT NULL,
            sender_id VARCHAR(120),
            provider_message_id VARCHAR(180),
            idempotency_key VARCHAR(160) NOT NULL,
            subject VARCHAR(250) NOT NULL DEFAULT '',
            body TEXT NOT NULL DEFAULT '',
            body_html_sanitized TEXT NOT NULL DEFAULT '',
            attachments JSONB NOT NULL DEFAULT '[]'::jsonb,
            metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
            delivery_status VARCHAR(24) NOT NULL DEFAULT 'queued',
            is_simulated BOOLEAN NOT NULL DEFAULT false,
            ai_generation_id INTEGER,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            UNIQUE (workspace_id, idempotency_key),
            FOREIGN KEY (workspace_id, conversation_id) REFERENCES comm_conversations(workspace_id, id) ON DELETE CASCADE,
            CHECK (direction IN ('inbound','outbound','internal')),
            CHECK (sender_type IN ('customer','ai','human','system')),
            CHECK (delivery_status IN ('draft','queued','sent','delivered','read','failed','provider_blocked','suppressed','cancelled'))
        )
    """)
    op.execute("CREATE INDEX ix_comm_msg_conv ON comm_messages(workspace_id, conversation_id, created_at ASC)")
    op.execute("CREATE UNIQUE INDEX uq_comm_msg_provider ON comm_messages(workspace_id, channel, provider_message_id) WHERE provider_message_id IS NOT NULL")

    op.execute("""
        CREATE TABLE comm_delivery_events (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            message_id UUID NOT NULL,
            event_key VARCHAR(160) NOT NULL,
            status VARCHAR(24) NOT NULL,
            provider_payload JSONB NOT NULL DEFAULT '{}'::jsonb,
            occurred_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            UNIQUE (workspace_id, message_id, event_key),
            FOREIGN KEY (workspace_id, message_id) REFERENCES comm_messages(workspace_id, id) ON DELETE CASCADE
        )
    """)

    op.execute("""
        CREATE TABLE comm_templates (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            name VARCHAR(150) NOT NULL,
            channel VARCHAR(24) NOT NULL,
            category VARCHAR(40) NOT NULL DEFAULT 'transactional',
            language VARCHAR(16) NOT NULL DEFAULT 'en',
            subject VARCHAR(250) NOT NULL DEFAULT '',
            body TEXT NOT NULL,
            variables JSONB NOT NULL DEFAULT '[]'::jsonb,
            approval_status VARCHAR(24) NOT NULL DEFAULT 'draft',
            version INTEGER NOT NULL DEFAULT 1,
            archived BOOLEAN NOT NULL DEFAULT false,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            CHECK (channel IN ('whatsapp','sms','email','voice','webchat')),
            CHECK (category IN ('transactional','promotional','utility','authentication')),
            CHECK (approval_status IN ('draft','pending','approved','rejected','archived'))
        )
    """)

    op.execute("""
        CREATE TABLE comm_scheduled_messages (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            conversation_id UUID NOT NULL,
            contact_id UUID,
            channel VARCHAR(24) NOT NULL,
            category VARCHAR(24) NOT NULL DEFAULT 'transactional',
            body TEXT NOT NULL,
            scheduled_for TIMESTAMPTZ NOT NULL,
            status VARCHAR(24) NOT NULL DEFAULT 'scheduled',
            idempotency_key VARCHAR(160) NOT NULL,
            reason TEXT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            UNIQUE (workspace_id, idempotency_key),
            FOREIGN KEY (workspace_id, conversation_id) REFERENCES comm_conversations(workspace_id, id) ON DELETE CASCADE,
            CHECK (status IN ('scheduled','sent','suppressed','cancelled','failed','provider_blocked'))
        )
    """)
    op.execute("CREATE INDEX ix_comm_sched_due ON comm_scheduled_messages(status, scheduled_for) WHERE status='scheduled'")

    op.execute("""
        CREATE TABLE comm_preferences (
            workspace_id UUID NOT NULL,
            contact_id UUID NOT NULL,
            channel VARCHAR(24) NOT NULL,
            purpose VARCHAR(24) NOT NULL DEFAULT 'transactional',
            status VARCHAR(16) NOT NULL DEFAULT 'unknown',
            source VARCHAR(120) NOT NULL DEFAULT '',
            evidence_ref VARCHAR(180) NOT NULL DEFAULT '',
            consented_at TIMESTAMPTZ,
            withdrawn_at TIMESTAMPTZ,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, contact_id, channel, purpose),
            FOREIGN KEY (workspace_id, contact_id) REFERENCES crm_contacts(workspace_id, id) ON DELETE CASCADE,
            CHECK (channel IN ('whatsapp','sms','email','voice','recording')),
            CHECK (purpose IN ('transactional','promotional','all')),
            CHECK (status IN ('granted','declined','withdrawn','unknown'))
        )
    """)

    op.execute("""
        CREATE TABLE comm_suppression_records (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            contact_id UUID NOT NULL,
            channel VARCHAR(24) NOT NULL,
            reason VARCHAR(240) NOT NULL,
            source VARCHAR(120) NOT NULL DEFAULT '',
            occurred_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            FOREIGN KEY (workspace_id, contact_id) REFERENCES crm_contacts(workspace_id, id) ON DELETE CASCADE
        )
    """)

    tables = (
        "comm_channel_accounts", "comm_conversations", "comm_messages",
        "comm_delivery_events", "comm_templates", "comm_scheduled_messages",
        "comm_preferences", "comm_suppression_records",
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

    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON comm_channel_accounts, comm_conversations, comm_messages, comm_templates, comm_scheduled_messages, comm_preferences TO voice_runtime")
    op.execute("GRANT SELECT, INSERT ON comm_delivery_events, comm_suppression_records TO voice_runtime")


def downgrade():
    for table in (
        "comm_suppression_records", "comm_preferences", "comm_scheduled_messages",
        "comm_templates", "comm_delivery_events", "comm_messages",
        "comm_conversations", "comm_channel_accounts",
    ):
        op.drop_table(table)
