from datetime import UTC, datetime

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import defer

from app.db.directory import public_profile
from app.db.models import Notification, Queue, Task, User
from app.notification_schemas import Inbox, Kind, NotificationInfo, ReadOne, ReadThrough
from app.task_schemas import STATUSES, TaskRef


def record(
    db: AsyncSession,
    task: Task,
    actor_id: int,
    kind: Kind,
    previous: set[int] | None = None,
    comment_id: int | None = None,
) -> set[int]:
    current = {item.user_id for item in task.assignments}
    recipients = current | {task.author_id} | (previous or set())
    recipients.discard(actor_id)
    for user_id in recipients:
        # При одновременном назначении и смене статуса достаточно одного сообщения.
        event = kind
        if previous is not None:
            if user_id in current and user_id not in previous:
                event = "assigned"
            elif user_id in previous and user_id not in current:
                event = "unassigned"
        db.add(
            Notification(
                recipient_id=user_id,
                actor_id=actor_id,
                task_id=task.id,
                kind=event,
                status=task.status if event == "status" else None,
                comment_id=comment_id,
                created_at=task.updated_at,
            )
        )
    return recipients


async def remove_notifications(db: AsyncSession, task_id: int) -> set[int]:
    statement = (
        delete(Notification)
        .where(Notification.task_id == task_id)
        .returning(Notification.recipient_id)
    )
    return set(await db.scalars(statement))


class NotificationStore:
    def __init__(self, engine: AsyncEngine):
        self.sessions = async_sessionmaker(engine)

    async def inbox(self, user_id: int, before: int | None, limit: int) -> Inbox:
        own = Notification.recipient_id == user_id
        count = select(func.count(Notification.id)).where(
            own, Notification.read_at.is_(None)
        )
        async with self.sessions() as db:
            unread = await db.scalar(count)
            if not limit:
                return Inbox(unread=unread, items=[], has_more=False)
            query = (
                select(Notification, User, Queue.name, Task.number, Task.title)
                .select_from(Notification)
                .join(User, User.id == Notification.actor_id)
                .join(Task, Task.id == Notification.task_id)
                .join(Queue, Queue.id == Task.queue_id)
                .options(defer(User.password_hash))
                .where(own)
                .order_by(Notification.id.desc())
                .limit(limit + 1)
            )
            if before is not None:
                query = query.where(Notification.id < before)
            rows = (await db.execute(query)).all()
            items = [
                NotificationInfo(
                    id=row.id,
                    kind=row.kind,
                    actor=public_profile(actor),
                    task=TaskRef(id=row.task_id, key=f"{queue}-{number}", title=title),
                    status_label=STATUSES[row.status] if row.status else None,
                    comment_id=row.comment_id,
                    created_at=row.created_at.replace(tzinfo=UTC),
                    read=row.read_at is not None,
                )
                for row, actor, queue, number, title in rows[:limit]
            ]
            return Inbox(unread=unread, items=items, has_more=len(rows) > limit)

    async def mark_read(self, user_id: int, data: ReadOne | ReadThrough) -> bool:
        own = Notification.recipient_id == user_id
        async with self.sessions.begin() as db:
            if isinstance(data, ReadOne):
                where = own & (Notification.id == data.id)
            else:
                # Новые сообщения могли прийти, пока список был открыт.
                where = (
                    own
                    & (Notification.id <= data.through_id)
                    & Notification.read_at.is_(None)
                )
            result = await db.execute(
                update(Notification)
                .where(where)
                .values(read_at=func.coalesce(Notification.read_at, datetime.now(UTC)))
            )
            return isinstance(data, ReadThrough) or bool(result.rowcount)
