"""Add per-device web push subscriptions.

Revision ID: 20261228_push_subscriptions
Revises: 20261224_account_group_management
Create Date: 2026-12-28
"""
from alembic import op
import sqlalchemy as sa


revision = "20261228_push_subscriptions"
down_revision = "20261224_account_group_management"
branch_labels = None
depends_on = None


def upgrade():
    if "push_subscription" not in sa.inspect(op.get_bind()).get_table_names():
        op.create_table(
            "push_subscription",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("endpoint", sa.String(length=2048), nullable=False),
            sa.Column("p256dh", sa.String(length=255), nullable=False),
            sa.Column("auth", sa.String(length=255), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(["user_id"], ["user.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("endpoint", name="unique_push_subscription_endpoint"),
        )
        op.create_index("ix_push_subscription_user_id", "push_subscription", ["user_id"])


def downgrade():
    if "push_subscription" in sa.inspect(op.get_bind()).get_table_names():
        op.drop_index("ix_push_subscription_user_id", table_name="push_subscription")
        op.drop_table("push_subscription")
