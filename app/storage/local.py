import asyncio
from pathlib import Path
from tempfile import NamedTemporaryFile

from app.services.ports import StorageError


class LocalStorage:
    def __init__(self, root: Path):
        self.root = root.resolve()

    def _path(self, key: str) -> Path:
        target = (self.root / key).resolve()
        if not target.is_relative_to(self.root) or target == self.root:
            raise StorageError
        return target

    def _write(self, key: str, data: bytes) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        # Пока идёт запись, файл доступен только под временным именем.
        with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            tmp = Path(stream.name)
            try:
                stream.write(data)
                stream.close()
                tmp.replace(path)
            finally:
                tmp.unlink(missing_ok=True)

    async def put(self, key: str, data: bytes) -> None:
        try:
            await asyncio.to_thread(self._write, key, data)
        except OSError as exc:
            raise StorageError from exc

    async def read(self, key: str) -> bytes:
        try:
            return await asyncio.to_thread(lambda: self._path(key).read_bytes())
        except OSError as exc:
            raise StorageError from exc

    async def delete(self, key: str) -> None:
        try:
            await asyncio.to_thread(lambda: self._path(key).unlink(missing_ok=True))
        except OSError as exc:
            raise StorageError from exc
