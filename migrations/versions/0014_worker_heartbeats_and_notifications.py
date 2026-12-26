"""Part 1.1 Quality Gate — Persistent worker heartbeats & internal workflow notifications."""

from alembic import op

revision = "0014"
down_revision = "0013"


def upgrade():
    op.execute("""
        CREATE TABLE worker_heartbeats (
            workspace_id UUID NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
            worker_id VARCHAR(160) NOT NULL,
            worker_type VARCHAR(40) NOT NULL DEFAULT 'workflow',
            started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            last_heartbeat TIMESTAMPTZ NOT NULL DEFAULT now(),
            last_completed_job_at TIMESTAMPTZ,
            active_jobs INTEGER NOT NULL DEFAULT 0,
            failed_jobs INTEGER NOT NULL DEFAULT 0,
            queue_depth INTEGER NOT NULL DEFAULT 0,
            worker_version VARCHAR(40) NOT NULL DEFAULT '0.14.0',
            health_status VARCHAR(16) NOT NULL DEFAULT 'ONLINE',
            metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
            PRIMARY KEY (workspace_id, worker_id),
            CHECK (health_status IN ('ONLINE','IDLE','BUSY','DEGRADED','STALE','OFFLINE'))
        )
    """)
    op.execute("CREATE INDEX ix_worker_hb_last ON worker_heartbeats(last_heartbeat DESC)")

    op.execute("""
        CREATE TABLE wf_notifications (
            workspace_id UUID NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
            id UUID NOT NULL,
            run_id UUID,
            workflow_id UUID,
            title VARCHAR(180) NOT NULL,
            message TEXT NOT NULL,
            severity VARCHAR(16) NOT NULL DEFAULT 'info',
            read_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            CHECK (severity IN ('info','warning','urgent'))
        )
    """)
    op.execute("CREATE INDEX ix_wf_notifications_ws ON wf_notifications(workspace_id, created_at DESC)")

    for table in ("worker_heartbeats", "wf_notifications"):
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

    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON worker_heartbeats, wf_notifications TO voice_runtime")


def downgrade():
    op.drop_table("wf_notifications")
    op.drop_table("worker_heartbeats")
