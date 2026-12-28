"""Remove Communities tables.

Revision ID: 20261223_remove_communities
Revises: 20261223_follow_list_privacy
Create Date: 2026-12-23
"""
from alembic import op
import sqlalchemy as sa


revision = "20261223_remove_communities"
down_revision = "20261223_follow_list_privacy"
branch_labels = None
depends_on = None


def upgrade():
    tables = set(sa.inspect(op.get_bind()).get_table_names())
    if "community_members" in tables:
        op.drop_table("community_members")
    if "community" in tables:
        op.drop_table("community")


def downgrade():
    tables = set(sa.inspect(op.get_bind()).get_table_names())
    if "community" not in tables:
        op.create_table(
            "community",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("name", sa.String(length=140), nullable=False),
            sa.Column("slug", sa.String(length=140), nullable=False),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column("category", sa.String(length=80), nullable=True),
            sa.Column("location", sa.String(length=160), nullable=True),
            sa.Column("image", sa.String(length=255), nullable=True),
            sa.Column("is_private", sa.Boolean(), nullable=True),
            sa.Column("owner_id", sa.Integer(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(["owner_id"], ["user.id"]),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("slug"),
        )
    if "community_members" not in tables:
        op.create_table(
            "community_members",
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("community_id", sa.Integer(), nullable=False),
            sa.ForeignKeyConstraint(["community_id"], ["community.id"]),
            sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
            sa.PrimaryKeyConstraint("user_id", "community_id"),
        )
