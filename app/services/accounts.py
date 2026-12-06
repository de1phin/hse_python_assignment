import asyncio
import secrets
import time

from app.services.ports import Account, Accounts, Unauthorized
from app.services.security import hash_password, session_digest, verify_password

SESSION_SECONDS = 7 * 24 * 60 * 60


class WrongPassword(Exception):
    pass


class AccountService:
    def __init__(self, accounts: Accounts):
        self.accounts = accounts
        # Ограничиваем расход памяти при параллельных вызовах Argon2.
        self._slots = asyncio.Semaphore(2)

    async def register(self, login: str, password: str) -> Account:
        async with self._slots:
            encoded = await asyncio.to_thread(hash_password, password)
        return await self.accounts.create(login, encoded)

    async def login(
        self, login: str, password: str, previous: str
    ) -> tuple[Account, str]:
        account = await self.accounts.find(login)
        async with self._slots:
            if account is None:
                # По времени ответа не должно быть понятно, существует ли логин.
                await asyncio.to_thread(hash_password, password)
                raise Unauthorized
            valid = await asyncio.to_thread(
                verify_password, password, account.password_hash
            )
        if not valid:
            raise Unauthorized
        return account, await self.issue_session(account, previous)

    async def issue_session(
        self, account: Account, previous: str, *, rotating: bool = False
    ) -> str:
        token = secrets.token_urlsafe(32)
        await self.accounts.start_session(
            account,
            session_digest(token),
            int(time.time()) + SESSION_SECONDS,
            session_digest(previous),
            rotating=rotating,
        )
        return token

    async def change_password(self, account: Account, old: str, new: str) -> None:
        async with self._slots:
            if not await asyncio.to_thread(verify_password, old, account.password_hash):
                raise WrongPassword
            encoded = await asyncio.to_thread(hash_password, new)
        await self.accounts.change_password(account, encoded)
