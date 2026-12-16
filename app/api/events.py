import asyncio
from typing import Literal

from anyio import CancelScope
from fastapi import APIRouter, Request, WebSocket, WebSocketDisconnect

from app.api.accounts import current_user
from app.events import Change
from app.services.ports import Unauthorized

router = APIRouter()


async def notify(request: Request, kind: Literal["task", "board"], *ids: int) -> None:
    source = request.headers.get("x-tab-id", "")
    await request.app.state.events.publish(
        Change(kind=kind, ids=list(ids), source=source[:32])
    )


async def notify_inbox(request: Request, recipients: set[int]) -> None:
    if recipients:
        await request.app.state.events.publish(
            Change(kind="inbox", ids=sorted(recipients))
        )


async def send_changes(
    socket: WebSocket, queue: asyncio.Queue[Change], user_id: int
) -> None:
    await socket.send_json({"kind": "sync"})
    loop = asyncio.get_running_loop()
    check = loop.time() + 30
    while True:
        if loop.time() >= check:
            await current_user(socket)
            check = loop.time() + 30
        try:
            async with asyncio.timeout_at(check):
                change = await queue.get()
        except TimeoutError:
            continue
        if change.kind == "inbox":
            if user_id in change.ids:
                await socket.send_json({"kind": "inbox"})
        else:
            await socket.send_json(change.model_dump())


@router.websocket("/api/v1/events")
async def events(socket: WebSocket):
    origin = socket.headers.get("origin")
    scheme = "https" if socket.url.scheme == "wss" else "http"
    if origin and origin != f"{scheme}://{socket.url.netloc}":
        return await socket.close(code=1008)
    try:
        viewer = await current_user(socket)
        with socket.app.state.events.subscribe() as queue:
            await socket.accept()
            sender = asyncio.create_task(send_changes(socket, queue, viewer.id))
            receiver = asyncio.create_task(socket.receive())
            try:
                await asyncio.wait(
                    (sender, receiver), return_when=asyncio.FIRST_COMPLETED
                )
                if sender.done():
                    await sender
                elif receiver.result()["type"] != "websocket.disconnect":
                    await socket.close(code=1008)
            finally:
                sender.cancel()
                receiver.cancel()
                # Даём обеим корутинам завершиться при закрытии соединения.
                with CancelScope(shield=True):
                    await asyncio.gather(sender, receiver, return_exceptions=True)
    except Unauthorized:
        await socket.close(code=4401)
    except WebSocketDisconnect:
        pass
