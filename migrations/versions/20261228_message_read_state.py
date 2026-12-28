"""Track when each participant last read a conversation.

Revision ID: 20261228_message_read_state
Revises: 20261228_conversation_archiving
Create Date: 2026-12-28
"""
from alembic import op
import sqlalchemy as sa


revision = "20261228_message_read_state"
down_revision = "20261228_conversation_archiving"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    columns = {
        column["name"]
        for column in sa.inspect(bind).get_columns("conversation_participant")
    }
    if "last_read_at" not in columns:
        op.add_column(
            "conversation_participant",
            sa.Column("last_read_at", sa.DateTime(), nullable=True),
        )
        op.execute(sa.text("""
            UPDATE conversation_participant
            SET last_read_at = (
                SELECT MAX(message.created_at)
                FROM message
                WHERE message.conversation_id = conversation_participant.conversation_id
            )
            WHERE EXISTS (
                SELECT 1
                FROM message
                WHERE message.conversation_id = conversation_participant.conversation_id
            )
        """))


def downgrade():
    columns = {
        column["name"]
        for column in sa.inspect(op.get_bind()).get_columns("conversation_participant")
    }
    if "last_read_at" in columns:
        op.drop_column("conversation_participant", "last_read_at")
