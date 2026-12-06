from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class Account:
    id: int
    login: str
    password_hash: str = field(repr=False)
    name: str = ""
    last_name: str = ""
    position: str = ""
    team: str = ""
    avatar_key: str | None = None


class LoginTaken(Exception):
    pass


class Unauthorized(Exception):
    pass


class StorageError(Exception):
    pass


class FileStorage(Protocol):
    """Ключи задаёт приложение. Удалять файл можно повторно."""

    async def put(self, key: str, data: bytes) -> None: ...
    async def read(self, key: str) -> bytes: ...
    async def delete(self, key: str) -> None: ...


class Accounts(Protocol):
    async def create(self, login: str, password_hash: str) -> Account: ...
    async def find(self, login: str) -> Account | None: ...
    async def authenticated(self, digest: str) -> Account: ...
    async def start_session(
        self,
        account: Account,
        digest: str,
        expires: int,
        previous: str,
        *,
        rotating: bool = False,
    ) -> None: ...
    async def logout(self, digest: str) -> None: ...
    async def change_password(self, account: Account, new_hash: str) -> None: ...
    async def update(self, user_id: int, changes: dict[str, str]) -> Account: ...
    async def stage(self, key: str) -> None: ...
    async def set_avatar(self, user_id: int, key: str | None) -> Account: ...
    async def pending(self) -> list[str]: ...
    async def forget(self, key: str) -> None: ...
