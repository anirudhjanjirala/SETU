"""Reversible, idempotent identity rename from legacy Sravani to Neha for Yashoda Secunderabad.

Preserves employee IDs, workspace ownership, immutable published versions,
call records, recordings, transcripts, and audit events.
"""

from alembic import op

revision = "0007"
down_revision = "0006"


def upgrade():
    op.execute("""
        UPDATE ai_employees AS e
        SET name = 'Neha',
            draft_config = jsonb_set(
                e.draft_config,
                '{system_instructions}',
                to_jsonb(
                    replace(
                        replace(coalesce(e.draft_config->>'system_instructions', ''), 'Sravani', 'Neha'),
                        'శ్రావణి', 'నేహా'
                    )
                ),
                false
            )
        FROM workspaces AS w
        WHERE e.workspace_id = w.id
          AND lower(regexp_replace(w.name, '[^a-zA-Z]', '', 'g')) LIKE '%yashoda%'
          AND lower(regexp_replace(w.name, '[^a-zA-Z]', '', 'g')) LIKE '%secunderabad%'
          AND e.name = 'Sravani'
    """)


def downgrade():
    op.execute("""
        UPDATE ai_employees AS e
        SET name = 'Sravani'
        FROM workspaces AS w
        WHERE e.workspace_id = w.id
          AND lower(regexp_replace(w.name, '[^a-zA-Z]', '', 'g')) LIKE '%yashoda%'
          AND lower(regexp_replace(w.name, '[^a-zA-Z]', '', 'g')) LIKE '%secunderabad%'
          AND e.name = 'Neha'
    """)
