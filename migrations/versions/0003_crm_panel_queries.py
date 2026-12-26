"""Lead ownership/priority and relationship timeline references."""

from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"


def upgrade():
    op.add_column("crm_leads", sa.Column("priority", sa.String(), nullable=False,
                                             server_default="normal"))
    op.add_column("crm_leads", sa.Column("assignee_id", sa.Uuid(), nullable=True))
    op.create_foreign_key("crm_leads_assignee_member", "crm_leads", "memberships",
                          ["workspace_id", "assignee_id"], ["workspace_id", "user_id"],
                          ondelete="RESTRICT")
    op.create_index("lead_owner_status", "crm_leads", ["workspace_id", "assignee_id", "status"])
    op.add_column("crm_activities", sa.Column("lead_id", sa.Uuid(), nullable=True))
    op.create_foreign_key("crm_activities_lead", "crm_activities", "crm_leads",
                          ["workspace_id", "lead_id"], ["workspace_id", "id"],
                          ondelete="RESTRICT")
    op.create_index("lead_timeline", "crm_activities", ["workspace_id", "lead_id", "created_at", "id"])


def downgrade():
    op.drop_index("lead_timeline", table_name="crm_activities")
    op.drop_constraint("crm_activities_lead", "crm_activities", type_="foreignkey")
    op.drop_column("crm_activities", "lead_id")
    op.drop_index("lead_owner_status", table_name="crm_leads")
    op.drop_constraint("crm_leads_assignee_member", "crm_leads", type_="foreignkey")
    op.drop_column("crm_leads", "assignee_id")
    op.drop_column("crm_leads", "priority")
