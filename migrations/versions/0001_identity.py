"""Initial PostgreSQL schema and least privilege grants."""
from alembic import op

revision = "0001"
down_revision = None


def upgrade():
    op.execute("""
CREATE TABLE permissions (
    name VARCHAR NOT NULL,
    PRIMARY KEY (name)
)
""")
    op.execute("""
CREATE TABLE platform_roles (
    name VARCHAR NOT NULL,
    permission VARCHAR NOT NULL,
    PRIMARY KEY (name)
)
""")
    op.execute("""
CREATE TABLE roles (
    name VARCHAR NOT NULL,
    PRIMARY KEY (name)
)
""")
    op.execute("""
CREATE TABLE users (
    id UUID NOT NULL,
    email VARCHAR(320) NOT NULL,
    password_hash VARCHAR NOT NULL,
    active BOOLEAN NOT NULL,
    PRIMARY KEY (id),
    UNIQUE (email)
)
""")
    op.execute("""
CREATE TABLE workspaces (
    id UUID NOT NULL,
    name VARCHAR NOT NULL,
    active BOOLEAN NOT NULL,
    PRIMARY KEY (id)
)
""")
    op.execute("""
CREATE TABLE branches (
    workspace_id UUID NOT NULL,
    id UUID NOT NULL,
    name VARCHAR NOT NULL,
    PRIMARY KEY (workspace_id, id),
    FOREIGN KEY(workspace_id) REFERENCES workspaces (id)
)
""")
    op.execute("""
CREATE TABLE identity_audit (
    id UUID NOT NULL,
    occurred_at TIMESTAMP WITH TIME ZONE NOT NULL,
    event VARCHAR NOT NULL,
    actor_id UUID,
    PRIMARY KEY (id),
    FOREIGN KEY(actor_id) REFERENCES users (id)
)
""")
    op.execute("""
CREATE TABLE login_sessions (
    digest VARCHAR(64) NOT NULL,
    user_id UUID NOT NULL,
    expires INTEGER NOT NULL,
    PRIMARY KEY (digest),
    FOREIGN KEY(user_id) REFERENCES users (id)
)
""")
    op.execute("""
CREATE INDEX ix_login_sessions_expires ON login_sessions (expires)
""")
    op.execute("""
CREATE INDEX ix_login_sessions_user_id ON login_sessions (user_id)
""")
    op.execute("""
CREATE TABLE memberships (
    workspace_id UUID NOT NULL,
    user_id UUID NOT NULL,
    role VARCHAR NOT NULL,
    active BOOLEAN NOT NULL,
    PRIMARY KEY (workspace_id, user_id),
    FOREIGN KEY(workspace_id) REFERENCES workspaces (id),
    FOREIGN KEY(user_id) REFERENCES users (id),
    FOREIGN KEY(role) REFERENCES roles (name)
)
""")
    op.execute("""
CREATE INDEX ix_memberships_user_id ON memberships (user_id)
""")
    op.execute("""
CREATE TABLE platform_staff (
    user_id UUID NOT NULL,
    role VARCHAR NOT NULL,
    PRIMARY KEY (user_id),
    FOREIGN KEY(user_id) REFERENCES users (id),
    FOREIGN KEY(role) REFERENCES platform_roles (name)
)
""")
    op.execute("""
CREATE TABLE role_permissions (
    role VARCHAR NOT NULL,
    permission VARCHAR NOT NULL,
    PRIMARY KEY (role, permission),
    FOREIGN KEY(role) REFERENCES roles (name),
    FOREIGN KEY(permission) REFERENCES permissions (name)
)
""")
    op.execute("""
CREATE TABLE branch_grants (
    workspace_id UUID NOT NULL,
    user_id UUID NOT NULL,
    branch_id UUID NOT NULL,
    PRIMARY KEY (workspace_id, user_id, branch_id),
    FOREIGN KEY(workspace_id, user_id) REFERENCES memberships (workspace_id, user_id),
    FOREIGN KEY(workspace_id, branch_id) REFERENCES branches (workspace_id, id)
)
""")
    op.execute("""
CREATE TABLE workspace_audit (
    workspace_id UUID NOT NULL,
    target_id UUID,
    branch_id UUID,
    role VARCHAR,
    id UUID NOT NULL,
    occurred_at TIMESTAMP WITH TIME ZONE NOT NULL,
    event VARCHAR NOT NULL,
    actor_id UUID,
    PRIMARY KEY (id),
    FOREIGN KEY(workspace_id, branch_id) REFERENCES branches (workspace_id, id),
    FOREIGN KEY(workspace_id) REFERENCES workspaces (id),
    FOREIGN KEY(actor_id) REFERENCES users (id)
)
""")
    op.execute("""
CREATE INDEX ix_workspace_audit_workspace_id ON workspace_audit (workspace_id)
""")

    op.execute("""INSERT INTO roles VALUES ('Owner'),('Admin'),('Manager'),('Member'),('Viewer')""")
    op.execute("""INSERT INTO permissions VALUES
        ('workspace.read'), ('workspace.update'), ('members.manage'), ('branches.manage'),
        ('calls.read'), ('recordings.access'), ('agents.manage'), ('integrations.manage'), ('billing.manage')""")
    op.execute("""INSERT INTO role_permissions SELECT r.name, p.name FROM roles r CROSS JOIN permissions p
        WHERE r.name = 'Owner' OR p.name = 'workspace.read'
           OR (r.name = 'Admin' AND p.name NOT IN ('billing.manage','recordings.access'))
           OR (r.name = 'Manager' AND p.name IN ('calls.read','agents.manage'))""")
    op.execute("INSERT INTO platform_roles VALUES ('Platform Super Admin','platform.access')")
    for table in ('workspaces','memberships','branches','branch_grants','workspace_audit'):
        column = 'id' if table == 'workspaces' else 'workspace_id'
        match = f"{column} = nullif(current_setting('app.tenant_id',true),'')::uuid"
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY tenant_scope ON {table} USING ({match}) WITH CHECK ({match})")
    op.execute("""CREATE POLICY own_memberships ON memberships FOR SELECT USING (
        nullif(current_setting('app.tenant_id',true),'') IS NULL
        AND user_id = nullif(current_setting('app.user_id',true),'')::uuid)""")
    op.execute("GRANT USAGE ON SCHEMA public TO voice_runtime")
    op.execute("""GRANT SELECT ON roles, permissions, role_permissions, platform_staff, platform_roles,
               alembic_version TO voice_runtime""")
    op.execute("GRANT SELECT, INSERT ON users, branches TO voice_runtime")
    op.execute("GRANT SELECT, INSERT, DELETE ON login_sessions, branch_grants TO voice_runtime")
    op.execute("GRANT SELECT, INSERT, UPDATE ON memberships, workspaces TO voice_runtime")
    op.execute("GRANT INSERT ON identity_audit, workspace_audit TO voice_runtime")


def downgrade():
    op.drop_table("workspace_audit")
    op.drop_table("branch_grants")
    op.drop_table("role_permissions")
    op.drop_table("platform_staff")
    op.drop_table("memberships")
    op.drop_table("login_sessions")
    op.drop_table("identity_audit")
    op.drop_table("branches")
    op.drop_table("workspaces")
    op.drop_table("users")
    op.drop_table("roles")
    op.drop_table("platform_roles")
    op.drop_table("permissions")
