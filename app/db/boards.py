from datetime import UTC, datetime, timedelta
from math import ceil

from sqlalchemy import func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import aliased, defer, joinedload, selectinload

from app.board_schemas import (
    BoardColumn,
    BoardCreate,
    BoardFilters,
    BoardInfo,
    BoardTicket,
    BoardView,
    ColumnConfig,
    default_columns,
)
from app.db.directory import public_profile
from app.db.models import (
    Board,
    BoardLane,
    BoardStatus,
    BoardTag,
    Queue,
    Task,
    TaskLink,
    User,
)
from app.db.tasks import InvalidReference, conditions, summary, task_query, utc_naive
from app.task_schemas import STATUSES, TaskFilters, TaskRef

FINISHED = ("done", "cancelled")


class BoardNotFound(Exception):
    pass


def board_query():
    return select(Board).options(
        joinedload(Board.author).defer(User.password_hash),
        selectinload(Board.queues),
        selectinload(Board.tags),
        selectinload(Board.columns).joinedload(BoardLane.statuses),
    )


def visible_tasks(board: Board, now: datetime):
    filters = TaskFilters(
        queue_id=[q.id for q in board.queues], tag=[item.tag for item in board.tags]
    )
    yield from conditions(filters)
    # Срок действует только на этой доске. Большие значения не помещаются в timedelta.
    if board.archive_days < now.toordinal():
        cutoff = now - timedelta(days=board.archive_days)
        yield or_(Task.status.not_in(FINISHED), Task.status_changed_at > cutoff)


def board_info(board: Board) -> BoardInfo:
    columns = []
    for lane in board.columns:
        assigned = {item.status for item in lane.statuses}
        columns.append(
            ColumnConfig(
                name=lane.name, statuses=[s for s in STATUSES if s in assigned]
            )
        )
    return BoardInfo(
        id=board.id,
        name=board.name,
        description=board.description,
        author=public_profile(board.author),
        queue_ids=[q.id for q in board.queues],
        queue_names=[q.name for q in board.queues],
        tags=[item.tag for item in board.tags],
        archive_days=board.archive_days,
        columns=columns or default_columns(),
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
    if "columns" in data.model_fields_set:
        # Освобождаем имена и позиции до перестановки в той же транзакции.
        if board.columns:
            board.columns.clear()
            await db.flush()
        board.columns = [
            BoardLane(
                position=i,
                name=column.name,
                statuses=[BoardStatus(status=s) for s in column.statuses],
            )
            for i, column in enumerate(data.columns)
        ]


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

    async def archive_deadlines(
        self, now: datetime, board_ids: set[int] | None = None
    ) -> dict[int, float]:
        query = (
            select(Board)
            .where(Board.archive_days > 0)
            .options(
                selectinload(Board.queues).load_only(Queue.id),
                selectinload(Board.tags),
            )
        )
        if board_ids is not None:
            query = query.where(Board.id.in_(board_ids))
        deadlines = {}
        async with self.sessions() as db:
            for board in await db.scalars(query):
                first = await db.scalar(
                    select(func.min(Task.status_changed_at)).where(
                        Task.status.in_(FINISHED), *visible_tasks(board, utc_naive(now))
                    )
                )
                if first is not None:
                    start = first.replace(tzinfo=UTC).timestamp()
                    deadlines[board.id] = start + board.archive_days * 86400
        return deadlines

    async def get(self, board_id: int) -> BoardView:
        async with self.sessions() as db:
            board = await find_board(db, board_id)
            info = board_info(board)
            now = utc_naive(datetime.now(UTC))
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
                .where(*visible_tasks(board, now))
            )
            columns = [BoardColumn(**c.model_dump()) for c in info.columns]
            by_status = {
                status: column for column in columns for status in column.statuses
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
                **info.model_dump(exclude={"columns"}),
                columns=columns,
                refresh_after=refresh_after,
            )
