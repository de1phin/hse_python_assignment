from datetime import UTC, datetime, timedelta
from math import ceil

from sqlalchemy import or_, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import aliased, defer, joinedload, selectinload

from app.board_schemas import (
    BoardColumn,
    BoardCreate,
    BoardFilters,
    BoardInfo,
    BoardTicket,
    BoardView,
)
from app.db.directory import public_profile
from app.db.models import Board, BoardTag, Queue, Task, TaskLink, User
from app.db.tasks import InvalidReference, conditions, summary, task_query, utc_naive
from app.task_schemas import TaskFilters, TaskRef

FINISHED = ("done", "cancelled")
COLUMNS = {
    "Ожидает выполнения": ("backlog", "todo"),
    "В работе": ("in_progress", "testing", "review"),
    "Ждет выкладки": ("deploying",),
    "Завершены": FINISHED,
}


class BoardNotFound(Exception):
    pass


def board_query():
    return select(Board).options(
        joinedload(Board.author).defer(User.password_hash),
        selectinload(Board.queues),
        selectinload(Board.tags),
    )


def board_info(board: Board) -> BoardInfo:
    return BoardInfo(
        id=board.id,
        name=board.name,
        description=board.description,
        author=public_profile(board.author),
        queue_ids=[q.id for q in board.queues],
        queue_names=[q.name for q in board.queues],
        tags=[item.tag for item in board.tags],
        archive_days=board.archive_days,
    )


async def find_board(db: AsyncSession, board_id: int) -> Board:
    board = await db.scalar(board_query().where(Board.id == board_id))
    if board is None:
        raise BoardNotFound
    return board


async def apply_filters(db: AsyncSession, board: Board, data: BoardFilters) -> None:
    if "queue_ids" in data.model_fields_set:
        queues = list(
            await db.scalars(
                select(Queue).where(Queue.id.in_(data.queue_ids)).order_by(Queue.name)
            )
        )
        if len(queues) != len(set(data.queue_ids)):
            raise InvalidReference("Очередь не найдена.")
        board.queues = queues
    if "tags" in data.model_fields_set:
        board.tags = [BoardTag(tag=tag) for tag in sorted(set(data.tags))]
    if "archive_days" in data.model_fields_set:
        board.archive_days = data.archive_days


class BoardStore:
    def __init__(self, engine: AsyncEngine):
        self.sessions = async_sessionmaker(engine)

    async def list_boards(self) -> list[BoardInfo]:
        async with self.sessions() as db:
            rows = await db.scalars(board_query().order_by(Board.name, Board.id))
            return [board_info(board) for board in rows]

    async def create(self, data: BoardCreate, author_id: int) -> BoardInfo:
        async with self.sessions.begin() as db:
            board = Board(
                name=data.name, description=data.description, author_id=author_id
            )
            await apply_filters(db, board, data)
            db.add(board)
            await db.flush()
            return board_info(await find_board(db, board.id))

    async def edit(self, board_id: int, data: BoardFilters) -> BoardInfo:
        if not data.model_fields_set:
            raise InvalidReference("Нет изменений.")
        async with self.sessions.begin() as db:
            await db.execute(text("BEGIN IMMEDIATE"))
            board = await find_board(db, board_id)
            await apply_filters(db, board, data)
            return board_info(board)

    async def get(self, board_id: int) -> BoardView:
        async with self.sessions() as db:
            board = await find_board(db, board_id)
            info = board_info(board)
            filters = TaskFilters(queue_id=info.queue_ids, tag=info.tags)
            parent = aliased(Task)
            parent_queue = aliased(Queue)
            query = (
                task_query()
                .options(defer(Task.description))
                .outerjoin(
                    TaskLink,
                    (TaskLink.source_id == Task.id) & (TaskLink.kind == "parent"),
                )
                .outerjoin(parent, parent.id == TaskLink.target_id)
                .outerjoin(parent_queue, parent_queue.id == parent.queue_id)
                .add_columns(parent.id, parent_queue.name, parent.number, parent.title)
                .where(*conditions(filters))
            )
            now = utc_naive(datetime.now(UTC))
            # Архивация влияет только на выборку этой доски.
            if board.archive_days < now.toordinal():
                cutoff = now - timedelta(days=board.archive_days)
                query = query.where(
                    or_(Task.status.not_in(FINISHED), Task.status_changed_at > cutoff)
                )
            columns = {name: BoardColumn(name=name) for name in COLUMNS}
            by_status = {
                status: columns[name]
                for name, statuses in COLUMNS.items()
                for status in statuses
            }
            refresh_after = None
            rows = await db.execute(
                query.order_by(Task.updated_at.desc(), Task.id.desc())
            )
            for task, parent_id, prefix, number, title in rows:
                parent_ref = None
                if parent_id is not None:
                    parent_ref = TaskRef(
                        id=parent_id, key=f"{prefix}-{number}", title=title
                    )
                ticket = BoardTicket(**summary(task).model_dump(), parent=parent_ref)
                by_status[task.status].items.append(ticket)
                if task.status in FINISHED:
                    elapsed = (now - task.status_changed_at).total_seconds()
                    remaining = ceil(board.archive_days * 86400 - elapsed)
                    if refresh_after is None or remaining < refresh_after:
                        refresh_after = remaining
            return BoardView(
                **info.model_dump(),
                columns=list(columns.values()),
                refresh_after=refresh_after,
            )
