"""Add message actions and per-user message state.

Revision ID: 20261228_message_actions
Revises: 20261228_default_follow_list_privacy
Create Date: 2026-12-28
"""
from alembic import op
import sqlalchemy as sa


revision = "20261228_message_actions"
down_revision = "20261228_default_follow_list_privacy"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    columns = {column["name"] for column in sa.inspect(bind).get_columns("message")}
    if "edited_at" not in columns:
        op.add_column("message", sa.Column("edited_at", sa.DateTime(), nullable=True))
    if "deleted_at" not in columns:
        op.add_column("message", sa.Column("deleted_at", sa.DateTime(), nullable=True))
    if "is_forwarded" not in columns:
        op.add_column(
            "message",
            sa.Column("is_forwarded", sa.Boolean(), nullable=False, server_default=sa.false()),
        )
    if "is_pinned" not in columns:
        op.add_column(
            "message",
            sa.Column("is_pinned", sa.Boolean(), nullable=False, server_default=sa.false()),
        )

    tables = set(sa.inspect(bind).get_table_names())
    if "message_user_state" not in tables:
        op.create_table(
            "message_user_state",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("message_id", sa.Integer(), nullable=False),
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("is_hidden", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("is_starred", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.ForeignKeyConstraint(["message_id"], ["message.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["user_id"], ["user.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("message_id", "user_id", name="unique_message_user_state"),
        )
        op.create_index("ix_message_user_state_message_id", "message_user_state", ["message_id"])
        op.create_index("ix_message_user_state_user_id", "message_user_state", ["user_id"])


def downgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if "message_user_state" in tables:
        op.drop_index("ix_message_user_state_user_id", table_name="message_user_state")
        op.drop_index("ix_message_user_state_message_id", table_name="message_user_state")
        op.drop_table("message_user_state")

    columns = {column["name"] for column in sa.inspect(bind).get_columns("message")}
    for column in ("is_pinned", "is_forwarded", "deleted_at", "edited_at"):
        if column in columns:
            op.drop_column("message", column)
