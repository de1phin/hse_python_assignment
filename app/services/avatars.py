import asyncio
import logging
from io import BytesIO
from uuid import uuid4

from PIL import Image, ImageOps

from app.services.ports import Account, Accounts, FileStorage, StorageError

MAX_BYTES = 5 * 1024 * 1024
MAX_PIXELS = 20_000_000
logger = logging.getLogger(__name__)


class InvalidImage(Exception):
    pass


def normalize_image(data: bytes) -> bytes:
    """Проверяем изображение и убираем метаданные."""
    try:
        with Image.open(BytesIO(data), formats=("JPEG", "PNG", "WEBP")) as image:
            animated = getattr(image, "is_animated", False)
            if image.width * image.height > MAX_PIXELS or animated:
                raise InvalidImage
            image.thumbnail((512, 512), Image.Resampling.LANCZOS)
            clean = ImageOps.exif_transpose(image).convert("RGBA")
            clean.info.clear()
            output = BytesIO()
            clean.save(output, format="PNG")
            return output.getvalue()
    except (Image.DecompressionBombError, OSError, ValueError, SyntaxError) as exc:
        raise InvalidImage from exc


class AvatarService:
    def __init__(self, accounts: Accounts, files: FileStorage):
        self.accounts = accounts
        self.files = files
        self._slots = asyncio.Semaphore(2)

    async def replace(self, user_id: int, data: bytes) -> Account:
        async with self._slots:
            clean = await asyncio.to_thread(normalize_image, data)
        key = f"avatars/{uuid4().hex}.png"
        await self.accounts.stage(key)
        await self.files.put(key, clean)
        # До фиксации изменений новый файл остаётся в очереди на удаление.
        return await self.accounts.set_avatar(user_id, key)

    async def remove(self, user_id: int) -> Account:
        return await self.accounts.set_avatar(user_id, None)

    async def read(self, key: str) -> bytes:
        return await self.files.read(key)

    async def cleanup(self) -> None:
        for key in await self.accounts.pending():
            try:
                await self.files.delete(key)
            except StorageError:
                logger.warning("Object deletion failed, will retry")
                continue
            await self.accounts.forget(key)
