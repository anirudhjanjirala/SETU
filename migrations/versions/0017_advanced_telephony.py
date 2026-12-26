"""Phase 21 — Advanced Telephony Operations (routing, 12-state transfers, capacity leases, dispositions)."""

from alembic import op

revision = "0017"
down_revision = "0016"


def upgrade():
    op.execute("""
        CREATE TABLE tel_routing_rules (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            branch_id UUID,
            phone_number_id UUID,
            name VARCHAR(150) NOT NULL,
            language VARCHAR(16) NOT NULL DEFAULT 'any',
            schedule_kind VARCHAR(20) NOT NULL DEFAULT 'business_hours',
            target_kind VARCHAR(20) NOT NULL DEFAULT 'ai_employee',
            target_employee_id UUID,
            target_team VARCHAR(80),
            overflow_rule VARCHAR(80),
            priority INTEGER NOT NULL DEFAULT 100,
            active BOOLEAN NOT NULL DEFAULT true,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            FOREIGN KEY (workspace_id, branch_id) REFERENCES branches(workspace_id, id) ON DELETE RESTRICT,
            CHECK (schedule_kind IN ('business_hours','after_hours','holiday','always')),
            CHECK (target_kind IN ('ai_employee','human_team','queue','voicemail'))
        )
    """)

    op.execute("""
        CREATE TABLE tel_call_transfers (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            call_id UUID,
            mode VARCHAR(12) NOT NULL DEFAULT 'warm',
            state VARCHAR(20) NOT NULL DEFAULT 'REQUESTED',
            target_team VARCHAR(100) NOT NULL DEFAULT 'reception',
            reason VARCHAR(300) NOT NULL DEFAULT '',
            context_summary TEXT NOT NULL DEFAULT '',
            bridge_verified BOOLEAN NOT NULL DEFAULT false,
            is_simulated BOOLEAN NOT NULL DEFAULT true,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE,
            CHECK (mode IN ('warm','cold')),
            CHECK (state IN ('NOT_REQUESTED','REQUESTED','VALIDATING','QUEUED','RINGING','ACCEPTED','BRIDGING','CONNECTED','FAILED','CANCELLED','FALLBACK','COMPLETED'))
        )
    """)

    op.execute("""
        CREATE TABLE tel_capacity_leases (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            scope_key VARCHAR(120) NOT NULL,
            call_ref VARCHAR(120) NOT NULL,
            status VARCHAR(16) NOT NULL DEFAULT 'active',
            lease_expires_at TIMESTAMPTZ NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            released_at TIMESTAMPTZ,
            PRIMARY KEY (workspace_id, id),
            UNIQUE (workspace_id, call_ref),
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE,
            CHECK (status IN ('active','released','expired'))
        )
    """)
    op.execute("CREATE INDEX ix_tel_cap_active ON tel_capacity_leases(workspace_id, scope_key, status, lease_expires_at)")

    op.execute("""
        CREATE TABLE tel_call_dispositions (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            call_id UUID,
            contact_id UUID,
            disposition VARCHAR(36) NOT NULL,
            notes TEXT NOT NULL DEFAULT '',
            recorded_by UUID,
            recorded_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE,
            CHECK (disposition IN (
                'connected','no_answer','busy','failed','interested','not_interested',
                'followup_requested','appointment_requested','appointment_confirmed',
                'wrong_number','do_not_contact','human_assistance_requested'
            ))
        )
    """)

    tables = (
        "tel_routing_rules", "tel_call_transfers",
        "tel_capacity_leases", "tel_call_dispositions",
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

    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON tel_routing_rules, tel_call_transfers, tel_capacity_leases TO voice_runtime")
    op.execute("GRANT SELECT, INSERT ON tel_call_dispositions TO voice_runtime")


def downgrade():
    for table in ("tel_call_dispositions", "tel_capacity_leases", "tel_call_transfers", "tel_routing_rules"):
        op.drop_table(table)
