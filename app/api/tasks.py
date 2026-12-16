from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request

from app.api.accounts import Current
from app.api.events import notify, notify_inbox
from app.db.tasks import CommentNotEditable, CommentNotFound
from app.task_schemas import (
    CommentBody,
    CommentInfo,
    Identifier,
    LinkInput,
    TaskCreate,
    TaskEdit,
    TaskFilters,
    TaskInfo,
    TaskPage,
    TaskRef,
)

router = APIRouter(prefix="/api/v1/tasks", tags=["Задачи"])
Filters = Annotated[TaskFilters, Query()]


@router.get("")
async def list_tasks(request: Request, viewer: Current, filters: Filters) -> TaskPage:
    return await request.app.state.tasks.list_tasks(filters)


@router.post("", status_code=201)
async def create_task(data: TaskCreate, request: Request, viewer: Current) -> TaskInfo:
    task, recipients = await request.app.state.tasks.create(data, viewer.id)
    await notify(request, "task", task.id)
    await notify_inbox(request, recipients)
    return task


@router.get("/{ref}")
async def get_task(ref: str, request: Request, viewer: Current) -> TaskInfo:
    return await request.app.state.tasks.get(ref)


@router.patch("/{ref}")
async def edit_task(
    ref: str, data: TaskEdit, request: Request, viewer: Current
) -> TaskInfo:
    task, recipients = await request.app.state.tasks.edit(ref, data, viewer.id)
    if data.model_fields_set & {"status", "tags"}:
        request.app.state.events.archive_changed.set()
    await notify(request, "task", task.id)
    await notify_inbox(request, recipients)
    return task


@router.delete("/{ref}", status_code=204)
async def delete_task(ref: str, request: Request, viewer: Current) -> None:
    task_id, recipients = await request.app.state.tasks.delete(ref)
    request.app.state.events.archive_changed.set()
    await notify(request, "task", task_id)
    await notify_inbox(request, recipients)


@router.get("/{ref}/link-options")
async def link_options(
    ref: str, request: Request, viewer: Current, q: str = ""
) -> list[TaskRef]:
    return await request.app.state.tasks.link_options(ref, q)


@router.put("/{ref}/links/{other_id}", status_code=204)
async def set_link(
    ref: str, other_id: Identifier, data: LinkInput, request: Request, viewer: Current
) -> None:
    task_id = await request.app.state.tasks.set_link(ref, other_id, data.kind)
    if task_id is not None:
        await notify(request, "task", task_id, other_id)


@router.delete("/{ref}/links/{other_id}", status_code=204)
async def remove_link(
    ref: str, other_id: Identifier, request: Request, viewer: Current
) -> None:
    task_id = await request.app.state.tasks.set_link(ref, other_id, None)
    if task_id is not None:
        await notify(request, "task", task_id, other_id)


@router.get("/{ref}/comments")
async def list_comments(
    ref: str, request: Request, viewer: Current
) -> list[CommentInfo]:
    tasks = request.app.state.tasks
    task = await tasks.get(ref)
    return await tasks.comments(task.id)


@router.post("/{ref}/comments", status_code=201)
async def comment(
    ref: str, data: CommentBody, request: Request, viewer: Current
) -> CommentInfo:
    task_id, result, recipients = await request.app.state.tasks.comment(
        ref, data.body, viewer.id
    )
    await notify(request, "task", task_id)
    await notify_inbox(request, recipients)
    return result


@router.patch("/{ref}/comments/{comment_id}")
async def edit_comment(
    ref: str,
    comment_id: Identifier,
    data: CommentBody,
    request: Request,
    viewer: Current,
) -> CommentInfo:
    try:
        task_id, result = await request.app.state.tasks.edit_comment(
            ref, comment_id, data.body, viewer.id
        )
    except CommentNotFound as exc:
        raise HTTPException(404, "Комментарий не найден.") from exc
    except CommentNotEditable as exc:
        raise HTTPException(403, "Этот комментарий нельзя изменить.") from exc
    await notify(request, "task", task_id)
    return result
