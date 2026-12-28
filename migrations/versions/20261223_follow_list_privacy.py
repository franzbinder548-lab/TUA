"""Add follower and following list privacy setting.

Revision ID: 20261223_follow_list_privacy
Revises: 20261223_comment_replies_likes
Create Date: 2026-12-23
"""
from alembic import op
import sqlalchemy as sa


revision = "20261223_follow_list_privacy"
down_revision = "20261223_comment_replies_likes"
branch_labels = None
depends_on = None


def upgrade():
    if "hide_follow_lists" not in {
        column["name"] for column in sa.inspect(op.get_bind()).get_columns("user")
    }:
        with op.batch_alter_table("user") as batch:
            batch.add_column(
                sa.Column("hide_follow_lists", sa.Boolean(), nullable=False, server_default=sa.false())
            )
        with op.batch_alter_table("user") as batch:
            batch.alter_column("hide_follow_lists", server_default=None)


def downgrade():
    if "hide_follow_lists" in {
        column["name"] for column in sa.inspect(op.get_bind()).get_columns("user")
    }:
        with op.batch_alter_table("user") as batch:
            batch.drop_column("hide_follow_lists")
