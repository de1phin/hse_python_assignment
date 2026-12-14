import asyncio
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, HTTPException, Request

from app.api.accounts import Current, find_user
from app.db.directory import QueueNameTaken
from app.schemas import Profile, QueueCreate, QueueInfo
from app.services.recommendations import recommend
from app.task_schemas import ProfileStats, Recommendations

router = APIRouter(prefix="/api/v1")


@router.get("/me/recommendations")
async def recommendations(request: Request, viewer: Current) -> Recommendations:
    tasks = await request.app.state.tasks.recommendation_tasks(viewer.id)
    return await asyncio.to_thread(recommend, tasks)


@router.get("/users")
async def users(request: Request, viewer: Current) -> list[Profile]:
    return await request.app.state.directory.users()


def user_zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError) as exc:
        raise HTTPException(422, "Неизвестный часовой пояс.") from exc


@router.get("/users/{login}/stats")
async def user_stats(
    login: str, request: Request, viewer: Current, timezone: str = "UTC"
) -> ProfileStats:
    user = await find_user(request, viewer, login)
    if user is None:
        raise HTTPException(404, "Пользователь не найден.")
    return await request.app.state.tasks.profile_stats(user.id, user_zone(timezone))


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
