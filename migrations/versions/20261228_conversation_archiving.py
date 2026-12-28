"""Add per-user conversation archive and delete state.

Revision ID: 20261228_conversation_archiving
Revises: 20261228_message_actions
Create Date: 2026-12-28
"""
from alembic import op
import sqlalchemy as sa


revision = "20261228_conversation_archiving"
down_revision = "20261228_message_actions"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    columns = {
        column["name"]
        for column in sa.inspect(bind).get_columns("conversation_participant")
    }
    if "is_archived" not in columns:
        op.add_column(
            "conversation_participant",
            sa.Column("is_archived", sa.Boolean(), nullable=False, server_default=sa.false()),
        )
    if "is_deleted" not in columns:
        op.add_column(
            "conversation_participant",
            sa.Column("is_deleted", sa.Boolean(), nullable=False, server_default=sa.false()),
        )


def downgrade():
    bind = op.get_bind()
    columns = {
        column["name"]
        for column in sa.inspect(bind).get_columns("conversation_participant")
    }
    if "is_deleted" in columns:
        op.drop_column("conversation_participant", "is_deleted")
    if "is_archived" in columns:
        op.drop_column("conversation_participant", "is_archived")
