import time

from sqlalchemy import delete, select, text, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.db.models import PendingDeletion, Session, User
from app.services.ports import Account, LoginTaken, StorageError, Unauthorized


def snapshot(row: User) -> Account:
    return Account(
        id=row.id,
        login=row.login,
        password_hash=row.password_hash,
        name=row.name,
        last_name=row.last_name,
        position=row.position,
        team=row.team,
        avatar_key=row.avatar_key,
    )


class SqlAccounts:
    def __init__(self, engine: AsyncEngine):
        self.sessions = async_sessionmaker(engine, expire_on_commit=False)

    async def create(self, login: str, password_hash: str) -> Account:
        statement = (
            insert(User)
            .values(login=login, password_hash=password_hash)
            .on_conflict_do_nothing(index_elements=[User.login])
            .returning(User)
        )
        async with self.sessions.begin() as db:
            user = await db.scalar(statement)
            if user is None:
                raise LoginTaken
            return snapshot(user)

    async def find(self, login: str) -> Account | None:
        async with self.sessions() as db:
            user = await db.scalar(select(User).where(User.login == login))
            return snapshot(user) if user else None

    async def authenticated(self, digest: str) -> Account:
        statement = (
            select(User)
            .join(Session)
            .where(Session.digest == digest, Session.expires > int(time.time()))
        )
        async with self.sessions() as db:
            user = await db.scalar(statement)
            if user is None:
                raise Unauthorized
            return snapshot(user)

    async def start_session(
        self,
        account: Account,
        digest: str,
        expires: int,
        previous: str,
        *,
        rotating: bool = False,
    ) -> None:
        async with self.sessions.begin() as db:
            now = int(time.time())
            await db.execute(delete(Session).where(Session.expires <= now))
            removed = await db.scalar(
                delete(Session)
                .where(Session.digest == previous)
                .returning(Session.user_id)
            )
            if rotating and removed != account.id:
                raise Unauthorized
            # С момента проверки пользователь мог сменить пароль.
            user = await db.get(User, account.id)
            if user is None or user.password_hash != account.password_hash:
                raise Unauthorized
            db.add(Session(digest=digest, user_id=account.id, expires=expires))

    async def logout(self, digest: str) -> None:
        async with self.sessions.begin() as db:
            await db.execute(delete(Session).where(Session.digest == digest))

    async def change_password(self, account: Account, new_hash: str) -> None:
        async with self.sessions.begin() as db:
            changed = await db.scalar(
                update(User)
                .where(
                    User.id == account.id,
                    User.password_hash == account.password_hash,
                )
                .values(password_hash=new_hash)
                .returning(User.id)
            )
            if changed is None:
                raise Unauthorized
            await db.execute(delete(Session).where(Session.user_id == account.id))

    async def update(self, user_id: int, changes: dict[str, str]) -> Account:
        async with self.sessions.begin() as db:
            row = await db.scalar(
                update(User).where(User.id == user_id).values(**changes).returning(User)
            )
            if row is None:
                raise Unauthorized
            return snapshot(row)

    async def stage(self, key: str) -> None:
        # Если загрузка прервётся, файл удалим по этому ключу.
        async with self.sessions.begin() as db:
            deadline = int(time.time()) + 3600
            db.add(PendingDeletion(object_key=key, delete_after=deadline))

    async def set_avatar(self, user_id: int, key: str | None) -> Account:
        async with self.sessions.begin() as db:
            # При одновременной смене фото удаляем только предыдущий файл.
            await db.execute(text("BEGIN IMMEDIATE"))
            user = await db.get(User, user_id)
            if user is None:
                raise Unauthorized
            now = int(time.time())
            if key is not None:
                activated = await db.scalar(
                    delete(PendingDeletion)
                    .where(
                        PendingDeletion.object_key == key,
                        PendingDeletion.delete_after > now,
                    )
                    .returning(PendingDeletion.object_key)
                )
                if not activated:
                    raise StorageError
            if user.avatar_key:
                db.add(PendingDeletion(object_key=user.avatar_key, delete_after=now))
            user.avatar_key = key
            return snapshot(user)

    async def pending(self) -> list[str]:
        async with self.sessions() as db:
            keys = await db.scalars(
                select(PendingDeletion.object_key).where(
                    PendingDeletion.delete_after <= int(time.time())
                )
            )
            return list(keys)

    async def forget(self, key: str) -> None:
        async with self.sessions.begin() as db:
            await db.execute(
                delete(PendingDeletion).where(PendingDeletion.object_key == key)
            )
