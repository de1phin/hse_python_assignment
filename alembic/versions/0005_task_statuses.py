"""Добавляем тестирование и выкладку к статусам задач."""

from alembic import op

revision = "0005"
down_revision = "0004"

OLD_STATUSES = "'backlog','todo','in_progress','review','done','cancelled'"


def replace_status(allowed: str) -> None:
    # SQLite не позволяет изменить CHECK у существующего столбца.
    if not op.get_bind().connection.driver_connection.in_transaction:
        op.execute("BEGIN IMMEDIATE")
    op.drop_index("ix_tasks_status", table_name="tasks")
    op.execute("ALTER TABLE tasks RENAME COLUMN status TO previous_status")
    op.execute(f"""
        ALTER TABLE tasks ADD COLUMN status VARCHAR(16) NOT NULL
        DEFAULT 'backlog' CHECK (status IN ({allowed}))
    """)
    op.execute("UPDATE tasks SET status = previous_status")
    op.execute("ALTER TABLE tasks DROP COLUMN previous_status")
    op.create_index("ix_tasks_status", "tasks", ["status"])


def upgrade() -> None:
    replace_status(OLD_STATUSES + ",'testing','deploying'")


def downgrade() -> None:
    op.execute("UPDATE tasks SET status = 'review' WHERE status = 'testing'")
    op.execute("UPDATE tasks SET status = 'in_progress' WHERE status = 'deploying'")
    replace_status(OLD_STATUSES)
