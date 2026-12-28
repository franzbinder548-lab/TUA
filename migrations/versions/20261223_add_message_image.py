"""Add image attachments to messages.

Revision ID: 20261223_message_image
Revises:
Create Date: 2026-12-23
"""
from alembic import op
import sqlalchemy as sa


revision = "20261223_message_image"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("message")}
    if "image" not in columns:
        op.add_column("message", sa.Column("image", sa.String(length=255), nullable=True))


def downgrade():
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("message")}
    if "image" in columns:
        op.drop_column("message", "image")
