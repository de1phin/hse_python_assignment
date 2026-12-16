"""Личные уведомления о задачах."""

from alembic import op

revision = "0010"
down_revision = "0009"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE notifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            recipient_id INTEGER NOT NULL REFERENCES users(id),
            actor_id INTEGER NOT NULL REFERENCES users(id),
            task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
            kind VARCHAR(16) NOT NULL,
            status VARCHAR(16),
            comment_id INTEGER REFERENCES comments(id) ON DELETE CASCADE,
            created_at DATETIME NOT NULL,
            read_at DATETIME,
            CHECK (recipient_id <> actor_id)
        )
    """)
    op.create_index(
        "ix_notifications_recipient", "notifications", ["recipient_id", "id"]
    )
    op.create_index("ix_notifications_task", "notifications", ["task_id"])


def downgrade() -> None:
    op.drop_table("notifications")
