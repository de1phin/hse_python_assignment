from collections import Counter
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import String, case, cast, delete, func, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import contains_eager, defer, joinedload, selectinload

from app.db.directory import public_profile
from app.db.models import Comment, Queue, Task, TaskAssignee, TaskLink, TaskTag, User
from app.db.notifications import record, remove_notifications
from app.db.task_links import change_link, other_tasks, task_links
from app.services.recommendations import TaskText
from app.task_schemas import (
    TASK_TYPES,
    CommentInfo,
    LinkKind,
    ProfileStats,
    TaskCreate,
    TaskEdit,
    TaskFilters,
    TaskInfo,
    TaskPage,
    TaskRef,
    TaskSummary,
)


class TaskNotFound(Exception):
    pass


class CommentNotFound(Exception):
    pass


class CommentNotEditable(Exception):
    pass


class InvalidReference(Exception):
    pass


def utc_naive(value: datetime) -> datetime:
    # SQLite не хранит часовой пояс. Все даты в базе ведём в UTC.
    return value.astimezone(UTC).replace(tzinfo=None)


def task_query():
    return (
        select(Task)
        .join(Task.queue)
        .options(
            contains_eager(Task.queue),
            joinedload(Task.author).defer(User.password_hash),
            selectinload(Task.assignments)
            .joinedload(TaskAssignee.user)
            .defer(User.password_hash),
            selectinload(Task.tags),
        )
    )


def summary(task: Task) -> TaskSummary:
    return TaskSummary(
        id=task.id,
        key=f"{task.queue.name}-{task.number}",
        queue_id=task.queue_id,
        title=task.title,
        author=public_profile(task.author),
        type=task.type,
        assignees=[public_profile(a.user) for a in task.assignments],
        status=task.status,
        tags=[item.tag for item in task.tags],
        created_at=task.created_at.replace(tzinfo=UTC),
        updated_at=task.updated_at.replace(tzinfo=UTC),
    )


async def details(db: AsyncSession, task: Task) -> TaskInfo:
    return TaskInfo(
        **summary(task).model_dump(),
        description=task.description,
        links=await task_links(db, task.id),
    )


def comment_info(row: Comment) -> CommentInfo:
    return CommentInfo(
        id=row.id,
        author=public_profile(row.author),
        body=row.body,
        new_status=row.new_status,
        created_at=row.created_at.replace(tzinfo=UTC),
    )


def conditions(filters: TaskFilters):
    yield Task.deleted_at.is_(None)
    query = filters.q.strip().casefold()
    if query:
        key = Queue.name + "-" + cast(Task.number, String)
        yield or_(
            func.casefold(Task.title).contains(query, autoescape=True),
            func.casefold(key).contains(query, autoescape=True),
        )
    if filters.queue_id:
        yield Task.queue_id.in_(filters.queue_id)
    if filters.author_id:
        yield Task.author_id.in_(filters.author_id)
    if filters.status:
        yield Task.status.in_(filters.status)
    if filters.type:
        yield Task.type.in_(filters.type)
    if filters.assignee_id:
        assigned = Task.assignments.any(
            TaskAssignee.user_id.in_([v for v in filters.assignee_id if v != "none"])
        )
        if "none" in filters.assignee_id:
            assigned = or_(assigned, ~Task.assignments.any())
        yield assigned
    if filters.tag:
        # Несколько совпавших тегов не должны дублировать задачу.
        yield Task.tags.any(TaskTag.tag.in_(filters.tag))
    date = Task.updated_at if filters.sort == "updated_at" else Task.created_at
    if filters.since:
        yield date >= utc_naive(filters.since)
    if filters.until:
        yield date < utc_naive(filters.until)


def task_reference(ref: str):
    active = Task.deleted_at.is_(None)
    if ref.isascii() and ref.isdigit() and len(ref) <= 18:
        return active & (Task.id == int(ref))
    prefix, _, number = ref.upper().partition("-")
    if not number.isascii() or not number.isdigit() or len(number) > 18:
        raise TaskNotFound
    return active & (Queue.name == prefix) & (Task.number == int(number))


async def find_task_id(db: AsyncSession, ref: str) -> int:
    query = select(Task.id).join(Task.queue).where(task_reference(ref))
    task_id = await db.scalar(query)
    if task_id is None:
        raise TaskNotFound
    return task_id


async def find_task(db: AsyncSession, ref: str) -> Task:
    task = await db.scalar(task_query().where(task_reference(ref)))
    if task is None:
        raise TaskNotFound
    return task


async def assignments(db: AsyncSession, ids: list[int]) -> list[TaskAssignee]:
    if not ids:
        return []
    found = await db.scalars(select(User.id).where(User.id.in_(ids)))
    if set(found) != set(ids):
        raise InvalidReference("Исполнитель не найден.")
    return [TaskAssignee(user_id=user_id, position=i) for i, user_id in enumerate(ids)]


