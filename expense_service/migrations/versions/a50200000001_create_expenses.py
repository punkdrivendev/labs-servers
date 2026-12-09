"""Create independent expense tables."""

import sqlalchemy as sa
from alembic import op

revision = "a50200000001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "categories",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=True),
    )
    op.create_index("ix_categories_user_id", "categories", ["user_id"])
    op.create_table(
        "records",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column(
            "category_id",
            sa.Integer(),
            sa.ForeignKey("categories.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("amount", sa.Numeric(), nullable=False),
    )
    op.create_index("ix_records_user_id", "records", ["user_id"])
    op.create_index("ix_records_category_id", "records", ["category_id"])


def downgrade():
    op.drop_table("records")
    op.drop_table("categories")
