"""Phase 23 — AI Conversation Intelligence, Lead Scoring, Quality Reviews, Knowledge Gaps & A/B Experiments."""

from __future__ import annotations

from alembic import op

revision = "0019"
down_revision = "0018"


def upgrade():
    op.execute("""
        CREATE TABLE intel_analyses (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            source_kind VARCHAR(24) NOT NULL DEFAULT 'conversation',
            source_ref VARCHAR(120) NOT NULL,
            employee_id UUID,
            employee_version_id UUID,
            analysis_method VARCHAR(28) NOT NULL DEFAULT 'RULE_BASED',
            analysis_version VARCHAR(20) NOT NULL DEFAULT '1.0',
            summary JSONB NOT NULL DEFAULT '{}'::jsonb,
            intents JSONB NOT NULL DEFAULT '[]'::jsonb,
            sentiment VARCHAR(16) NOT NULL DEFAULT 'unknown',
            quality_score NUMERIC(5,2),
            quality_breakdown JSONB NOT NULL DEFAULT '{}'::jsonb,
            mistakes JSONB NOT NULL DEFAULT '[]'::jsonb,
            grounding JSONB NOT NULL DEFAULT '[]'::jsonb,
            missed_opportunities JSONB NOT NULL DEFAULT '[]'::jsonb,
            language_audit JSONB NOT NULL DEFAULT '{}'::jsonb,
            human_review_status VARCHAR(20) NOT NULL DEFAULT 'unreviewed',
            reviewer_notes TEXT NOT NULL DEFAULT '',
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            UNIQUE (workspace_id, source_kind, source_ref, analysis_version),
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE,
            CHECK (analysis_method IN ('RULE_BASED','MODEL_GENERATED','HUMAN_REVIEWED','INSUFFICIENT_EVIDENCE','PROVIDER_BLOCKED')),
            CHECK (sentiment IN ('positive','neutral','negative','mixed','unknown')),
            CHECK (human_review_status IN ('unreviewed','approved','corrected','flagged'))
        )
    """)

    op.execute("""
        CREATE TABLE intel_lead_scoring_rules (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            name VARCHAR(120) NOT NULL,
            weights JSONB NOT NULL DEFAULT '{}'::jsonb,
            version INTEGER NOT NULL DEFAULT 1,
            active BOOLEAN NOT NULL DEFAULT true,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE
        )
    """)

    op.execute("""
        CREATE TABLE intel_knowledge_gaps (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            topic VARCHAR(180) NOT NULL,
            sample_question TEXT NOT NULL,
            frequency INTEGER NOT NULL DEFAULT 1,
            status VARCHAR(20) NOT NULL DEFAULT 'open',
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE,
            CHECK (status IN ('open','drafted','resolved','dismissed'))
        )
    """)

    op.execute("""
        CREATE TABLE intel_recommendations (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            employee_id UUID,
            category VARCHAR(40) NOT NULL,
            priority VARCHAR(16) NOT NULL DEFAULT 'medium',
            title VARCHAR(180) NOT NULL,
            proposed_change TEXT NOT NULL,
            evidence JSONB NOT NULL DEFAULT '{}'::jsonb,
            status VARCHAR(20) NOT NULL DEFAULT 'pending',
            reviewer_notes TEXT NOT NULL DEFAULT '',
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE,
            CHECK (priority IN ('critical','high','medium','low')),
            CHECK (status IN ('pending','accepted_draft','rejected','archived'))
        )
    """)

    op.execute("""
        CREATE TABLE intel_experiments (
            workspace_id UUID NOT NULL,
            id UUID NOT NULL,
            name VARCHAR(150) NOT NULL,
            employee_id UUID NOT NULL,
            baseline_version_id UUID NOT NULL,
            candidate_version_id UUID NOT NULL,
            traffic_pct INTEGER NOT NULL DEFAULT 50 CHECK (traffic_pct BETWEEN 1 AND 99),
            primary_metric VARCHAR(60) NOT NULL DEFAULT 'completion_rate',
            min_sample_size INTEGER NOT NULL DEFAULT 50,
            status VARCHAR(20) NOT NULL DEFAULT 'draft',
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, id),
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE,
            CHECK (status IN ('draft','running','paused','stopped'))
        )
    """)

    op.execute("""
        CREATE TABLE intel_experiment_assignments (
            workspace_id UUID NOT NULL,
            experiment_id UUID NOT NULL,
            subject_key VARCHAR(160) NOT NULL,
            variant VARCHAR(16) NOT NULL,
            version_id UUID NOT NULL,
            assigned_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (workspace_id, experiment_id, subject_key),
            FOREIGN KEY (workspace_id, experiment_id) REFERENCES intel_experiments(workspace_id, id) ON DELETE CASCADE,
            CHECK (variant IN ('baseline','candidate'))
        )
    """)

    tables = (
        "intel_analyses", "intel_lead_scoring_rules", "intel_knowledge_gaps",
        "intel_recommendations", "intel_experiments", "intel_experiment_assignments",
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

    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON intel_analyses, intel_lead_scoring_rules, intel_knowledge_gaps, intel_recommendations, intel_experiments, intel_experiment_assignments TO voice_runtime")


def downgrade():
    for table in (
        "intel_experiment_assignments", "intel_experiments", "intel_recommendations",
        "intel_knowledge_gaps", "intel_lead_scoring_rules", "intel_analyses",
    ):
        op.drop_table(table)
