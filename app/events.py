import asyncio
import logging
from contextlib import asynccontextmanager, contextmanager, suppress
from typing import Literal

from pydantic import BaseModel, ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError

logger = logging.getLogger(__name__)
CHANNEL = "potok:changes"


class Change(BaseModel):
    kind: Literal["task", "board", "archive", "sync", "inbox"]
    ids: list[int] = []
    source: str = ""


class Events:
    def __init__(self, url: str | None):
        self.redis = Redis.from_url(url, socket_connect_timeout=1) if url else None
        self.archive_changed = asyncio.Event()
        self.clients: set[asyncio.Queue[Change]] = set()
        self.connected = False

    @asynccontextmanager
    async def run(self):
        if not self.redis:
            yield
            return
        listener = asyncio.create_task(self._listen())
        try:
            yield
        finally:
            listener.cancel()
            with suppress(asyncio.CancelledError):
                await listener
            await self.redis.aclose()

    @contextmanager
    def subscribe(self):
        queue = asyncio.Queue(maxsize=32)
        self.clients.add(queue)
        try:
            yield queue
        finally:
            self.clients.remove(queue)

    def _deliver(self, event: Change) -> None:
        for queue in self.clients:
            if queue.full():
                # Отставшей вкладке достаточно один раз запросить актуальные данные.
                while not queue.empty():
                    queue.get_nowait()
                queue.put_nowait(Change(kind="sync"))
            else:
                queue.put_nowait(event)

    async def publish(self, event: Change) -> None:
        if self.redis:
            try:
                async with asyncio.timeout(1):
                    count = await self.redis.publish(CHANNEL, event.model_dump_json())
                if count and self.connected:
                    return
            except (RedisError, TimeoutError, OSError):
                logger.warning("Redis недоступен, уведомляем локальные вкладки")
        self._deliver(event)

    async def _listen(self) -> None:
        while True:
            try:
                async with self.redis.pubsub() as subscription:
                    await subscription.subscribe(CHANNEL)
                    async for message in subscription.listen():
                        if message["type"] == "subscribe":
                            # За время переподключения могли пропасть события.
                            self.connected = True
                            self.archive_changed.set()
                            self._deliver(Change(kind="sync"))
                        elif message["type"] == "message":
                            try:
                                self._deliver(
                                    Change.model_validate_json(message["data"])
                                )
                            except ValidationError:
                                logger.warning("Некорректное событие в канале Redis")
            except (RedisError, OSError):
                logger.warning("Потеряна подписка Redis, повтор через 2 секунды")
            finally:
                self.connected = False
            await asyncio.sleep(2)
