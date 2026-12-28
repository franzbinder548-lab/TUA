"""Default new accounts to hidden follow lists.

Revision ID: 20261228_default_follow_list_privacy
Revises: 20261228_message_audio
Create Date: 2026-12-28
"""
from alembic import op
import sqlalchemy as sa


revision = "20261228_default_follow_list_privacy"
down_revision = "20261228_message_audio"
branch_labels = None
depends_on = None


def upgrade():
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("user")}
    if "hide_follow_lists" in columns:
        with op.batch_alter_table("user") as batch:
            batch.alter_column(
                "hide_follow_lists",
                existing_type=sa.Boolean(),
                existing_nullable=False,
                server_default=sa.true(),
            )


def downgrade():
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("user")}
    if "hide_follow_lists" in columns:
        with op.batch_alter_table("user") as batch:
            batch.alter_column(
                "hide_follow_lists",
                existing_type=sa.Boolean(),
                existing_nullable=False,
                server_default=sa.false(),
            )
