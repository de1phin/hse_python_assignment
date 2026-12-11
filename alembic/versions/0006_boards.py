"""Доски и история смены статусов."""

from alembic import op

revision = "0006"
down_revision = "0005"


def upgrade() -> None:
    if not op.get_bind().connection.driver_connection.in_transaction:
        op.execute("BEGIN IMMEDIATE")
    # Для старых задач точное время перехода неизвестно.
    op.execute("""
        ALTER TABLE tasks ADD COLUMN status_changed_at DATETIME NOT NULL
        DEFAULT '1970-01-01 00:00:00'
    """)
    op.execute("UPDATE tasks SET status_changed_at = updated_at")
    op.execute("""
        ALTER TABLE comments ADD COLUMN new_status VARCHAR(16)
        CHECK (new_status IN ('backlog','todo','in_progress','review',
                              'testing','deploying','done','cancelled'))
    """)
    op.execute("""
        CREATE TABLE boards (
            id INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL,
            name VARCHAR(100) NOT NULL CHECK (length(name) BETWEEN 1 AND 100),
            description VARCHAR(255) NOT NULL DEFAULT ''
                CHECK (length(description) <= 255),
            author_id INTEGER NOT NULL REFERENCES users(id),
            archive_days INTEGER NOT NULL DEFAULT 7 CHECK (archive_days >= 0)
        )
    """)
    op.execute("""
        CREATE TABLE board_queues (
            board_id INTEGER NOT NULL REFERENCES boards(id) ON DELETE CASCADE,
            queue_id INTEGER NOT NULL REFERENCES queues(id),
            PRIMARY KEY (board_id, queue_id)
        )
    """)
    op.execute("""
        CREATE TABLE board_tags (
            board_id INTEGER NOT NULL REFERENCES boards(id) ON DELETE CASCADE,
            tag VARCHAR(10) NOT NULL CHECK (
                length(tag) BETWEEN 2 AND 10 AND tag NOT GLOB '*[^a-z0-9_-]*'
            ),
            PRIMARY KEY (board_id, tag)
        )
    """)


def downgrade() -> None:
    op.drop_table("board_tags")
    op.drop_table("board_queues")
    op.drop_table("boards")
    op.execute("""
        UPDATE comments SET body = body || ' ' || new_status
        WHERE new_status IS NOT NULL
    """)
    op.execute("ALTER TABLE comments DROP COLUMN new_status")
    op.execute("ALTER TABLE tasks DROP COLUMN status_changed_at")
