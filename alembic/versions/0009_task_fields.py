"""Типы задач, несколько исполнителей и мягкое удаление."""

from alembic import op

revision = "0009"
down_revision = "0008"


def upgrade() -> None:
    if not op.get_bind().connection.driver_connection.in_transaction:
        op.execute("BEGIN IMMEDIATE")
    op.execute("""
        ALTER TABLE tasks ADD COLUMN type VARCHAR(16) NOT NULL DEFAULT 'task'
        CHECK (type IN ('task', 'bug', 'research', 'incident'))
    """)
    op.execute("ALTER TABLE tasks ADD COLUMN deleted_at DATETIME")
    op.execute("""
        CREATE TABLE task_assignees (
            task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
            user_id INTEGER NOT NULL REFERENCES users(id),
            position INTEGER NOT NULL CHECK (position >= 0),
            PRIMARY KEY (task_id, user_id)
        )
    """)
    op.create_index("ix_task_assignees_user_id", "task_assignees", ["user_id"])
    op.execute("""
        INSERT INTO task_assignees (task_id, user_id, position)
        SELECT id, assignee_id, 0 FROM tasks WHERE assignee_id IS NOT NULL
    """)
    op.drop_index("ix_tasks_assignee_id", table_name="tasks")
    op.execute("ALTER TABLE tasks DROP COLUMN assignee_id")


def downgrade() -> None:
    if not op.get_bind().connection.driver_connection.in_transaction:
        op.execute("BEGIN IMMEDIATE")
    if (
        op.get_bind()
        .exec_driver_sql("""
        SELECT 1 FROM tasks WHERE deleted_at IS NOT NULL OR type <> 'task'
        UNION ALL SELECT 1 FROM task_assignees WHERE position > 0 LIMIT 1
    """)
        .first()
    ):
        raise RuntimeError("Откат приведёт к потере данных задач.")
    op.execute("ALTER TABLE tasks ADD COLUMN assignee_id INTEGER REFERENCES users(id)")
    op.execute("""
        UPDATE tasks SET assignee_id = (
            SELECT user_id FROM task_assignees WHERE task_id = tasks.id
        )
    """)
    op.create_index("ix_tasks_assignee_id", "tasks", ["assignee_id"])
    op.drop_table("task_assignees")
    op.execute("ALTER TABLE tasks DROP COLUMN deleted_at")
    op.execute("ALTER TABLE tasks DROP COLUMN type")