class TaskStore:
    def __init__(self, engine: AsyncEngine):
        self.sessions = async_sessionmaker(engine)

    async def recommendation_tasks(self, user_id: int) -> list[TaskText]:
        completed = (Task.status == "done") & Task.assignments.any(
            TaskAssignee.user_id == user_id
        )
        available = Task.status.in_(("backlog", "todo")) & ~Task.assignments.any()
        query = (
            select(
                Task.id,
                Queue.name,
                Task.number,
                Task.title,
                Task.description,
                func.group_concat(TaskTag.tag, " ").label("tags"),
                Task.status,
            )
            .join(Task.queue)
            .outerjoin(Task.tags)
            .where(Task.deleted_at.is_(None), completed | available)
            .group_by(Task.id)
        )
        async with self.sessions() as db:
            return [
                TaskText(
                    id=row.id,
                    key=f"{row.name}-{row.number}",
                    title=row.title,
                    description=row.description,
                    tags=row.tags or "",
                    completed=row.status == "done",
                )
                for row in await db.execute(query)
            ]

    async def profile_stats(self, user_id: int, zone: ZoneInfo) -> ProfileStats:
        query = (
            select(Task.created_at, Task.status, Task.status_changed_at)
            .join(Task.assignments)
            .where(TaskAssignee.user_id == user_id, Task.deleted_at.is_(None))
        )
        created, completed = Counter(), Counter()
        async with self.sessions() as db:
            async for start, status, changed in await db.stream(query):
                created[start.replace(tzinfo=UTC).astimezone(zone).date()] += 1
                if status == "done":
                    completed[changed.replace(tzinfo=UTC).astimezone(zone).date()] += 1
        return ProfileStats(created=created, completed=completed)

    async def list_tasks(self, filters: TaskFilters) -> TaskPage:
        where = list(conditions(filters))
        if filters.sort == "type":
            # Сортируем по названиям, которые видит пользователь.
            field = case(TASK_TYPES, value=Task.type)
        else:
            field = getattr(Task, filters.sort)
        order = (
            (field, Task.id)
            if filters.direction == "asc"
            else (field.desc(), Task.id.desc())
        )
        count = select(func.count()).select_from(Task).join(Task.queue).where(*where)
        query = (
            task_query()
            .options(defer(Task.description))
            .where(*where)
            .order_by(*order)
            .offset((filters.page - 1) * filters.page_size)
            .limit(filters.page_size)
        )
        async with self.sessions() as db:
            total = await db.scalar(count)
            items = [summary(task) for task in await db.scalars(query)]
            return TaskPage(
                items=items, total=total, page=filters.page, page_size=filters.page_size
            )

    async def get(self, ref: str) -> TaskInfo:
        async with self.sessions() as db:
            return await details(db, await find_task(db, ref))

    async def link_options(self, ref: str, q: str) -> list[TaskRef]:
        async with self.sessions() as db:
            task_id = await find_task_id(db, ref)
            q = q.strip()
            if not q:
                return []
            key = Queue.name + "-" + cast(Task.number, String)
            query = (
                select(Task.id, key, Task.title)
                .join(Task.queue)
                .where(
                    Task.id != task_id,
                    Task.id.not_in(other_tasks(task_id)),
                    *conditions(TaskFilters(q=q)),
                )
                .order_by((key == q.upper()).desc(), Task.id.desc())
                .limit(5)
            )
            return [
                TaskRef(id=row_id, key=key, title=title)
                for row_id, key, title in await db.execute(query)
            ]

    async def set_link(
        self, ref: str, other_id: int, kind: LinkKind | None
    ) -> int | None:
        async with self.sessions.begin() as db:
            await db.execute(text("BEGIN IMMEDIATE"))
            task_id = await find_task_id(db, ref)
            if await change_link(db, task_id, other_id, kind):
                await db.execute(
                    update(Task)
                    .where(Task.id.in_([task_id, other_id]))
                    .values(updated_at=utc_naive(datetime.now(UTC)))
                )
                return task_id
            return None

    async def create(
        self, data: TaskCreate, author_id: int
    ) -> tuple[TaskInfo, set[int]]:
        async with self.sessions.begin() as db:
            # Выдача номера и создание задачи откатываются вместе.
            number = await db.scalar(
                update(Queue)
                .where(Queue.id == data.queue_id)
                .values(last_number=Queue.last_number + 1)
                .returning(Queue.last_number)
            )
            if number is None:
                raise InvalidReference("Очередь не найдена.")
            assigned = await assignments(db, data.assignee_ids)
            now = utc_naive(datetime.now(UTC))
            task = Task(
                queue_id=data.queue_id,
                number=number,
                author_id=author_id,
                assignments=assigned,
                type=data.type,
                title=data.title,
                description=data.description,
                status="backlog",
                status_changed_at=now,
                tags=[TaskTag(tag=tag) for tag in data.tags],
                created_at=now,
                updated_at=now,
            )
            db.add(task)
            await db.flush()
            task = await find_task(db, str(task.id))
            recipients = record(db, task, author_id, "created")
            return await details(db, task), recipients

    async def edit(
        self, ref: str, data: TaskEdit, actor_id: int
    ) -> tuple[TaskInfo, set[int]]:
        async with self.sessions.begin() as db:
            await db.execute(text("BEGIN IMMEDIATE"))
            task = await find_task(db, ref)
            changes = data.model_dump(exclude_unset=True)
            previous_status = task.status
            previous = {item.user_id for item in task.assignments}
            recipients = set()
            changed = False
            if "assignee_ids" in changes:
                ids = changes.pop("assignee_ids")
                if ids != [a.user_id for a in task.assignments]:
                    task.assignments = await assignments(db, ids)
                    changed = True
            if "tags" in changes:
                tags = changes.pop("tags")
                if tags != [item.tag for item in task.tags]:
                    task.tags = [TaskTag(tag=tag) for tag in tags]
                    changed = True
            for field, value in changes.items():
                if getattr(task, field) != value:
                    setattr(task, field, value)
                    changed = True
            if changed:
                task.updated_at = utc_naive(datetime.now(UTC))
                if task.status != previous_status:
                    task.status_changed_at = task.updated_at
                    db.add(
                        Comment(
                            task_id=task.id,
                            author_id=actor_id,
                            body="сменил статус на",
                            new_status=task.status,
                            created_at=task.updated_at,
                        )
                    )
                await db.flush()
                db.expire(task)
                task = await find_task(db, ref)
                kind = "status" if task.status != previous_status else "updated"
                recipients = record(db, task, actor_id, kind, previous)
            return await details(db, task), recipients

    async def delete(self, ref: str) -> tuple[int, set[int]]:
        async with self.sessions.begin() as db:
            await db.execute(text("BEGIN IMMEDIATE"))
            task_id = await find_task_id(db, ref)
            now = utc_naive(datetime.now(UTC))
            await db.execute(
                update(Task)
                .where(Task.id == task_id)
                .values(deleted_at=now, updated_at=now)
            )
            # Удаляем связи в обе стороны, чтобы освободить подзадачи.
            await db.execute(
                update(Task)
                .where(Task.id.in_(other_tasks(task_id)))
                .values(updated_at=now)
            )
            await db.execute(
                delete(TaskLink).where(
                    or_(TaskLink.source_id == task_id, TaskLink.target_id == task_id)
                )
            )
            return task_id, await remove_notifications(db, task_id)

    async def comments(self, task_id: int) -> list[CommentInfo]:
        query = (
            select(Comment)
            .options(joinedload(Comment.author).defer(User.password_hash))
            .where(Comment.task_id == task_id)
            .order_by(Comment.created_at, Comment.id)
        )
        async with self.sessions() as db:
            return [comment_info(row) for row in await db.scalars(query)]

    async def comment(
        self, ref: str, body: str, author_id: int
    ) -> tuple[int, CommentInfo, set[int]]:
        async with self.sessions.begin() as db:
            await db.execute(text("BEGIN IMMEDIATE"))
            task = await find_task(db, ref)
            task.updated_at = utc_naive(datetime.now(UTC))
            row = Comment(
                task_id=task.id,
                body=body,
                author=await db.get(
                    User, author_id, options=[defer(User.password_hash)]
                ),
                created_at=task.updated_at,
            )
            db.add(row)
            await db.flush()
            recipients = record(db, task, author_id, "comment", comment_id=row.id)
            return task.id, comment_info(row), recipients

    async def edit_comment(
        self, ref: str, comment_id: int, body: str, actor_id: int
    ) -> tuple[int, CommentInfo]:
        async with self.sessions.begin() as db:
            await db.execute(text("BEGIN IMMEDIATE"))
            task = await find_task(db, ref)
            row = await db.scalar(
                select(Comment)
                .options(joinedload(Comment.author).defer(User.password_hash))
                .where(Comment.id == comment_id, Comment.task_id == task.id)
            )
            if row is None:
                raise CommentNotFound
            if row.author_id != actor_id or row.new_status is not None:
                raise CommentNotEditable
            if row.body != body:
                row.body = body
                task.updated_at = utc_naive(datetime.now(UTC))
            return task.id, comment_info(row)
