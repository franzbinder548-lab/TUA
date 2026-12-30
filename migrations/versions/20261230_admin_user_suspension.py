"""Support administrator account suspension."""

from alembic import op
import sqlalchemy as sa


revision = "20261230_admin_user_suspension"
down_revision = "20261228_message_read_state"
branch_labels = None
depends_on = None


def upgrade():
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("user")}
    if "is_suspended" not in columns:
        with op.batch_alter_table("user") as batch:
            batch.add_column(
                sa.Column("is_suspended", sa.Boolean(), nullable=False, server_default=sa.false())
            )
        with op.batch_alter_table("user") as batch:
            batch.alter_column("is_suspended", server_default=None)


def downgrade():
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("user")}
    if "is_suspended" in columns:
        with op.batch_alter_table("user") as batch:
            batch.drop_column("is_suspended")
