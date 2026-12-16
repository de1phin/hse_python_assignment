import asyncio
import os
from uuid import uuid4

import pytest
from starlette.websockets import WebSocketDisconnect

from app.events import Change, Events
from tests.factories import create, login, queue

EVENTS = "/api/v1/events"
BOARDS = "/api/v1/boards"
TASKS = "/api/v1/tasks"


def test_private_stream(client):
    with pytest.raises(WebSocketDisconnect), client.websocket_connect(EVENTS):
        pass
    login(client, "alice")
    headers = {"origin": "https://another.example"}
    with (
        pytest.raises(WebSocketDisconnect),
        client.websocket_connect(EVENTS, headers=headers),
    ):
        pass


def test_changes_after_commit(client):
    login(client, "alice")
    web = queue(client, "WEB")
    first = create(client, web)
    path = TASKS + "/" + first["key"]
    with client.websocket_connect(EVENTS) as ws:
        assert ws.receive_json() == {"kind": "sync"}
        assert client.patch(path, json={"assignee_ids": [999]}).status_code == 422
        other = create(client, web)
        assert ws.receive_json() == {"kind": "task", "ids": [other["id"]], "source": ""}

        headers = {"X-Tab-Id": "first"}
        client.patch(path, json={"status": "done"}, headers=headers).raise_for_status()
        assert ws.receive_json() == {
            "kind": "task",
            "ids": [first["id"]],
            "source": "first",
        }
        assert client.get(path).json()["status"] == "done"

        comments = path + "/comments"
        result = client.post(comments, json={"body": "Комментарий"}).raise_for_status()
        assert ws.receive_json()["ids"] == [first["id"]]
        url = comments + "/" + str(result.json()["id"])
        client.patch(url, json={"body": "Изменение"}).raise_for_status()
        assert ws.receive_json()["ids"] == [first["id"]]

        link = path + "/links/" + str(other["id"])
        client.put(link, json={"kind": "related"}).raise_for_status()
        assert ws.receive_json()["ids"] == [first["id"], other["id"]]
        client.delete(link).raise_for_status()
        assert ws.receive_json()["ids"] == [first["id"], other["id"]]
        client.delete(path).raise_for_status()
        assert ws.receive_json()["ids"] == [first["id"]]

        board = (
            client.post(BOARDS, json={"name": "Разработка"}).raise_for_status().json()
        )
        event = {"kind": "board", "ids": [board["id"]], "source": ""}
        assert ws.receive_json() == event
        url = BOARDS + "/" + str(board["id"])
        client.patch(url, json={"archive_days": 5}).raise_for_status()
        assert ws.receive_json() == event


def test_slow_subscriber():
    events = Events(None)
    with events.subscribe() as slow, events.subscribe() as fast:
        for i in range(slow.maxsize + 1):
            change = Change(kind="task", ids=[i])
            asyncio.run(events.publish(change))
            assert fast.get_nowait() == change
        assert slow.get_nowait().kind == "sync"
    assert not events.clients


@pytest.mark.skipif(not os.getenv("REDIS_URL"), reason="Нужен Redis")
def test_redis_between_workers(monkeypatch):
    monkeypatch.setattr("app.events.CHANNEL", "test:" + uuid4().hex)

    async def exchange():
        first = Events(os.environ["REDIS_URL"])
        second = Events(os.environ["REDIS_URL"])
        async with asyncio.timeout(5), first.run(), second.run():
            with first.subscribe() as local, second.subscribe() as remote:
                assert (await local.get()).kind == "sync"
                assert (await remote.get()).kind == "sync"
                change = Change(kind="task", ids=[1, 2])
                await first.publish(change)
                assert await remote.get() == change
                assert await local.get() == change

    asyncio.run(exchange())


def test_redis_failure_does_not_break_writes(client, monkeypatch):
    from unittest.mock import AsyncMock

    from redis.exceptions import ConnectionError

    login(client, "alice")
    web = queue(client, "WEB")
    redis = AsyncMock()
    redis.publish.side_effect = ConnectionError()
    monkeypatch.setattr(client.app.state.events, "redis", redis)
    with client.websocket_connect(EVENTS) as ws:
        assert ws.receive_json()["kind"] == "sync"
        task = create(client, web)
        redis.publish.assert_awaited_once()
        assert ws.receive_json()["ids"] == [task["id"]]
        assert client.get(TASKS + "/" + task["key"]).status_code == 200
