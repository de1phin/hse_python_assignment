from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request

from app.api.accounts import Current
from app.api.events import notify_inbox
from app.notification_schemas import Inbox, ReadOne, ReadThrough
from app.task_schemas import Identifier

router = APIRouter(prefix="/api/v1/me/notifications", tags=["Уведомления"])


@router.get("")
async def inbox(
    request: Request,
    viewer: Current,
    before: Identifier | None = None,
    limit: Annotated[int, Query(ge=0, le=100)] = 20,
) -> Inbox:
    return await request.app.state.notifications.inbox(viewer.id, before, limit)


@router.patch("", status_code=204)
async def mark_read(
    data: ReadOne | ReadThrough, request: Request, viewer: Current
) -> None:
    found = await request.app.state.notifications.mark_read(viewer.id, data)
    if not found:
        raise HTTPException(404, "Уведомление не найдено.")
    await notify_inbox(request, {viewer.id})
