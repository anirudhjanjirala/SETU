"""Tenant-scoped AI employees, immutable releases and knowledge sources."""

from alembic import op

revision = "0004"
down_revision = "0003"


def upgrade():
    op.execute("""
CREATE TABLE ai_employees (
    workspace_id UUID NOT NULL, id UUID NOT NULL, branch_id UUID,
    name VARCHAR(150) NOT NULL, description VARCHAR(1000) NOT NULL DEFAULT '',
    draft_config JSONB NOT NULL, draft_revision INTEGER NOT NULL DEFAULT 1, published_revision INTEGER,
    status VARCHAR(16) NOT NULL DEFAULT 'draft', current_version_id UUID,
    created_by UUID NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(), archived BOOLEAN NOT NULL DEFAULT false,
    PRIMARY KEY (workspace_id,id),
    FOREIGN KEY(workspace_id) REFERENCES workspaces(id) ON DELETE RESTRICT,
    FOREIGN KEY(workspace_id,branch_id) REFERENCES branches(workspace_id,id) ON DELETE RESTRICT,
    FOREIGN KEY(workspace_id,created_by) REFERENCES memberships(workspace_id,user_id) ON DELETE RESTRICT,
    CHECK (status IN ('draft','published','paused','archived')),
    CHECK (draft_revision > 0)
)
""")
    op.execute("CREATE INDEX ai_employees_page ON ai_employees(workspace_id,archived,updated_at,id)")
    op.execute("""
CREATE TABLE ai_employee_versions (
    workspace_id UUID NOT NULL, id UUID NOT NULL, employee_id UUID NOT NULL,
    version INTEGER NOT NULL, config JSONB NOT NULL, created_by UUID NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(), PRIMARY KEY(workspace_id,id),
    UNIQUE(workspace_id,employee_id,version), UNIQUE(workspace_id,employee_id,id),
    FOREIGN KEY(workspace_id,employee_id) REFERENCES ai_employees(workspace_id,id) ON DELETE RESTRICT,
    FOREIGN KEY(workspace_id,created_by) REFERENCES memberships(workspace_id,user_id) ON DELETE RESTRICT,
    CHECK(version > 0)
)
""")
    op.execute("CREATE INDEX ai_employee_versions_page ON ai_employee_versions(workspace_id,employee_id,version)")
    op.execute("ALTER TABLE ai_employees ADD CONSTRAINT ai_employees_current_version FOREIGN KEY(workspace_id,id,current_version_id) REFERENCES ai_employee_versions(workspace_id,employee_id,id) ON DELETE RESTRICT DEFERRABLE INITIALLY DEFERRED")
    op.execute("""
CREATE TABLE ai_knowledge_sources (
    workspace_id UUID NOT NULL, id UUID NOT NULL, branch_id UUID,
    name VARCHAR(150) NOT NULL, source_type VARCHAR(20) NOT NULL,
    content_type VARCHAR(100) NOT NULL, content TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1,
    processing_state VARCHAR(20) NOT NULL DEFAULT 'ready', enabled BOOLEAN NOT NULL DEFAULT true,
    created_by UUID NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(), PRIMARY KEY(workspace_id,id),
    FOREIGN KEY(workspace_id) REFERENCES workspaces(id) ON DELETE RESTRICT,
    FOREIGN KEY(workspace_id,branch_id) REFERENCES branches(workspace_id,id) ON DELETE RESTRICT,
    FOREIGN KEY(workspace_id,created_by) REFERENCES memberships(workspace_id,user_id) ON DELETE RESTRICT,
    CHECK(source_type IN ('text','faq','csv','json','pdf')),
    CHECK(processing_state IN ('ready','unsupported')),
    CHECK(version > 0)
)
""")
    op.execute("CREATE INDEX ai_knowledge_sources_page ON ai_knowledge_sources(workspace_id,enabled,updated_at,id)")
    op.execute("""
CREATE TABLE ai_employee_knowledge (
    workspace_id UUID NOT NULL, employee_id UUID NOT NULL, source_id UUID NOT NULL,
    PRIMARY KEY(workspace_id,employee_id,source_id),
    FOREIGN KEY(workspace_id,employee_id) REFERENCES ai_employees(workspace_id,id) ON DELETE CASCADE,
    FOREIGN KEY(workspace_id,source_id) REFERENCES ai_knowledge_sources(workspace_id,id) ON DELETE CASCADE
)
""")
    for table in ("ai_employees", "ai_employee_versions", "ai_knowledge_sources", "ai_employee_knowledge"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY tenant_scope ON {table} USING (workspace_id = nullif(current_setting('app.tenant_id',true),'')::uuid) WITH CHECK (workspace_id = nullif(current_setting('app.tenant_id',true),'')::uuid)")
    op.execute("""
CREATE FUNCTION reject_published_employee_version_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'published employee versions are immutable' USING ERRCODE = '55000'; END
$$
""")
    op.execute("CREATE TRIGGER ai_employee_versions_immutable BEFORE UPDATE OR DELETE ON ai_employee_versions FOR EACH ROW EXECUTE FUNCTION reject_published_employee_version_mutation()")
    op.execute("GRANT SELECT, INSERT, UPDATE ON ai_employees, ai_knowledge_sources, ai_employee_knowledge TO voice_runtime")
    op.execute("GRANT DELETE ON ai_employee_knowledge TO voice_runtime")
    op.execute("GRANT SELECT, INSERT ON ai_employee_versions TO voice_runtime")


def downgrade():
    op.drop_constraint("ai_employees_current_version", "ai_employees", type_="foreignkey")
    op.execute("DROP TRIGGER ai_employee_versions_immutable ON ai_employee_versions")
    op.execute("DROP FUNCTION reject_published_employee_version_mutation()")
    op.drop_table("ai_employee_knowledge")
    op.drop_table("ai_knowledge_sources")
    op.drop_table("ai_employee_versions")
    op.drop_table("ai_employees")
