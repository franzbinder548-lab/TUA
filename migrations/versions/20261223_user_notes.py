"""Add 24-hour user notes.

Revision ID: 20261223_user_notes
Revises: 20261223_message_image
Create Date: 2026-12-23
"""
from alembic import op
import sqlalchemy as sa


revision = "20261223_user_notes"
down_revision = "20261223_message_image"
branch_labels = None
depends_on = None


def upgrade():
    if "user_note" not in sa.inspect(op.get_bind()).get_table_names():
        op.create_table(
            "user_note",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("text", sa.String(length=60), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("expires_at", sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(["user_id"], ["user.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("user_id", name="unique_user_note_user"),
        )
        op.create_index("ix_user_note_expires_at", "user_note", ["expires_at"])


def downgrade():
    if "user_note" in sa.inspect(op.get_bind()).get_table_names():
        op.drop_table("user_note")
