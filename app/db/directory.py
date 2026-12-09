from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker
from sqlalchemy.orm import defer

from app.db.models import Queue, User
from app.schemas import Profile, QueueInfo
from app.services.ports import Account


class QueueNameTaken(Exception):
    pass


def public_profile(user: User | Account) -> Profile:
    return Profile(
        id=user.id,
        login=user.login,
        name=user.name,
        last_name=user.last_name,
        position=user.position,
        team=user.team,
        avatar_url=f"/api/v1/users/{user.login}/avatar" if user.avatar_key else None,
    )


class Directory:
    def __init__(self, engine: AsyncEngine):
        self.sessions = async_sessionmaker(engine)

    async def users(self) -> list[Profile]:
        query = select(User).options(defer(User.password_hash)).order_by(User.login)
        async with self.sessions() as db:
            return [public_profile(user) for user in await db.scalars(query)]

    async def queues(self) -> list[QueueInfo]:
        query = (
            select(Queue, User)
            .join(User, Queue.author_id == User.id)
            .options(defer(User.password_hash))
            .order_by(Queue.name)
        )
        async with self.sessions() as db:
            return [
                QueueInfo(
                    id=queue.id,
                    name=queue.name,
                    description=queue.description,
                    author=public_profile(author),
                )
                for queue, author in await db.execute(query)
            ]

    async def create_queue(
        self, name: str, description: str, author: Account
    ) -> QueueInfo:
        # Два пользователя могут одновременно выбрать одно название.
        statement = (
            insert(Queue)
            .values(name=name, description=description, author_id=author.id)
            .on_conflict_do_nothing(index_elements=[Queue.name])
            .returning(Queue.id)
        )
        async with self.sessions.begin() as db:
            queue_id = await db.scalar(statement)
            if queue_id is None:
                raise QueueNameTaken
            return QueueInfo(
                id=queue_id,
                name=name,
                description=description,
                author=public_profile(author),
            )
