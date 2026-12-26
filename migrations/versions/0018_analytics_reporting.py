"""Phase 22 — Business Intelligence, Custom Saved Reports & Scheduled Reports schema."""

from alembic import op

revision = "0018"
down_revision = "0017"


def upgrade():
    op.execute("""
        CREATE TABLE bi_saved_reports (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            branch_id UUID,
            name VARCHAR(150) NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            data_source VARCHAR(40) NOT NULL,
            dimensions JSONB NOT NULL DEFAULT '[]'::jsonb,
            measures JSONB NOT NULL DEFAULT '[]'::jsonb,
            filters JSONB NOT NULL DEFAULT '{}'::jsonb,
            chart_type VARCHAR(24) NOT NULL DEFAULT 'table',
            visibility VARCHAR(20) NOT NULL DEFAULT 'workspace',
            archived BOOLEAN NOT NULL DEFAULT false,
            created_by UUID REFERENCES users(id),
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            FOREIGN KEY (workspace_id, branch_id) REFERENCES branches(workspace_id, id) ON DELETE RESTRICT,
            CHECK (data_source IN ('contacts','leads','deals','calls','appointments','campaigns','messages','workflows','usage')),
            CHECK (chart_type IN ('table','bar','line','area','funnel','donut')),
            CHECK (visibility IN ('workspace','private','admins'))
        )
    """)

    op.execute("""
        CREATE TABLE bi_scheduled_reports (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            report_id UUID NOT NULL,
            cadence VARCHAR(20) NOT NULL DEFAULT 'weekly',
            export_format VARCHAR(10) NOT NULL DEFAULT 'csv',
            next_run_at TIMESTAMPTZ NOT NULL DEFAULT now() + interval '1 day',
            last_run_at TIMESTAMPTZ,
            last_run_key VARCHAR(160),
            status VARCHAR(20) NOT NULL DEFAULT 'active',
            delivery_status VARCHAR(24) NOT NULL DEFAULT 'local_only',
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            FOREIGN KEY (workspace_id, report_id) REFERENCES bi_saved_reports(workspace_id, id) ON DELETE CASCADE,
            CHECK (cadence IN ('daily','weekly','monthly')),
            CHECK (export_format IN ('csv','xlsx','pdf')),
            CHECK (status IN ('active','paused','failed')),
            CHECK (delivery_status IN ('local_only','provider_blocked','sent'))
        )
    """)

    op.execute("""
        CREATE TABLE bi_dashboard_layouts (
            workspace_id UUID NOT NULL,
            user_id UUID NOT NULL,
            layout JSONB NOT NULL DEFAULT '{}'::jsonb,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, user_id),
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE
        )
    """)

    for table in ("bi_saved_reports", "bi_scheduled_reports", "bi_dashboard_layouts"):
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

    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON bi_saved_reports, bi_scheduled_reports, bi_dashboard_layouts TO voice_runtime")


def downgrade():
    for table in ("bi_dashboard_layouts", "bi_scheduled_reports", "bi_saved_reports"):
        op.drop_table(table)
