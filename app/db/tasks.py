from datetime import UTC, datetime

from sqlalchemy import String, cast, func, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import contains_eager, defer, joinedload, selectinload

from app.db.directory import public_profile
from app.db.models import Comment, Queue, Task, TaskTag, User
from app.db.task_links import change_link, other_tasks, task_links
from app.task_schemas import (
    CommentInfo,
    LinkKind,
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
            joinedload(Task.assignee).defer(User.password_hash),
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
        assignee=public_profile(task.assignee) if task.assignee else None,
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
    if filters.assignee_id:
        assigned = Task.assignee_id.in_([v for v in filters.assignee_id if v != "none"])
        if "none" in filters.assignee_id:
            assigned = or_(assigned, Task.assignee_id.is_(None))
        yield assigned
    if filters.tag:
        # Несколько совпавших тегов не должны дублировать задачу.
        yield Task.tags.any(TaskTag.tag.in_(filters.tag))
    date = getattr(Task, filters.sort)
    if filters.since:
        yield date >= utc_naive(filters.since)
    if filters.until:
        yield date < utc_naive(filters.until)


def task_reference(ref: str):
    if ref.isascii() and ref.isdigit() and len(ref) <= 18:
        return Task.id == int(ref)
    prefix, _, number = ref.upper().partition("-")
    if not number.isascii() or not number.isdigit() or len(number) > 18:
        raise TaskNotFound
    return (Queue.name == prefix) & (Task.number == int(number))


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


async def validate_assignee(db: AsyncSession, user_id: int | None) -> None:
    if user_id is not None and not await db.scalar(
        select(User.id).where(User.id == user_id)
    ):
        raise InvalidReference("Исполнитель не найден.")


class TaskStore:
    def __init__(self, engine: AsyncEngine):
        self.sessions = async_sessionmaker(engine)

    async def list_tasks(self, filters: TaskFilters) -> TaskPage:
        where = list(conditions(filters))
        date = getattr(Task, filters.sort)
        order = (
            (date, Task.id)
            if filters.direction == "asc"
            else (date.desc(), Task.id.desc())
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

    async def set_link(self, ref: str, other_id: int, kind: LinkKind | None) -> None:
        async with self.sessions.begin() as db:
            await db.execute(text("BEGIN IMMEDIATE"))
            task_id = await find_task_id(db, ref)
            if await change_link(db, task_id, other_id, kind):
                await db.execute(
                    update(Task)
                    .where(Task.id.in_([task_id, other_id]))
                    .values(updated_at=utc_naive(datetime.now(UTC)))
                )

    async def create(self, data: TaskCreate, author_id: int) -> TaskInfo:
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
            await validate_assignee(db, data.assignee_id)
            now = utc_naive(datetime.now(UTC))
            task = Task(
                queue_id=data.queue_id,
                number=number,
                author_id=author_id,
                assignee_id=data.assignee_id,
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
            return await details(db, await find_task(db, str(task.id)))

    async def edit(self, ref: str, data: TaskEdit, actor_id: int) -> TaskInfo:
        async with self.sessions.begin() as db:
            await db.execute(text("BEGIN IMMEDIATE"))
            task = await find_task(db, ref)
            changes = data.model_dump(exclude_unset=True)
            if "assignee_id" in changes:
                await validate_assignee(db, data.assignee_id)
            previous_status = task.status
            changed = False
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
            return await details(db, task)

    async def comments(self, task_id: int) -> list[CommentInfo]:
        query = (
            select(Comment)
            .options(joinedload(Comment.author).defer(User.password_hash))
            .where(Comment.task_id == task_id)
            .order_by(Comment.created_at, Comment.id)
        )
        async with self.sessions() as db:
            return [comment_info(row) for row in await db.scalars(query)]

    async def comment(self, ref: str, body: str, author_id: int) -> CommentInfo:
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
            return comment_info(row)

    async def edit_comment(
        self, ref: str, comment_id: int, body: str, actor_id: int
    ) -> CommentInfo:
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
            return comment_info(row)
