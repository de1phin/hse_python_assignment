import asyncio
import logging
from datetime import UTC, datetime

from redis.exceptions import RedisError, WatchError
from sqlalchemy.exc import SQLAlchemyError

from app.db.boards import BoardStore
from app.events import Change, Events

logger = logging.getLogger(__name__)
SCHEDULE = "potok:archive"


class ArchiveTimers:
    def __init__(self, boards: BoardStore, events: Events):
        self.boards = boards
        self.events = events

    async def tick(self, now: datetime, rebuild: bool = False) -> None:
        redis = self.events.redis
        if redis is None:
            return
        async with redis.pipeline() as pipe:
            # Два процесса могут одновременно заметить один и тот же срок.
            await pipe.watch(SCHEDULE)
            due = await pipe.zrangebyscore(SCHEDULE, "-inf", now.timestamp())
            if not due and not rebuild:
                return
            ids = {int(value) for value in due}
            deadlines = await self.boards.archive_deadlines(
                now, None if rebuild else ids
            )
            pipe.multi()
            if rebuild:
                pipe.delete(SCHEDULE)
            else:
                pipe.zrem(SCHEDULE, *due)
            if deadlines:
                pipe.zadd(SCHEDULE, deadlines)
            await pipe.execute()

        if ids:
            await self.events.publish(Change(kind="archive", ids=sorted(ids)))

    async def run(self) -> None:
        if self.events.redis is None:
            return
        changed = self.events.archive_changed
        changed.set()
        while True:
            rebuild = changed.is_set()
            changed.clear()
            try:
                async with asyncio.timeout(10):
                    await self.tick(datetime.now(UTC), rebuild)
            except WatchError:
                if rebuild:
                    changed.set()
            except (RedisError, OSError, SQLAlchemyError):
                logger.warning(
                    "Не удалось обновить расписание архивации", exc_info=True
                )
                changed.set()
                await asyncio.sleep(2)
            try:
                await asyncio.wait_for(changed.wait(), timeout=1)
            except TimeoutError:
                pass
