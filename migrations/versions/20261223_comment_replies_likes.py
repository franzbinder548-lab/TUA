"""Add comment replies and likes.

Revision ID: 20261223_comment_replies_likes
Revises: 20261223_user_notes
Create Date: 2026-12-23
"""
from alembic import op
import sqlalchemy as sa


revision = "20261223_comment_replies_likes"
down_revision = "20261223_user_notes"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "parent_id" not in {column["name"] for column in inspector.get_columns("comment")}:
        if bind.dialect.name == "sqlite":
            op.execute(
                "ALTER TABLE comment ADD COLUMN parent_id INTEGER "
                "REFERENCES comment(id) ON DELETE CASCADE"
            )
        else:
            op.add_column(
                "comment",
                sa.Column("parent_id", sa.Integer(), sa.ForeignKey("comment.id", ondelete="CASCADE"), nullable=True),
            )
    if "ix_comment_parent_id" not in {index["name"] for index in sa.inspect(bind).get_indexes("comment")}:
        op.create_index("ix_comment_parent_id", "comment", ["parent_id"])
    if "comment_likes" not in sa.inspect(bind).get_table_names():
        op.create_table(
            "comment_likes",
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("comment_id", sa.Integer(), nullable=False),
            sa.ForeignKeyConstraint(["comment_id"], ["comment.id"]),
            sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
            sa.PrimaryKeyConstraint("user_id", "comment_id"),
        )


def downgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if "comment_likes" in tables:
        op.drop_table("comment_likes")
    if "comment" in tables and "ix_comment_parent_id" in {
        index["name"] for index in sa.inspect(bind).get_indexes("comment")
    }:
        op.drop_index("ix_comment_parent_id", table_name="comment")
    if "comment" in tables and "parent_id" in {
        column["name"] for column in sa.inspect(bind).get_columns("comment")
    }:
        with op.batch_alter_table("comment") as batch:
            batch.drop_column("parent_id")
