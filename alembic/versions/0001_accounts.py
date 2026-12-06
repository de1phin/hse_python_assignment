"""Профили, сеансы и очередь удаления файлов."""

from alembic import op

revision = "0001"
down_revision = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE users (
            id INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL,
            login VARCHAR(64) NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            name VARCHAR(80) NOT NULL DEFAULT '',
            position VARCHAR(80) NOT NULL DEFAULT '',
            team VARCHAR(80) NOT NULL DEFAULT '',
            avatar_key TEXT UNIQUE
        )
    """)
    op.execute("""
        CREATE TABLE sessions (
            digest VARCHAR(64) PRIMARY KEY NOT NULL,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            expires INTEGER NOT NULL
        )
    """)
    op.execute("CREATE INDEX ix_sessions_user_id ON sessions (user_id)")
    op.execute("CREATE INDEX ix_sessions_expires ON sessions (expires)")
    op.execute("""
        CREATE TABLE pending_file_deletions (
            object_key TEXT PRIMARY KEY NOT NULL,
            delete_after INTEGER NOT NULL
        )
    """)


def downgrade() -> None:
    op.execute("DROP TABLE pending_file_deletions")
    op.execute("DROP TABLE sessions")
    op.execute("DROP TABLE users")
