from fastapi import APIRouter, Request

from app.api.accounts import Current
from app.api.events import notify
from app.board_schemas import BoardCreate, BoardFilters, BoardInfo, BoardView
from app.task_schemas import Identifier

router = APIRouter(prefix="/api/v1/boards", tags=["Доски"])


@router.get("")
async def list_boards(request: Request, viewer: Current) -> list[BoardInfo]:
    return await request.app.state.boards.list_boards()


@router.post("", status_code=201)
async def create_board(
    data: BoardCreate, request: Request, viewer: Current
) -> BoardInfo:
    board = await request.app.state.boards.create(data, viewer.id)
    request.app.state.events.archive_changed.set()
    await notify(request, "board", board.id)
    return board


@router.get("/{board_id}")
async def get_board(
    board_id: Identifier, request: Request, viewer: Current
) -> BoardView:
    return await request.app.state.boards.get(board_id)


@router.patch("/{board_id}")
async def edit_board(
    board_id: Identifier, data: BoardFilters, request: Request, viewer: Current
) -> BoardInfo:
    board = await request.app.state.boards.edit(board_id, data)
    request.app.state.events.archive_changed.set()
    await notify(request, "board", board.id)
    return board
