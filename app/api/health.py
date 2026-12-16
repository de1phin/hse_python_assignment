import asyncio
from typing import Literal

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.db.models import Task

router = APIRouter(tags=["Состояние сервиса"])


class Health(BaseModel):
    status: Literal["ok", "error"]
    database: Literal["ok", "error"]
    redis: Literal["ok", "error", "disabled"]


async def check_database(engine: AsyncEngine) -> bool:
    try:
        async with asyncio.timeout(2), engine.connect() as connection:
            await connection.execute(select(Task.id).limit(1))
        return True
    except (SQLAlchemyError, OSError):
        return False


async def check_redis(redis: Redis | None) -> Literal["ok", "error", "disabled"]:
    if redis is None:
        return "disabled"
    try:
        async with asyncio.timeout(2):
            return "ok" if await redis.ping() else "error"
    except (RedisError, OSError):
        return "error"


@router.get("/api/v1/health", responses={503: {"model": Health}})
async def health(request: Request, response: Response) -> Health:
    state = request.app.state
    database, redis = await asyncio.gather(
        check_database(state.engine), check_redis(state.events.redis)
    )
    ready = database and redis != "error"
    if not ready:
        response.status_code = 503
    return Health(
        status="ok" if ready else "error",
        database="ok" if database else "error",
        redis=redis,
    )
