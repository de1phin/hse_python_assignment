from typing import Annotated

from fastapi import APIRouter, Query, Request

from app.api.accounts import Current
from app.task_schemas import (
    CommentCreate,
    CommentInfo,
    TaskCreate,
    TaskEdit,
    TaskFilters,
    TaskInfo,
    TaskPage,
)

router = APIRouter(prefix="/api/v1/tasks", tags=["Задачи"])
Filters = Annotated[TaskFilters, Query()]


@router.get("")
async def list_tasks(request: Request, viewer: Current, filters: Filters) -> TaskPage:
    return await request.app.state.tasks.list_tasks(filters)


@router.post("", status_code=201)
async def create_task(data: TaskCreate, request: Request, viewer: Current) -> TaskInfo:
    return await request.app.state.tasks.create(data, viewer.id)


@router.get("/{ref}")
async def get_task(ref: str, request: Request, viewer: Current) -> TaskInfo:
    return await request.app.state.tasks.get(ref)


@router.patch("/{ref}")
async def edit_task(
    ref: str, data: TaskEdit, request: Request, viewer: Current
) -> TaskInfo:
    return await request.app.state.tasks.edit(ref, data, viewer.id)


@router.get("/{ref}/comments")
async def list_comments(
    ref: str, request: Request, viewer: Current
) -> list[CommentInfo]:
    tasks = request.app.state.tasks
    task = await tasks.get(ref)
    return await tasks.comments(task.id)


@router.post("/{ref}/comments", status_code=201)
async def comment(
    ref: str, data: CommentCreate, request: Request, viewer: Current
) -> CommentInfo:
    return await request.app.state.tasks.comment(ref, data.body, viewer.id)
