"""Allow the runtime to update password hashes.

Revision ID: 0020
Revises: 0019
"""
from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("GRANT UPDATE (password_hash) ON users TO voice_runtime")


def downgrade():
    op.execute("REVOKE UPDATE (password_hash) ON users FROM voice_runtime")
