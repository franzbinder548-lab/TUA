"""Add voice attachments to messages.

Revision ID: 20261228_message_audio
Revises: 20261228_profile_cover_position
Create Date: 2026-12-28
"""
from alembic import op
import sqlalchemy as sa


revision = "20261228_message_audio"
down_revision = "20261228_profile_cover_position"
branch_labels = None
depends_on = None


def upgrade():
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("message")}
    if "audio" not in columns:
        op.add_column("message", sa.Column("audio", sa.String(length=255), nullable=True))


def downgrade():
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("message")}
    if "audio" in columns:
        op.drop_column("message", "audio")
