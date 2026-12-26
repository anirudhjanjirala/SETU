"""CRM schema, restricted runtime grants and workspace policies."""

from alembic import op

revision = "0002"
down_revision = "0001"

TABLES = (
    "crm_labels",
    "crm_objects",
    "crm_companies",
    "crm_fields",
    "crm_pipelines",
    "crm_tags",
    "crm_contacts",
    "crm_stages",
    "crm_contact_tags",
    "crm_deals",
    "crm_followups",
    "crm_leads",
    "crm_notes",
    "crm_sources",
    "crm_tasks",
    "crm_activities",
    "crm_records",
)

PERMISSIONS = ("crm.read", "crm.write", "crm.archive", "crm.configure", "crm.pipelines", "crm.export")


def upgrade():
    op.execute("""
CREATE TABLE crm_labels (
    key VARCHAR NOT NULL,
    label VARCHAR NOT NULL,
    workspace_id UUID NOT NULL,
    id UUID NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    archived BOOLEAN NOT NULL,
    PRIMARY KEY (workspace_id, id),
    UNIQUE (workspace_id, key),
    FOREIGN KEY(workspace_id) REFERENCES workspaces (id) ON DELETE RESTRICT
)
""")
    op.execute("""
CREATE INDEX crm_labels_page ON crm_labels (workspace_id, archived, created_at, id)
""")
    op.execute("""
CREATE TABLE crm_objects (
    key VARCHAR NOT NULL,
    name VARCHAR NOT NULL,
    plural VARCHAR NOT NULL,
    workspace_id UUID NOT NULL,
    id UUID NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    archived BOOLEAN NOT NULL,
    PRIMARY KEY (workspace_id, id),
    UNIQUE (workspace_id, key),
    FOREIGN KEY(workspace_id) REFERENCES workspaces (id) ON DELETE RESTRICT
)
""")
    op.execute("""
CREATE INDEX crm_objects_page ON crm_objects (workspace_id, archived, created_at, id)
""")
    op.execute("""
CREATE TABLE crm_companies (
    website VARCHAR,
    name VARCHAR NOT NULL,
    custom JSONB NOT NULL,
    branch_id UUID,
    workspace_id UUID NOT NULL,
    id UUID NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    archived BOOLEAN NOT NULL,
    PRIMARY KEY (workspace_id, id),
    FOREIGN KEY(workspace_id, branch_id) REFERENCES branches (workspace_id, id) ON DELETE RESTRICT,
    FOREIGN KEY(workspace_id) REFERENCES workspaces (id) ON DELETE RESTRICT
)
""")
    op.execute("""
CREATE INDEX crm_companies_page ON crm_companies (workspace_id, archived, created_at, id)
""")
    op.execute("""
CREATE TABLE crm_fields (
    entity VARCHAR NOT NULL,
    object_id UUID,
    key VARCHAR NOT NULL,
    label VARCHAR NOT NULL,
    kind VARCHAR NOT NULL,
    required BOOLEAN NOT NULL,
    choices JSONB NOT NULL,
    rules JSONB NOT NULL,
    position INTEGER NOT NULL,
    workspace_id UUID NOT NULL,
    id UUID NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    archived BOOLEAN NOT NULL,
    PRIMARY KEY (workspace_id, id),
    FOREIGN KEY(workspace_id, object_id) REFERENCES crm_objects (workspace_id, id) ON DELETE RESTRICT,
    UNIQUE (workspace_id, entity, key),
    FOREIGN KEY(workspace_id) REFERENCES workspaces (id) ON DELETE RESTRICT
)
""")
    op.execute("""
CREATE INDEX crm_fields_page ON crm_fields (workspace_id, archived, created_at, id)
""")
    op.execute("""
CREATE TABLE crm_pipelines (
    name VARCHAR NOT NULL,
    description VARCHAR NOT NULL,
    branch_id UUID,
    workspace_id UUID NOT NULL,
    id UUID NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    archived BOOLEAN NOT NULL,
    PRIMARY KEY (workspace_id, id),
    FOREIGN KEY(workspace_id, branch_id) REFERENCES branches (workspace_id, id) ON DELETE RESTRICT,
    FOREIGN KEY(workspace_id) REFERENCES workspaces (id) ON DELETE RESTRICT
)
""")
    op.execute("""
CREATE INDEX crm_pipelines_page ON crm_pipelines (workspace_id, archived, created_at, id)
""")
    op.execute("""
CREATE TABLE crm_tags (
    name VARCHAR NOT NULL,
    branch_id UUID,
    workspace_id UUID NOT NULL,
    id UUID NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    archived BOOLEAN NOT NULL,
    PRIMARY KEY (workspace_id, id),
    FOREIGN KEY(workspace_id, branch_id) REFERENCES branches (workspace_id, id) ON DELETE RESTRICT,
    FOREIGN KEY(workspace_id) REFERENCES workspaces (id) ON DELETE RESTRICT
)
""")
    op.execute("""
CREATE INDEX crm_tags_page ON crm_tags (workspace_id, archived, created_at, id)
""")
    op.execute("""
CREATE TABLE crm_contacts (
    company_id UUID,
    phone VARCHAR,
    email VARCHAR,
    preference VARCHAR,
    name VARCHAR NOT NULL,
    custom JSONB NOT NULL,
    branch_id UUID,
    workspace_id UUID NOT NULL,
    id UUID NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    archived BOOLEAN NOT NULL,
    PRIMARY KEY (workspace_id, id),
    FOREIGN KEY(workspace_id, branch_id) REFERENCES branches (workspace_id, id) ON DELETE RESTRICT,
    FOREIGN KEY(workspace_id, company_id) REFERENCES crm_companies (workspace_id, id) ON DELETE RESTRICT,
    FOREIGN KEY(workspace_id) REFERENCES workspaces (id) ON DELETE RESTRICT
)
""")
    op.execute("""
CREATE INDEX contact_email ON crm_contacts (workspace_id, email)
""")
    op.execute("""
CREATE INDEX contact_phone ON crm_contacts (workspace_id, phone)
""")
    op.execute("""
CREATE INDEX crm_contacts_page ON crm_contacts (workspace_id, archived, created_at, id)
""")
    op.execute("""
CREATE TABLE crm_stages (
    name VARCHAR NOT NULL,
    pipeline_id UUID NOT NULL,
    position INTEGER NOT NULL,
    category VARCHAR NOT NULL,
    status VARCHAR NOT NULL,
    branch_id UUID,
    workspace_id UUID NOT NULL,
    id UUID NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    archived BOOLEAN NOT NULL,
    PRIMARY KEY (workspace_id, id),
    FOREIGN KEY(workspace_id, branch_id) REFERENCES branches (workspace_id, id) ON DELETE RESTRICT,
    FOREIGN KEY(workspace_id, pipeline_id) REFERENCES crm_pipelines (workspace_id, id) ON DELETE RESTRICT,
    UNIQUE (workspace_id, pipeline_id, position),
    UNIQUE (workspace_id, pipeline_id, id),
    FOREIGN KEY(workspace_id) REFERENCES workspaces (id) ON DELETE RESTRICT
)
""")
    op.execute("""
CREATE INDEX crm_stages_page ON crm_stages (workspace_id, archived, created_at, id)
""")
    op.execute("""
CREATE TABLE crm_contact_tags (
    contact_id UUID NOT NULL,
    tag_id UUID NOT NULL,
    branch_id UUID,
    workspace_id UUID NOT NULL,
    id UUID NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    archived BOOLEAN NOT NULL,
    PRIMARY KEY (workspace_id, id),
    FOREIGN KEY(workspace_id, branch_id) REFERENCES branches (workspace_id, id) ON DELETE RESTRICT,
    FOREIGN KEY(workspace_id, contact_id) REFERENCES crm_contacts (workspace_id, id) ON DELETE RESTRICT,
    FOREIGN KEY(workspace_id, tag_id) REFERENCES crm_tags (workspace_id, id) ON DELETE RESTRICT,
    UNIQUE (workspace_id, contact_id, tag_id),
    FOREIGN KEY(workspace_id) REFERENCES workspaces (id) ON DELETE RESTRICT
)
""")
    op.execute("""
CREATE INDEX crm_contact_tags_page ON crm_contact_tags (workspace_id, archived, created_at, id)
""")
    op.execute("""
CREATE TABLE crm_deals (
    contact_id UUID NOT NULL,
    pipeline_id UUID NOT NULL,
    stage_id UUID NOT NULL,
    value NUMERIC(18, 2) NOT NULL,
    currency VARCHAR NOT NULL,
    expected_close DATE,
    assignee_id UUID,
    lost_reason VARCHAR,
    name VARCHAR NOT NULL,
    custom JSONB NOT NULL,
    branch_id UUID,
    workspace_id UUID NOT NULL,
    id UUID NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    archived BOOLEAN NOT NULL,
    PRIMARY KEY (workspace_id, id),
    FOREIGN KEY(workspace_id, branch_id) REFERENCES branches (workspace_id, id) ON DELETE RESTRICT,
    FOREIGN KEY(workspace_id, contact_id) REFERENCES crm_contacts (workspace_id, id) ON DELETE RESTRICT,
    FOREIGN KEY(workspace_id, assignee_id) REFERENCES memberships (workspace_id, user_id) ON DELETE RESTRICT,
    FOREIGN KEY(workspace_id, pipeline_id, stage_id) REFERENCES crm_stages (workspace_id, pipeline_id, id) ON DELETE RESTRICT,
    FOREIGN KEY(workspace_id) REFERENCES workspaces (id) ON DELETE RESTRICT
)
""")
    op.execute("""
CREATE INDEX crm_deals_page ON crm_deals (workspace_id, archived, created_at, id)
""")
    op.execute("""
CREATE INDEX deal_funnel ON crm_deals (workspace_id, pipeline_id, stage_id)
""")
    op.execute("""
CREATE TABLE crm_followups (
    contact_id UUID NOT NULL,
    name VARCHAR NOT NULL,
    due_at TIMESTAMP WITH TIME ZONE NOT NULL,
    status VARCHAR NOT NULL,
    assignee_id UUID,
    branch_id UUID,
    workspace_id UUID NOT NULL,
    id UUID NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    archived BOOLEAN NOT NULL,
    PRIMARY KEY (workspace_id, id),
    FOREIGN KEY(workspace_id, branch_id) REFERENCES branches (workspace_id, id) ON DELETE RESTRICT,
    FOREIGN KEY(workspace_id, contact_id) REFERENCES crm_contacts (workspace_id, id) ON DELETE RESTRICT,
    FOREIGN KEY(workspace_id, assignee_id) REFERENCES memberships (workspace_id, user_id) ON DELETE RESTRICT,
    FOREIGN KEY(workspace_id) REFERENCES workspaces (id) ON DELETE RESTRICT
)
""")
    op.execute("""
CREATE INDEX crm_followups_page ON crm_followups (workspace_id, archived, created_at, id)
""")
    op.execute("""
CREATE TABLE crm_leads (
    contact_id UUID NOT NULL,
    source VARCHAR,
    status VARCHAR NOT NULL,
    name VARCHAR NOT NULL,
    custom JSONB NOT NULL,
    branch_id UUID,
    workspace_id UUID NOT NULL,
    id UUID NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    archived BOOLEAN NOT NULL,
    PRIMARY KEY (workspace_id, id),
    FOREIGN KEY(workspace_id, branch_id) REFERENCES branches (workspace_id, id) ON DELETE RESTRICT,
    FOREIGN KEY(workspace_id, contact_id) REFERENCES crm_contacts (workspace_id, id) ON DELETE RESTRICT,
    FOREIGN KEY(workspace_id) REFERENCES workspaces (id) ON DELETE RESTRICT
)
""")
    op.execute("""
CREATE INDEX crm_leads_page ON crm_leads (workspace_id, archived, created_at, id)
""")
    op.execute("""
CREATE TABLE crm_notes (
    contact_id UUID NOT NULL,
    body VARCHAR NOT NULL,
    branch_id UUID,
    workspace_id UUID NOT NULL,
    id UUID NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    archived BOOLEAN NOT NULL,
    PRIMARY KEY (workspace_id, id),
    FOREIGN KEY(workspace_id, branch_id) REFERENCES branches (workspace_id, id) ON DELETE RESTRICT,
    FOREIGN KEY(workspace_id, contact_id) REFERENCES crm_contacts (workspace_id, id) ON DELETE RESTRICT,
    FOREIGN KEY(workspace_id) REFERENCES workspaces (id) ON DELETE RESTRICT
)
""")
    op.execute("""
CREATE INDEX crm_notes_page ON crm_notes (workspace_id, archived, created_at, id)
""")
    op.execute("""
CREATE TABLE crm_sources (
    contact_id UUID NOT NULL,
    kind VARCHAR NOT NULL,
    external_id UUID NOT NULL,
    branch_id UUID,
    workspace_id UUID NOT NULL,
    id UUID NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    archived BOOLEAN NOT NULL,
    PRIMARY KEY (workspace_id, id),
    FOREIGN KEY(workspace_id, branch_id) REFERENCES branches (workspace_id, id) ON DELETE RESTRICT,
    FOREIGN KEY(workspace_id, contact_id) REFERENCES crm_contacts (workspace_id, id) ON DELETE RESTRICT,
    UNIQUE (workspace_id, kind, external_id),
    FOREIGN KEY(workspace_id) REFERENCES workspaces (id) ON DELETE RESTRICT
)
""")
    op.execute("""
CREATE INDEX crm_sources_page ON crm_sources (workspace_id, archived, created_at, id)
""")
    op.execute("""
CREATE TABLE crm_tasks (
    contact_id UUID NOT NULL,
    name VARCHAR NOT NULL,
    due_at TIMESTAMP WITH TIME ZONE NOT NULL,
    status VARCHAR NOT NULL,
    assignee_id UUID,
    branch_id UUID,
    workspace_id UUID NOT NULL,
    id UUID NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    archived BOOLEAN NOT NULL,
    PRIMARY KEY (workspace_id, id),
    FOREIGN KEY(workspace_id, branch_id) REFERENCES branches (workspace_id, id) ON DELETE RESTRICT,
    FOREIGN KEY(workspace_id, contact_id) REFERENCES crm_contacts (workspace_id, id) ON DELETE RESTRICT,
    FOREIGN KEY(workspace_id, assignee_id) REFERENCES memberships (workspace_id, user_id) ON DELETE RESTRICT,
    FOREIGN KEY(workspace_id) REFERENCES workspaces (id) ON DELETE RESTRICT
)
""")
    op.execute("""
CREATE INDEX crm_tasks_page ON crm_tasks (workspace_id, archived, created_at, id)
""")
    op.execute("""
CREATE TABLE crm_activities (
    contact_id UUID NOT NULL,
    kind VARCHAR NOT NULL,
    actor_id UUID NOT NULL,
    note_id UUID,
    task_id UUID,
    followup_id UUID,
    source_id UUID,
    deal_id UUID,
    previous_stage_id UUID,
    stage_id UUID,
    assignee_id UUID,
    branch_id UUID,
    workspace_id UUID NOT NULL,
    id UUID NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    archived BOOLEAN NOT NULL,
    PRIMARY KEY (workspace_id, id),
    FOREIGN KEY(workspace_id, branch_id) REFERENCES branches (workspace_id, id) ON DELETE RESTRICT,
    FOREIGN KEY(workspace_id, contact_id) REFERENCES crm_contacts (workspace_id, id) ON DELETE RESTRICT,
    FOREIGN KEY(workspace_id, actor_id) REFERENCES memberships (workspace_id, user_id) ON DELETE RESTRICT,
    FOREIGN KEY(workspace_id, note_id) REFERENCES crm_notes (workspace_id, id) ON DELETE RESTRICT,
    FOREIGN KEY(workspace_id, task_id) REFERENCES crm_tasks (workspace_id, id) ON DELETE RESTRICT,
    FOREIGN KEY(workspace_id, followup_id) REFERENCES crm_followups (workspace_id, id) ON DELETE RESTRICT,
    FOREIGN KEY(workspace_id, source_id) REFERENCES crm_sources (workspace_id, id) ON DELETE RESTRICT,
    FOREIGN KEY(workspace_id, deal_id) REFERENCES crm_deals (workspace_id, id) ON DELETE RESTRICT,
    FOREIGN KEY(workspace_id, previous_stage_id) REFERENCES crm_stages (workspace_id, id) ON DELETE RESTRICT,
    FOREIGN KEY(workspace_id, stage_id) REFERENCES crm_stages (workspace_id, id) ON DELETE RESTRICT,
    FOREIGN KEY(workspace_id, assignee_id) REFERENCES memberships (workspace_id, user_id) ON DELETE RESTRICT,
    FOREIGN KEY(workspace_id) REFERENCES workspaces (id) ON DELETE RESTRICT
)
""")
    op.execute("""
CREATE INDEX contact_timeline ON crm_activities (workspace_id, contact_id, created_at, id)
""")
    op.execute("""
CREATE INDEX crm_activities_page ON crm_activities (workspace_id, archived, created_at, id)
""")
    op.execute("""
CREATE TABLE crm_records (
    object_id UUID NOT NULL,
    contact_id UUID,
    company_id UUID,
    deal_id UUID,
    name VARCHAR NOT NULL,
    custom JSONB NOT NULL,
    branch_id UUID,
    workspace_id UUID NOT NULL,
    id UUID NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    archived BOOLEAN NOT NULL,
    PRIMARY KEY (workspace_id, id),
    FOREIGN KEY(workspace_id, branch_id) REFERENCES branches (workspace_id, id) ON DELETE RESTRICT,
    FOREIGN KEY(workspace_id, object_id) REFERENCES crm_objects (workspace_id, id) ON DELETE RESTRICT,
    FOREIGN KEY(workspace_id, contact_id) REFERENCES crm_contacts (workspace_id, id) ON DELETE RESTRICT,
    FOREIGN KEY(workspace_id, company_id) REFERENCES crm_companies (workspace_id, id) ON DELETE RESTRICT,
    FOREIGN KEY(workspace_id, deal_id) REFERENCES crm_deals (workspace_id, id) ON DELETE RESTRICT,
    FOREIGN KEY(workspace_id) REFERENCES workspaces (id) ON DELETE RESTRICT
)
""")
    op.execute("""
CREATE INDEX crm_records_page ON crm_records (workspace_id, archived, created_at, id)
""")
    op.execute("""
CREATE INDEX record_type ON crm_records (workspace_id, object_id)
""")

    for permission in PERMISSIONS:
        op.execute(f"INSERT INTO permissions VALUES ('{permission}')")
        op.execute(f"""INSERT INTO role_permissions SELECT name, '{permission}' FROM roles
            WHERE name IN ('Owner','Admin')
               OR (name IN ('Manager','Member','Viewer') AND '{permission}' = 'crm.read')
               OR (name IN ('Manager','Member') AND '{permission}' = 'crm.write')
               OR (name = 'Manager' AND '{permission}' IN ('crm.archive','crm.pipelines'))""")
    match = "workspace_id = nullif(current_setting('app.tenant_id',true),'')::uuid"
    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY crm_scope ON {table} USING ({match}) WITH CHECK ({match})")
        grants = "SELECT, INSERT" if table == "crm_activities" else "SELECT, INSERT, UPDATE"
        op.execute(f"GRANT {grants} ON {table} TO voice_runtime")


def downgrade():
    for table in reversed(TABLES):
        op.drop_table(table)
    for permission in PERMISSIONS:
        op.execute(f"DELETE FROM role_permissions WHERE permission = '{permission}'")
        op.execute(f"DELETE FROM permissions WHERE name = '{permission}'")
