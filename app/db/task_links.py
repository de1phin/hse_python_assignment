from sqlalchemy import and_, case, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Queue, Task, TaskLink
from app.task_schemas import LinkInfo, LinkKind

REVERSE: dict[str, LinkKind] = {
    "parent": "subtask",
    "subtask": "parent",
    "blocks": "waits_for",
    "waits_for": "blocks",
    "related": "related",
}


class InvalidLink(Exception):
    pass


def other_tasks(task_id: int):
    return (
        select(TaskLink.target_id)
        .where(TaskLink.source_id == task_id)
        .union_all(select(TaskLink.source_id).where(TaskLink.target_id == task_id))
    )


async def task_links(db: AsyncSession, task_id: int) -> list[LinkInfo]:
    outgoing = TaskLink.source_id == task_id
    other = case((outgoing, TaskLink.target_id), else_=TaskLink.source_id)
    query = (
        select(TaskLink, Task.id, Queue.name, Task.number, Task.title)
        .join_from(TaskLink, Task, Task.id == other)
        .join(Task.queue)
        .where(or_(outgoing, TaskLink.target_id == task_id))
        .order_by(Queue.name, Task.number)
    )
    return [
        LinkInfo(
            id=other_id,
            key=f"{queue}-{number}",
            title=title,
            kind=link.kind if link.source_id == task_id else REVERSE[link.kind],
        )
        for link, other_id, queue, number, title in await db.execute(query)
    ]


async def check_parent(db: AsyncSession, child: int, parent: int) -> None:
    parents = select(TaskLink.target_id).where(TaskLink.kind == "parent")
    if await db.scalar(parents.where(TaskLink.source_id == child)):
        raise InvalidLink("У подзадачи уже есть родительская задача.")

    # Поднимаемся от нового родителя до корня.
    chain = parents.where(TaskLink.source_id == parent).cte(recursive=True)
    chain = chain.union(parents.where(TaskLink.source_id == chain.c.target_id))
    if await db.scalar(select(chain.c.target_id).where(chain.c.target_id == child)):
        raise InvalidLink("Эта связь создаст цикл в иерархии задач.")


async def change_link(
    db: AsyncSession, source: int, target: int, kind: LinkKind | None
) -> bool:
    if source == target:
        raise InvalidLink("Нельзя связать задачу с самой собой.")
    if not await db.scalar(
        select(Task.id).where(Task.id == target, Task.deleted_at.is_(None))
    ):
        raise InvalidLink("Связанная задача не найдена.")

    # Храним направление от подзадачи к родителю и от блокирующей задачи к зависимой.
    if kind in ("subtask", "waits_for") or (kind == "related" and source > target):
        source, target = target, source
        kind = REVERSE[kind]

    link = await db.scalar(
        select(TaskLink).where(
            or_(
                and_(TaskLink.source_id == source, TaskLink.target_id == target),
                and_(TaskLink.source_id == target, TaskLink.target_id == source),
            )
        )
    )
    if link:
        if link.kind == kind and link.source_id == source:
            return False
        await db.delete(link)
        await db.flush()
    if kind is None:
        return link is not None
    if kind == "parent":
        await check_parent(db, source, target)
    db.add(TaskLink(source_id=source, target_id=target, kind=kind))
    return True
