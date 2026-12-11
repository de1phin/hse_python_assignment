import sqlite3
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config

from app.db.database import migrate


def test_task_status_upgrade(settings):
    path = settings.database_path
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.attributes["database_path"] = path
    command.upgrade(config, "0004")
    with sqlite3.connect(path) as db:
        db.executescript("""
            INSERT INTO users (login, password_hash) VALUES ('alice', '');
            INSERT INTO queues (name, author_id, last_number) VALUES ('WEB', 1, 1);
            INSERT INTO tasks (queue_id, number, title, description, author_id,
                               status, created_at, updated_at)
            VALUES (1, 1, 'Задача', '', 1, 'review',
                    CURRENT_TIMESTAMP, CURRENT_TIMESTAMP);
            INSERT INTO task_tags (task_id, tag) VALUES (1, 'ui');
            INSERT INTO comments (task_id, author_id, body, created_at)
            VALUES (1, 1, 'Текст', CURRENT_TIMESTAMP);
        """)
    migrate(path)
    with sqlite3.connect(path) as db:
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        assert db.execute("""
            SELECT t.status, q.last_number, tags.tag, c.body
            FROM tasks t JOIN queues q ON q.id = t.queue_id
            JOIN task_tags tags ON tags.task_id = t.id
            JOIN comments c ON c.task_id = t.id
        """).fetchall() == [("review", 1, "ui", "Текст")]
        assert db.execute(
            "SELECT status_changed_at = updated_at FROM tasks"
        ).fetchone() == (1,)
        assert db.execute("SELECT new_status FROM comments").fetchone() == (None,)
        db.execute("UPDATE tasks SET status = 'deploying'")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE tasks SET status = 'unknown'")
