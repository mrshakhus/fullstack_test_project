"""Add habits and daily completions

Revision ID: b8b5de0ace7f
Revises: 44251fd718e3
Create Date: 2026-12-12 09:19:01.157774

"""
import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision = "b8b5de0ace7f"
down_revision = "44251fd718e3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "habits",
        sa.Column("guest_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_habits_guest_id_created_at_id", "habits", ["guest_id", "created_at", "id"])
    op.create_table(
        "habit_completions",
        sa.Column("habit_id", sa.Uuid(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.ForeignKeyConstraint(["habit_id"], ["habits.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("habit_id", "day"),
    )


def downgrade() -> None:
    op.drop_table("habit_completions")
    op.drop_index("ix_habits_guest_id_created_at_id", table_name="habits")
    op.drop_table("habits")
