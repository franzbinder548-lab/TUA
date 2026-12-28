"""Add saved profile cover crop positions.

Revision ID: 20261228_profile_cover_position
Revises: 20261228_push_subscriptions
Create Date: 2026-12-28
"""
from alembic import op
import sqlalchemy as sa


revision = "20261228_profile_cover_position"
down_revision = "20261228_push_subscriptions"
branch_labels = None
depends_on = None


def upgrade():
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("user")}
    if "cover_position_x" not in columns or "cover_position_y" not in columns:
        with op.batch_alter_table("user") as batch:
            if "cover_position_x" not in columns:
                batch.add_column(sa.Column("cover_position_x", sa.Integer(), nullable=False, server_default="50"))
            if "cover_position_y" not in columns:
                batch.add_column(sa.Column("cover_position_y", sa.Integer(), nullable=False, server_default="50"))
        with op.batch_alter_table("user") as batch:
            if "cover_position_x" not in columns:
                batch.alter_column("cover_position_x", server_default=None)
            if "cover_position_y" not in columns:
                batch.alter_column("cover_position_y", server_default=None)


def downgrade():
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("user")}
    if "cover_position_x" in columns or "cover_position_y" in columns:
        with op.batch_alter_table("user") as batch:
            if "cover_position_y" in columns:
                batch.drop_column("cover_position_y")
            if "cover_position_x" in columns:
                batch.drop_column("cover_position_x")
