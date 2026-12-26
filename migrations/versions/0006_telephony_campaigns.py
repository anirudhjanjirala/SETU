"""Tenant phone routing, call queue, contact call preferences and campaigns."""

from alembic import op

revision = "0006"
down_revision = "0005"


def upgrade():
    for permission in ("telephony.manage", "calls.outbound", "campaigns.manage", "campaigns.read", "campaigns.execute"):
        op.execute(f"INSERT INTO permissions(name) VALUES ('{permission}')")
    op.execute("INSERT INTO role_permissions(role,permission) SELECT name,p.permission FROM roles CROSS JOIN (VALUES ('telephony.manage'),('calls.outbound'),('campaigns.manage'),('campaigns.execute')) p(permission) WHERE name IN ('Owner','Admin','Manager')")
    op.execute("INSERT INTO role_permissions(role,permission) SELECT name,'campaigns.read' FROM roles WHERE name IN ('Owner','Admin','Manager','Member','Viewer')")
    op.execute("""
CREATE TABLE business_phone_numbers (
 workspace_id UUID NOT NULL, id UUID NOT NULL, branch_id UUID, employee_id UUID NOT NULL,
 provider VARCHAR(40) NOT NULL DEFAULT 'unconfigured', e164 VARCHAR(20) NOT NULL,
 verification_status VARCHAR(20) NOT NULL DEFAULT 'unverified', enabled BOOLEAN NOT NULL DEFAULT false,
 inbound_enabled BOOLEAN NOT NULL DEFAULT false, outbound_enabled BOOLEAN NOT NULL DEFAULT false,
 timezone VARCHAR(80) NOT NULL DEFAULT 'UTC', calling_hours JSONB NOT NULL DEFAULT '{}'::jsonb,
 created_by UUID NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 PRIMARY KEY(workspace_id,id), UNIQUE(e164),
 FOREIGN KEY(workspace_id,branch_id) REFERENCES branches(workspace_id,id) ON DELETE RESTRICT,
 FOREIGN KEY(workspace_id,employee_id) REFERENCES ai_employees(workspace_id,id) ON DELETE RESTRICT,
 FOREIGN KEY(workspace_id,created_by) REFERENCES memberships(workspace_id,user_id) ON DELETE RESTRICT,
 CHECK(e164 ~ '^\\+[1-9][0-9]{7,14}$'),
 CHECK(verification_status IN ('unverified','verified','disabled'))
)
""")
    op.execute("CREATE INDEX business_phone_routes ON business_phone_numbers(workspace_id,enabled,verification_status,e164)")
    op.execute("""
CREATE TABLE contact_calling_preferences (
 workspace_id UUID NOT NULL, contact_id UUID NOT NULL,
 voice_consent VARCHAR(16) NOT NULL DEFAULT 'unknown', suppressed BOOLEAN NOT NULL DEFAULT false,
 consent_source VARCHAR(120) NOT NULL DEFAULT '', consent_at TIMESTAMPTZ,
 updated_by UUID NOT NULL, updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 PRIMARY KEY(workspace_id,contact_id),
 FOREIGN KEY(workspace_id,contact_id) REFERENCES crm_contacts(workspace_id,id) ON DELETE CASCADE,
 FOREIGN KEY(workspace_id,updated_by) REFERENCES memberships(workspace_id,user_id) ON DELETE RESTRICT,
 CHECK(voice_consent IN ('unknown','granted','declined'))
)
""")
    op.execute("""
CREATE TABLE outbound_campaigns (
 workspace_id UUID NOT NULL, id UUID NOT NULL, branch_id UUID, phone_number_id UUID NOT NULL,
 employee_id UUID NOT NULL, employee_version_id UUID NOT NULL, name VARCHAR(150) NOT NULL,
 purpose VARCHAR(1000) NOT NULL, state VARCHAR(16) NOT NULL DEFAULT 'draft',
 start_at TIMESTAMPTZ, end_at TIMESTAMPTZ, timezone VARCHAR(80) NOT NULL DEFAULT 'UTC',
 calling_hours JSONB NOT NULL DEFAULT '{}'::jsonb, max_daily_attempts INTEGER NOT NULL DEFAULT 100,
 max_concurrent_calls INTEGER NOT NULL DEFAULT 1, max_attempts INTEGER NOT NULL DEFAULT 1,
 retry_delay_seconds INTEGER NOT NULL DEFAULT 86400, call_limit INTEGER NOT NULL DEFAULT 100,
 segment JSONB NOT NULL DEFAULT '{}'::jsonb, instant_lead_enabled BOOLEAN NOT NULL DEFAULT false,
 webhook_secret_digest VARCHAR(64), created_by UUID NOT NULL,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 PRIMARY KEY(workspace_id,id),
 FOREIGN KEY(workspace_id,branch_id) REFERENCES branches(workspace_id,id) ON DELETE RESTRICT,
 FOREIGN KEY(workspace_id,phone_number_id) REFERENCES business_phone_numbers(workspace_id,id) ON DELETE RESTRICT,
 FOREIGN KEY(workspace_id,employee_id,employee_version_id) REFERENCES ai_employee_versions(workspace_id,employee_id,id) ON DELETE RESTRICT,
 FOREIGN KEY(workspace_id,created_by) REFERENCES memberships(workspace_id,user_id) ON DELETE RESTRICT,
 CHECK(state IN ('draft','ready','running','paused','cancelled','completed')),
 CHECK(max_daily_attempts BETWEEN 1 AND 100000 AND max_concurrent_calls BETWEEN 1 AND 1000),
 CHECK(max_attempts BETWEEN 1 AND 20 AND retry_delay_seconds BETWEEN 60 AND 2592000),
 CHECK(call_limit BETWEEN 1 AND 1000000)
)
""")
    op.execute("CREATE INDEX campaigns_page ON outbound_campaigns(workspace_id,state,created_at)")
    op.execute("""
CREATE TABLE telephony_call_attempts (
 workspace_id UUID NOT NULL, id UUID NOT NULL, branch_id UUID, phone_number_id UUID NOT NULL,
 employee_id UUID NOT NULL, employee_version_id UUID NOT NULL, contact_id UUID, campaign_id UUID,
 direction VARCHAR(12) NOT NULL, status VARCHAR(24) NOT NULL DEFAULT 'requested',
 provider VARCHAR(40) NOT NULL, provider_call_id VARCHAR(160), idempotency_key VARCHAR(100) NOT NULL,
 error_category VARCHAR(64), requested_by UUID, requested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 ringing_at TIMESTAMPTZ, answered_at TIMESTAMPTZ, media_connected_at TIMESTAMPTZ, ended_at TIMESTAMPTZ,
 outcome JSONB NOT NULL DEFAULT '{}'::jsonb,
 PRIMARY KEY(workspace_id,id), UNIQUE(workspace_id,idempotency_key), UNIQUE(provider,provider_call_id),
 FOREIGN KEY(workspace_id,branch_id) REFERENCES branches(workspace_id,id) ON DELETE RESTRICT,
 FOREIGN KEY(workspace_id,phone_number_id) REFERENCES business_phone_numbers(workspace_id,id) ON DELETE RESTRICT,
 FOREIGN KEY(workspace_id,employee_id,employee_version_id) REFERENCES ai_employee_versions(workspace_id,employee_id,id) ON DELETE RESTRICT,
 FOREIGN KEY(workspace_id,contact_id) REFERENCES crm_contacts(workspace_id,id) ON DELETE RESTRICT,
 FOREIGN KEY(workspace_id,campaign_id) REFERENCES outbound_campaigns(workspace_id,id) ON DELETE RESTRICT,
 FOREIGN KEY(workspace_id,requested_by) REFERENCES memberships(workspace_id,user_id) ON DELETE RESTRICT,
 CHECK(direction IN ('inbound','outbound')),
 CHECK(status IN ('requested','queued','ringing','answered','media_connected','transferred','completed','busy','no_answer','failed','cancelled'))
)
""")
    op.execute("CREATE INDEX telephony_calls_recent ON telephony_call_attempts(workspace_id,requested_at,id)")
    op.execute("CREATE INDEX telephony_calls_active ON telephony_call_attempts(workspace_id,status,requested_at)")
    op.execute("""
CREATE TABLE telephony_callback_receipts (
 workspace_id UUID NOT NULL, provider VARCHAR(40) NOT NULL, event_id VARCHAR(160) NOT NULL,
 call_id UUID NOT NULL, received_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 PRIMARY KEY(workspace_id,provider,event_id),
 FOREIGN KEY(workspace_id,call_id) REFERENCES telephony_call_attempts(workspace_id,id) ON DELETE CASCADE
)
""")
    op.execute("""
CREATE TABLE campaign_recipients (
 workspace_id UUID NOT NULL, campaign_id UUID NOT NULL, contact_id UUID NOT NULL, branch_id UUID,
 status VARCHAR(16) NOT NULL DEFAULT 'queued', attempts INTEGER NOT NULL DEFAULT 0,
 next_attempt_at TIMESTAMPTZ, last_attempt_at TIMESTAMPTZ, claim_token UUID, claimed_until TIMESTAMPTZ,
 last_call_id UUID, updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 PRIMARY KEY(workspace_id,campaign_id,contact_id),
 FOREIGN KEY(workspace_id,campaign_id) REFERENCES outbound_campaigns(workspace_id,id) ON DELETE CASCADE,
 FOREIGN KEY(workspace_id,contact_id) REFERENCES crm_contacts(workspace_id,id) ON DELETE CASCADE,
 FOREIGN KEY(workspace_id,branch_id) REFERENCES branches(workspace_id,id) ON DELETE RESTRICT,
 FOREIGN KEY(workspace_id,last_call_id) REFERENCES telephony_call_attempts(workspace_id,id) ON DELETE RESTRICT,
 CHECK(status IN ('queued','claimed','attempted','completed','opted_out','failed')),
 CHECK(attempts >= 0)
)
""")
    op.execute("CREATE INDEX campaign_recipients_queue ON campaign_recipients(workspace_id,campaign_id,status,next_attempt_at)")
    op.execute("""
CREATE TABLE instant_lead_receipts (
 workspace_id UUID NOT NULL, campaign_id UUID NOT NULL, idempotency_key VARCHAR(120) NOT NULL,
 contact_id UUID NOT NULL, lead_id UUID NOT NULL, call_id UUID, accepted_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 PRIMARY KEY(workspace_id,campaign_id,idempotency_key),
 FOREIGN KEY(workspace_id,campaign_id) REFERENCES outbound_campaigns(workspace_id,id) ON DELETE CASCADE,
 FOREIGN KEY(workspace_id,contact_id) REFERENCES crm_contacts(workspace_id,id) ON DELETE RESTRICT,
 FOREIGN KEY(workspace_id,lead_id) REFERENCES crm_leads(workspace_id,id) ON DELETE RESTRICT,
 FOREIGN KEY(workspace_id,call_id) REFERENCES telephony_call_attempts(workspace_id,id) ON DELETE RESTRICT
)
""")
    tables = ("business_phone_numbers", "contact_calling_preferences", "outbound_campaigns",
              "telephony_call_attempts", "telephony_callback_receipts", "campaign_recipients", "instant_lead_receipts")
    for table in tables:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY tenant_scope ON {table} USING (workspace_id = nullif(current_setting('app.tenant_id',true),'')::uuid) WITH CHECK (workspace_id = nullif(current_setting('app.tenant_id',true),'')::uuid)")
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO voice_runtime")


def downgrade():
    for table in ("instant_lead_receipts", "campaign_recipients", "telephony_callback_receipts",
                  "telephony_call_attempts", "outbound_campaigns", "contact_calling_preferences", "business_phone_numbers"):
        op.drop_table(table)
    op.execute("DELETE FROM role_permissions WHERE permission IN ('telephony.manage','calls.outbound','campaigns.manage','campaigns.read','campaigns.execute')")
    op.execute("DELETE FROM permissions WHERE name IN ('telephony.manage','calls.outbound','campaigns.manage','campaigns.read','campaigns.execute')")
