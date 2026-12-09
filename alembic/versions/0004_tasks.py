"""Задачи, теги и комментарии. Номера выдаются отдельно в каждой очереди."""

from alembic import op

revision = "0004"
down_revision = "0003"


def upgrade() -> None:
    op.execute("ALTER TABLE queues ADD COLUMN last_number INTEGER NOT NULL DEFAULT 0")
    op.execute("""
        CREATE TABLE tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL,
            queue_id INTEGER NOT NULL REFERENCES queues(id),
            number INTEGER NOT NULL CHECK (number > 0),
            title VARCHAR(200) NOT NULL CHECK (length(title) BETWEEN 1 AND 200),
            description TEXT NOT NULL CHECK (length(description) <= 20000),
            author_id INTEGER NOT NULL REFERENCES users(id),
            assignee_id INTEGER REFERENCES users(id),
            status VARCHAR(16) NOT NULL CHECK (
                status IN ('backlog','todo','in_progress','review','done','cancelled')
            ),
            created_at DATETIME NOT NULL,
            updated_at DATETIME NOT NULL,
            UNIQUE (queue_id, number)
        )
    """)
    for field in ("author_id", "assignee_id", "status", "created_at", "updated_at"):
        op.create_index(f"ix_tasks_{field}", "tasks", [field])
    op.execute("""
        CREATE TABLE task_tags (
            task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
            tag VARCHAR(10) NOT NULL CHECK (
                length(tag) BETWEEN 2 AND 10 AND tag NOT GLOB '*[^a-z0-9_-]*'
            ),
            PRIMARY KEY (task_id, tag)
        )
    """)
    op.create_index("ix_task_tags_tag", "task_tags", ["tag"])
    op.execute("""
        CREATE TABLE comments (
            id INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL,
            task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
            author_id INTEGER NOT NULL REFERENCES users(id),
            body TEXT NOT NULL CHECK (length(body) BETWEEN 1 AND 2048),
            created_at DATETIME NOT NULL
        )
    """)
    op.create_index("ix_comments_task_id", "comments", ["task_id"])


def downgrade() -> None:
    op.drop_table("comments")
    op.drop_table("task_tags")
    op.drop_table("tasks")
    op.execute("ALTER TABLE queues DROP COLUMN last_number")
