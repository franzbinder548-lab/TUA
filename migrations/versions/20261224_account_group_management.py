"""Add account status and group management fields.

Revision ID: 20261224_account_group_management
Revises: 20261223_remove_communities
Create Date: 2026-12-24
"""
from alembic import op
import sqlalchemy as sa


revision = "20261224_account_group_management"
down_revision = "20261223_remove_communities"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())

    if "user" in tables and "is_active" not in {
        column["name"] for column in sa.inspect(bind).get_columns("user")
    }:
        with op.batch_alter_table("user") as batch:
            batch.add_column(sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()))
        with op.batch_alter_table("user") as batch:
            batch.alter_column("is_active", server_default=None)

    if "conversation" in tables:
        columns = {column["name"] for column in sa.inspect(bind).get_columns("conversation")}
        foreign_keys = {
            foreign_key.get("name")
            for foreign_key in sa.inspect(bind).get_foreign_keys("conversation")
        }
        with op.batch_alter_table("conversation") as batch:
            if "picture" not in columns:
                batch.add_column(sa.Column("picture", sa.String(length=255), nullable=True))
            if "created_by_id" not in columns:
                batch.add_column(sa.Column("created_by_id", sa.Integer(), nullable=True))
            if "fk_conversation_created_by_id_user" not in foreign_keys:
                batch.create_foreign_key(
                    "fk_conversation_created_by_id_user",
                    "user",
                    ["created_by_id"],
                    ["id"],
                    ondelete="SET NULL",
                )
        op.execute(
            "UPDATE conversation SET created_by_id = ("
            "SELECT user_id FROM conversation_participant "
            "WHERE conversation_id = conversation.id ORDER BY id LIMIT 1"
            ") WHERE is_group = 1 AND created_by_id IS NULL"
        )


def downgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if "conversation" in tables:
        columns = {column["name"] for column in sa.inspect(bind).get_columns("conversation")}
        foreign_keys = {
            foreign_key.get("name")
            for foreign_key in sa.inspect(bind).get_foreign_keys("conversation")
        }
        if "picture" in columns or "created_by_id" in columns:
            with op.batch_alter_table("conversation") as batch:
                if "fk_conversation_created_by_id_user" in foreign_keys:
                    batch.drop_constraint("fk_conversation_created_by_id_user", type_="foreignkey")
                if "created_by_id" in columns:
                    batch.drop_column("created_by_id")
                if "picture" in columns:
                    batch.drop_column("picture")

    if "user" in tables and "is_active" in {
        column["name"] for column in sa.inspect(bind).get_columns("user")
    }:
        with op.batch_alter_table("user") as batch:
            batch.drop_column("is_active")
