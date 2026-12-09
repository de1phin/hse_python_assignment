"""Очереди задач и их авторы."""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"


def upgrade() -> None:
    op.create_table(
        "queues",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(16), nullable=False, unique=True),
        sa.Column("description", sa.String(255), nullable=False, server_default=""),
        sa.Column("author_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.CheckConstraint(
            "length(name) BETWEEN 3 AND 16 AND name NOT GLOB '*[^A-Z]*'"
        ),
        sa.CheckConstraint("length(description) <= 255"),
        sqlite_autoincrement=True,
    )


def downgrade() -> None:
    op.drop_table("queues")
