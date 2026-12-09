from fastapi import APIRouter, HTTPException, Request

from app.api.accounts import Current
from app.db.directory import QueueNameTaken
from app.schemas import Profile, QueueCreate, QueueInfo

router = APIRouter(prefix="/api/v1")


@router.get("/users")
async def users(request: Request, viewer: Current) -> list[Profile]:
    return await request.app.state.directory.users()


@router.get("/queues")
async def queues(request: Request, viewer: Current) -> list[QueueInfo]:
    return await request.app.state.directory.queues()


@router.post("/queues", status_code=201)
async def create_queue(
    data: QueueCreate, request: Request, viewer: Current
) -> QueueInfo:
    try:
        return await request.app.state.directory.create_queue(
            data.name, data.description, viewer
        )
    except QueueNameTaken as exc:
        raise HTTPException(409, "Очередь с таким названием уже существует.") from exc
