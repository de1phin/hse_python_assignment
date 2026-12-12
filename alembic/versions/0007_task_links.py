"""Связи задач."""

from alembic import op

revision = "0007"
down_revision = "0006"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE task_links (
            source_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
            target_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
            kind VARCHAR(10) NOT NULL CHECK (kind IN ('parent', 'blocks', 'related')),
            PRIMARY KEY (source_id, target_id),
            CHECK (source_id <> target_id)
        )
    """)
    op.create_index("ix_task_links_target_id", "task_links", ["target_id"])
    op.execute("""
        CREATE UNIQUE INDEX uq_task_parent ON task_links(source_id)
        WHERE kind = 'parent'
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_task_pair ON task_links(
            min(source_id, target_id), max(source_id, target_id)
        )
    """)


def downgrade() -> None:
    op.drop_table("task_links")
