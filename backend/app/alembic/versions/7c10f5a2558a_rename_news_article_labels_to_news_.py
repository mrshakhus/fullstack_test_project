"""Rename news article labels to news_topics

Revision ID: 7c10f5a2558a
Revises: a893971871da
Create Date: 2026-12-18 20:25:35.797276

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "7c10f5a2558a"
down_revision = "a893971871da"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("news_articles", "labels", new_column_name="news_topics")


def downgrade() -> None:
    op.alter_column("news_articles", "news_topics", new_column_name="labels")
