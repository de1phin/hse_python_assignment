import os
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from redis import Redis

from app.events import Change
from app.main import create_app
from tests.factories import create, login, queue
from tests.test_boards import BOARDS, TASKS, board, columns, edit


def test_nearest_deadline_per_board(client):
    login(client, "alice")
    web = queue(client, "WEB")
    api = queue(client, "API")
    short = board(client, queue_ids=[web], tags=["ui", "ux"], archive_days=1)["id"]
    long = board(client, archive_days=3)["id"]
    board(client, archive_days=0)
    board(client, tags=["other"])
    for queue_id, tag in [(api, "ui"), (web, "db"), (web, "ux"), (web, "ui")]:
        task = create(client, queue_id, tags=[tag])
        edit(client, task["key"], status="cancelled" if tag == "ux" else "done")

    def deadline(key, days):
        task = client.get(f"{TASKS}/{key}").json()
        return datetime.fromisoformat(task["updated_at"]) + timedelta(days=days)

    first = deadline("WEB-2", 1)
    second = deadline("WEB-3", 1)
    other = deadline("API-1", 3)
    query = client.app.state.boards.archive_deadlines
    assert client.portal.call(query, datetime.now(UTC)) == {
        short: first.timestamp(),
        long: other.timestamp(),
    }
    assert client.portal.call(query, first, {short}) == {short: second.timestamp()}
    assert client.portal.call(query, second) == {long: other.timestamp()}
    assert client.portal.call(query, other + timedelta(days=1)) == {}


@pytest.mark.skipif(not os.getenv("REDIS_URL"), reason="Нужен Redis")
def test_redis_archive(settings, monkeypatch):
    url = os.environ["REDIS_URL"]
    channel = "test:" + uuid4().hex
    key = channel + ":archive"
    monkeypatch.setattr("app.events.CHANNEL", channel)
    monkeypatch.setattr("app.services.archive.SCHEDULE", key)
    settings = replace(settings, redis_url=url)

    class Clock:
        offset = timedelta()

        @classmethod
        def now(cls, tz):
            return datetime.now(tz) + cls.offset

    monkeypatch.setattr("app.services.archive.datetime", Clock)
    monkeypatch.setattr("app.db.boards.datetime", Clock)

    def wait_for(expected):
        end = time.monotonic() + 5
        while time.monotonic() < end:
            current = {int(k): v for k, v in redis.zrange(key, 0, -1, withscores=True)}
            if current == expected:
                return
            time.sleep(0.02)
        assert current == expected

    with Redis.from_url(url) as redis, redis.pubsub() as messages:
        messages.subscribe(channel)
        assert messages.get_message(timeout=3)["type"] == "subscribe"
        try:
            with TestClient(create_app(settings)) as client:
                login(client, "alice")
                web = queue(client, "WEB")
                short = board(client, archive_days=1)["id"]
                long = board(client, archive_days=2, tags=["ui"])["id"]
                task = create(client, web, tags=["ui"])
                ref = task["key"]
                done = edit(client, ref, status="done")
                start = datetime.fromisoformat(done["updated_at"]).timestamp()
                wait_for({short: start + 86400, long: start + 172800})
                edit(client, ref, tags=[])
                wait_for({short: start + 86400})
                client.patch(f"{BOARDS}/{long}", json={"tags": []}).raise_for_status()
                wait_for({short: start + 86400, long: start + 172800})
                edit(client, ref, status="todo")
                wait_for({})
                done = edit(client, ref, status="cancelled")
                start = datetime.fromisoformat(done["updated_at"]).timestamp()
                wait_for({short: start + 86400, long: start + 172800})
                cookies = client.cookies

            # После перезапуска Redis набор сроков пуст.
            redis.delete(key)
            with TestClient(create_app(settings), cookies=cookies) as client:
                wait_for({short: start + 86400, long: start + 172800})
                Clock.offset = timedelta(days=1)
                event = None
                while message := messages.get_message(timeout=5):
                    event = Change.model_validate_json(message["data"])
                    if event.kind == "archive":
                        break
                assert event == Change(kind="archive", ids=[short])
                wait_for({long: start + 172800})
                assert columns(client, short)[3] == []
                assert columns(client, long)[3] == [ref]
                assert client.get(f"{TASKS}/{ref}").json() == done
                client.delete(f"{TASKS}/{ref}").raise_for_status()
                wait_for({})
        finally:
            redis.delete(key)
