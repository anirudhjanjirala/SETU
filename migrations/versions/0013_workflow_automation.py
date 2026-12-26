"""Phase 18 — Visual Workflow Automation Engine: definitions, versions, runs, jobs, approvals, templates."""

from alembic import op

revision = "0013"
down_revision = "0012"


def upgrade():
    op.execute("""
        CREATE TABLE wf_definitions (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            branch_id UUID,
            name VARCHAR(150) NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            status VARCHAR(20) NOT NULL DEFAULT 'draft',
            trigger_type VARCHAR(60) NOT NULL,
            draft_graph JSONB NOT NULL DEFAULT '{"nodes":[],"edges":[]}'::jsonb,
            draft_revision INTEGER NOT NULL DEFAULT 1,
            current_version_id UUID,
            published_version INTEGER,
            archived BOOLEAN NOT NULL DEFAULT false,
            created_by UUID NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            FOREIGN KEY (workspace_id, branch_id) REFERENCES branches(workspace_id, id) ON DELETE RESTRICT,
            CHECK (status IN ('draft','published','paused','archived'))
        )
    """)

    op.execute("""
        CREATE TABLE wf_versions (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            workflow_id UUID NOT NULL,
            version INTEGER NOT NULL,
            trigger_type VARCHAR(60) NOT NULL,
            graph JSONB NOT NULL,
            created_by UUID NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            UNIQUE (workspace_id, workflow_id, version),
            FOREIGN KEY (workspace_id, workflow_id) REFERENCES wf_definitions(workspace_id, id) ON DELETE CASCADE
        )
    """)

    op.execute("""
        CREATE TABLE wf_runs (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            workflow_id UUID NOT NULL,
            version_id UUID NOT NULL,
            branch_id UUID,
            trigger_event VARCHAR(60) NOT NULL,
            trigger_key VARCHAR(160) NOT NULL,
            payload JSONB NOT NULL DEFAULT '{}'::jsonb,
            status VARCHAR(24) NOT NULL DEFAULT 'running',
            current_node_id VARCHAR(120),
            error_message TEXT,
            started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            ended_at TIMESTAMPTZ,
            PRIMARY KEY (workspace_id, id),
            UNIQUE (workspace_id, workflow_id, trigger_key),
            FOREIGN KEY (workspace_id, workflow_id) REFERENCES wf_definitions(workspace_id, id) ON DELETE CASCADE,
            FOREIGN KEY (workspace_id, version_id) REFERENCES wf_versions(workspace_id, id) ON DELETE RESTRICT,
            CHECK (status IN ('queued','running','waiting','awaiting_approval','completed','failed','cancelled','provider_blocked'))
        )
    """)
    op.execute("CREATE INDEX ix_wf_runs_ws_status ON wf_runs(workspace_id, status, started_at DESC)")

    op.execute("""
        CREATE TABLE wf_node_executions (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            run_id UUID NOT NULL,
            node_id VARCHAR(120) NOT NULL,
            node_type VARCHAR(60) NOT NULL,
            status VARCHAR(24) NOT NULL,
            attempt INTEGER NOT NULL DEFAULT 1,
            input_data JSONB NOT NULL DEFAULT '{}'::jsonb,
            output_data JSONB NOT NULL DEFAULT '{}'::jsonb,
            error_message TEXT,
            idempotency_key VARCHAR(160) NOT NULL,
            started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            ended_at TIMESTAMPTZ,
            PRIMARY KEY (workspace_id, id),
            UNIQUE (workspace_id, run_id, idempotency_key),
            FOREIGN KEY (workspace_id, run_id) REFERENCES wf_runs(workspace_id, id) ON DELETE CASCADE
        )
    """)

    op.execute("""
        CREATE TABLE wf_jobs (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            run_id UUID NOT NULL,
            node_id VARCHAR(120) NOT NULL,
            status VARCHAR(24) NOT NULL DEFAULT 'queued',
            available_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            lease_owner VARCHAR(120),
            lease_expires_at TIMESTAMPTZ,
            attempts INTEGER NOT NULL DEFAULT 0,
            max_attempts INTEGER NOT NULL DEFAULT 3,
            last_error TEXT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            FOREIGN KEY (workspace_id, run_id) REFERENCES wf_runs(workspace_id, id) ON DELETE CASCADE,
            CHECK (status IN ('queued','claimed','completed','failed','dead_letter','cancelled'))
        )
    """)
    op.execute("CREATE INDEX ix_wf_jobs_poll ON wf_jobs(status, available_at) WHERE status IN ('queued','claimed')")

    op.execute("""
        CREATE TABLE wf_approvals (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            run_id UUID NOT NULL,
            workflow_id UUID NOT NULL,
            node_id VARCHAR(120) NOT NULL,
            action_type VARCHAR(60) NOT NULL,
            payload JSONB NOT NULL DEFAULT '{}'::jsonb,
            payload_digest VARCHAR(64) NOT NULL,
            status VARCHAR(20) NOT NULL DEFAULT 'pending',
            decided_by UUID REFERENCES users(id),
            decided_at TIMESTAMPTZ,
            decision_reason TEXT,
            expires_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            FOREIGN KEY (workspace_id, run_id) REFERENCES wf_runs(workspace_id, id) ON DELETE CASCADE,
            CHECK (status IN ('pending','approved','rejected','expired','cancelled'))
        )
    """)

    op.execute("""
        CREATE TABLE wf_events (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            event_type VARCHAR(60) NOT NULL,
            event_key VARCHAR(160) NOT NULL,
            payload JSONB NOT NULL DEFAULT '{}'::jsonb,
            processed BOOLEAN NOT NULL DEFAULT false,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            UNIQUE (workspace_id, event_key),
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE
        )
    """)

    tables = (
        "wf_definitions", "wf_versions", "wf_runs",
        "wf_node_executions", "wf_jobs", "wf_approvals", "wf_events",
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

    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON wf_definitions, wf_runs, wf_node_executions, wf_jobs, wf_approvals, wf_events TO voice_runtime")
    op.execute("GRANT SELECT, INSERT ON wf_versions TO voice_runtime")


def downgrade():
    for table in ("wf_events", "wf_approvals", "wf_jobs", "wf_node_executions", "wf_runs", "wf_versions", "wf_definitions"):
        op.drop_table(table)
