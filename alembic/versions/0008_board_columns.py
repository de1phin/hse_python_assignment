"""Колонки и распределение статусов на досках."""

from alembic import op

revision = "0008"
down_revision = "0007"


def upgrade() -> None:
    if not op.get_bind().connection.driver_connection.in_transaction:
        op.execute("BEGIN IMMEDIATE")
    op.execute("""
        CREATE TABLE board_columns (
            board_id INTEGER NOT NULL REFERENCES boards(id) ON DELETE CASCADE,
            position INTEGER NOT NULL CHECK (position BETWEEN 0 AND 7),
            name VARCHAR(100) NOT NULL CHECK (length(name) BETWEEN 1 AND 100),
            PRIMARY KEY (board_id, position),
            UNIQUE (board_id, name)
        )
    """)
    op.execute("""
        CREATE TABLE board_statuses (
            board_id INTEGER NOT NULL,
            status VARCHAR(16) NOT NULL CHECK (status IN (
                'backlog','todo','in_progress','review','testing','deploying',
                'done','cancelled'
            )),
            position INTEGER NOT NULL,
            PRIMARY KEY (board_id, status),
            FOREIGN KEY (board_id, position)
                REFERENCES board_columns(board_id, position) ON DELETE CASCADE
        )
    """)


def downgrade() -> None:
    op.drop_table("board_statuses")
    op.drop_table("board_columns")
