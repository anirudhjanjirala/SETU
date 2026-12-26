"""Durable employee-call admission, consent, records and handoff state."""

from alembic import op

revision = "0005"
down_revision = "0004"


def upgrade():
    op.execute("ALTER TABLE workspaces ADD COLUMN call_recording_enabled BOOLEAN NOT NULL DEFAULT false")
    op.execute("ALTER TABLE workspaces ADD COLUMN call_transcript_enabled BOOLEAN NOT NULL DEFAULT false")
    op.execute("ALTER TABLE workspaces ADD COLUMN call_retention_days INTEGER NOT NULL DEFAULT 30 CHECK (call_retention_days BETWEEN 1 AND 3650)")
    op.execute("INSERT INTO permissions(name) VALUES ('calls.manage')")
    op.execute("INSERT INTO role_permissions(role,permission) SELECT name,'calls.manage' FROM roles WHERE name IN ('Owner','Admin','Manager')")
    op.execute("""
CREATE TABLE employee_call_records (
 workspace_id UUID NOT NULL, call_id UUID NOT NULL,
 branch_id UUID, employee_id UUID NOT NULL, employee_version_id UUID NOT NULL,
 initiated_by UUID NOT NULL, customer_id UUID,
 direction VARCHAR(12) NOT NULL, session_status VARCHAR(20) NOT NULL DEFAULT 'admitted',
 started_at TIMESTAMPTZ NOT NULL DEFAULT now(), connected_at TIMESTAMPTZ, ended_at TIMESTAMPTZ,
 provider VARCHAR(40) NOT NULL, model_id VARCHAR(100) NOT NULL, voice_id VARCHAR(100) NOT NULL,
 tool_outcomes JSONB NOT NULL DEFAULT '[]'::jsonb,
 identity_status VARCHAR(24) NOT NULL DEFAULT 'unknown', identity_method VARCHAR(32),
 purpose_disclosed_at TIMESTAMPTZ,
 crm_access_consent VARCHAR(16) NOT NULL DEFAULT 'pending', recording_consent VARCHAR(16) NOT NULL DEFAULT 'pending',
 recording_enabled BOOLEAN NOT NULL DEFAULT false, transcript_enabled BOOLEAN NOT NULL DEFAULT false,
 transcript JSONB, recording_ref VARCHAR(500), retention_expires_at TIMESTAMPTZ, content_deleted_at TIMESTAMPTZ,
 error_category VARCHAR(64),
 PRIMARY KEY(workspace_id,call_id),
 FOREIGN KEY(workspace_id,branch_id) REFERENCES branches(workspace_id,id) ON DELETE RESTRICT,
 FOREIGN KEY(workspace_id,employee_id) REFERENCES ai_employees(workspace_id,id) ON DELETE RESTRICT,
 FOREIGN KEY(workspace_id,employee_id,employee_version_id) REFERENCES ai_employee_versions(workspace_id,employee_id,id) ON DELETE RESTRICT,
 FOREIGN KEY(workspace_id,initiated_by) REFERENCES memberships(workspace_id,user_id) ON DELETE RESTRICT,
 FOREIGN KEY(workspace_id,customer_id) REFERENCES crm_contacts(workspace_id,id) ON DELETE RESTRICT,
 CHECK(direction IN ('inbound','outbound')),
 CHECK(session_status IN ('admitted','connecting','connected','ended','failed','disconnected')),
 CHECK(identity_status IN ('unknown','verification_pending','verified')),
 CHECK(crm_access_consent IN ('pending','granted','declined')),
 CHECK(recording_consent IN ('pending','granted','declined'))
)
""")
    op.execute("CREATE INDEX employee_calls_recent ON employee_call_records(workspace_id,started_at,call_id)")
    op.execute("CREATE INDEX employee_calls_retention ON employee_call_records(workspace_id,retention_expires_at)")
    op.execute("""
CREATE TABLE employee_call_tickets (
 token_digest VARCHAR(64) PRIMARY KEY, workspace_id UUID NOT NULL, call_id UUID NOT NULL,
 user_id UUID NOT NULL, session_digest VARCHAR(64) NOT NULL,
 branch_id UUID, employee_id UUID NOT NULL, employee_version_id UUID NOT NULL,
 direction VARCHAR(12) NOT NULL, expires_at TIMESTAMPTZ NOT NULL, consumed_at TIMESTAMPTZ,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 FOREIGN KEY(workspace_id,call_id) REFERENCES employee_call_records(workspace_id,call_id) ON DELETE CASCADE,
 FOREIGN KEY(workspace_id,user_id) REFERENCES memberships(workspace_id,user_id) ON DELETE RESTRICT,
 FOREIGN KEY(workspace_id,branch_id) REFERENCES branches(workspace_id,id) ON DELETE RESTRICT,
 FOREIGN KEY(workspace_id,employee_id,employee_version_id) REFERENCES ai_employee_versions(workspace_id,employee_id,id) ON DELETE RESTRICT,
 CHECK(direction IN ('inbound','outbound'))
)
""")
    op.execute("CREATE INDEX employee_call_tickets_expiry ON employee_call_tickets(expires_at)")
    op.execute("""
CREATE TABLE employee_call_consents (
 workspace_id UUID NOT NULL, id UUID NOT NULL, call_id UUID NOT NULL, actor_id UUID NOT NULL,
 kind VARCHAR(24) NOT NULL, status VARCHAR(16) NOT NULL, verification_method VARCHAR(32),
 purpose_disclosed BOOLEAN NOT NULL DEFAULT false, occurred_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 PRIMARY KEY(workspace_id,id),
 FOREIGN KEY(workspace_id,call_id) REFERENCES employee_call_records(workspace_id,call_id) ON DELETE CASCADE,
 FOREIGN KEY(workspace_id,actor_id) REFERENCES memberships(workspace_id,user_id) ON DELETE RESTRICT,
 CHECK(kind IN ('identity','purpose','crm_access','recording')),
 CHECK(status IN ('unknown','verification_pending','verified','disclosed','granted','declined'))
)
""")
    op.execute("CREATE INDEX employee_call_consents_call ON employee_call_consents(workspace_id,call_id,occurred_at)")
    op.execute("""
CREATE TABLE employee_call_action_approvals (
 workspace_id UUID NOT NULL, id UUID NOT NULL, call_id UUID NOT NULL,
 tool_id VARCHAR(80) NOT NULL, argument_digest VARCHAR(64) NOT NULL,
 arguments JSONB NOT NULL DEFAULT '{}'::jsonb,
 status VARCHAR(16) NOT NULL DEFAULT 'pending', created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 expires_at TIMESTAMPTZ NOT NULL, authorized_by UUID, authorized_at TIMESTAMPTZ, consumed_at TIMESTAMPTZ,
 PRIMARY KEY(workspace_id,id),
 FOREIGN KEY(workspace_id,call_id) REFERENCES employee_call_records(workspace_id,call_id) ON DELETE CASCADE,
 FOREIGN KEY(workspace_id,authorized_by) REFERENCES memberships(workspace_id,user_id) ON DELETE RESTRICT,
 UNIQUE(workspace_id,call_id,tool_id,argument_digest),
 CHECK(status IN ('pending','authorized','consumed','expired','denied'))
)
""")
    op.execute("CREATE INDEX employee_call_actions_pending ON employee_call_action_approvals(workspace_id,call_id,status)")
    op.execute("""
CREATE TABLE employee_call_handoffs (
 workspace_id UUID NOT NULL, id UUID NOT NULL, call_id UUID NOT NULL,
 status VARCHAR(16) NOT NULL DEFAULT 'requested', next_step TEXT NOT NULL DEFAULT '',
 requested_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 PRIMARY KEY(workspace_id,id),
 FOREIGN KEY(workspace_id,call_id) REFERENCES employee_call_records(workspace_id,call_id) ON DELETE CASCADE,
 UNIQUE(workspace_id,call_id),
 CHECK(status IN ('requested','queued','assigned','connected','declined','timed_out','failed'))
)
""")
    for table in ("employee_call_records", "employee_call_tickets", "employee_call_consents",
                  "employee_call_action_approvals", "employee_call_handoffs"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY tenant_scope ON {table} USING (workspace_id = nullif(current_setting('app.tenant_id',true),'')::uuid) WITH CHECK (workspace_id = nullif(current_setting('app.tenant_id',true),'')::uuid)")
    # A bearer digest is random, short-lived, and only grants atomic access to its exact ticket row.
    op.execute("CREATE POLICY ticket_bearer_scope ON employee_call_tickets USING (token_digest = nullif(current_setting('app.call_ticket_digest',true),'')) WITH CHECK (token_digest = nullif(current_setting('app.call_ticket_digest',true),''))")
    op.execute("GRANT SELECT, INSERT, UPDATE ON employee_call_records TO voice_runtime")
    op.execute("GRANT SELECT, INSERT, UPDATE ON employee_call_tickets TO voice_runtime")
    op.execute("GRANT SELECT, INSERT ON employee_call_consents TO voice_runtime")
    op.execute("GRANT SELECT, INSERT, UPDATE ON employee_call_action_approvals TO voice_runtime")
    op.execute("GRANT SELECT, INSERT, UPDATE ON employee_call_handoffs TO voice_runtime")


def downgrade():
    for table in ("employee_call_handoffs", "employee_call_action_approvals", "employee_call_consents",
                  "employee_call_tickets", "employee_call_records"):
        op.drop_table(table)
    op.execute("DELETE FROM role_permissions WHERE permission='calls.manage'")
    op.execute("DELETE FROM permissions WHERE name='calls.manage'")
    op.execute("ALTER TABLE workspaces DROP COLUMN call_retention_days")
    op.execute("ALTER TABLE workspaces DROP COLUMN call_transcript_enabled")
    op.execute("ALTER TABLE workspaces DROP COLUMN call_recording_enabled")
