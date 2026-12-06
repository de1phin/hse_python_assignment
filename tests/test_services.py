import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import AsyncMock

from PIL import Image
from pydantic import ValidationError

from app.schemas import Credentials, ProfileUpdate
from app.services.accounts import AccountService, WrongPassword
from app.services.avatars import AvatarService, InvalidImage, normalize_image
from app.services.ports import Account, Accounts, StorageError, Unauthorized
from app.services.security import hash_password, session_digest, verify_password
from app.storage.local import LocalStorage


def image(fmt="PNG", color="blue"):
    result = BytesIO()
    Image.new("RGB", (1024, 800), color).save(result, format=fmt)
    return result.getvalue()


class SecurityTests(unittest.TestCase):
    def test_hash(self):
        first, second = hash_password(" password "), hash_password(" password ")
        self.assertNotEqual(first, second)
        self.assertTrue(first.startswith("$argon2id$"))
        self.assertTrue(verify_password(" password ", first))
        self.assertFalse(verify_password("password", first))

    def test_schema(self):
        data = Credentials(login=" Test ", password="abcdefgh")
        self.assertEqual(data.login, "test")
        self.assertNotIn("abcdefgh", repr(data))
        with self.assertRaises(ValidationError):
            Credentials(login="Test", password="abc")
        with self.assertRaises(ValidationError):
            ProfileUpdate(id=1, name="Changed")
        self.assertEqual(
            ProfileUpdate(team=" Dev ").model_dump(exclude_unset=True),
            {"team": "Dev"},
        )

    def test_formats(self):
        for fmt in ("PNG", "JPEG", "WEBP"):
            with Image.open(BytesIO(normalize_image(image(fmt)))) as result:
                self.assertEqual(result.format, "PNG")
                self.assertEqual(result.size, (512, 400))
        with self.assertRaises(InvalidImage):
            normalize_image(b"<svg></svg>")


class MemoryFiles:
    def __init__(self):
        self.objects = {}
        self.fail = False

    async def put(self, key, data):
        if self.fail:
            raise StorageError
        self.objects[key] = data

    async def read(self, key):
        return self.objects[key]

    async def delete(self, key):
        if self.fail:
            raise StorageError
        self.objects.pop(key, None)


class AvatarRecords:
    def __init__(self):
        self.key = None
        self.retired = set()
        self.fail = False

    async def stage(self, key):
        self.retired.add(key)

    async def set_avatar(self, user_id, key):
        if self.fail:
            raise RuntimeError("commit failed")
        if self.key:
            self.retired.add(self.key)
        self.retired.discard(key)
        self.key = key
        return Account(user_id, "test", "hash", avatar_key=key)

    async def pending(self):
        return list(self.retired)

    async def forget(self, key):
        self.retired.remove(key)


class AvatarTests(unittest.IsolatedAsyncioTestCase):
    async def test_storage_contract(self):
        with tempfile.TemporaryDirectory() as directory:
            local = LocalStorage(Path(directory))
            for files in (local, MemoryFiles()):
                records = AvatarRecords()
                service = AvatarService(records, files)
                first = await service.replace(1, image())
                second = await service.replace(1, image(color="red"))
                self.assertNotEqual(first.avatar_key, second.avatar_key)
                await service.cleanup()
                self.assertEqual(
                    await service.read(second.avatar_key),
                    normalize_image(image(color="red")),
                )
                await service.remove(1)
                await service.cleanup()
                await files.delete(second.avatar_key)
                self.assertFalse(records.retired)
            self.assertFalse(list(Path(directory).rglob("*.png")))
            with self.assertRaises(StorageError):
                await local.put("../bad", b"invalid")

    async def test_failed_storage_or_commit_preserves_old_avatar(self):
        records, files = AvatarRecords(), MemoryFiles()
        service = AvatarService(records, files)
        first = await service.replace(1, image())
        files.fail = True
        with self.assertRaises(StorageError):
            await service.replace(1, image())
        files.fail = False
        records.fail = True
        with self.assertRaises(RuntimeError):
            await service.replace(1, image())
        self.assertEqual(records.key, first.avatar_key)
        files.fail = True
        with self.assertLogs("app.services.avatars", level="WARNING"):
            await service.cleanup()
        self.assertTrue(records.retired)
        files.fail = False
        await service.cleanup()
        self.assertEqual(list(files.objects), [first.avatar_key])


class AccountTests(unittest.IsolatedAsyncioTestCase):
    async def test_login_and_password_change(self):
        store = AsyncMock(spec=Accounts)
        service = AccountService(store)
        await service.register("anna", "my password")
        login, encoded = store.create.await_args.args
        user = Account(1, login, encoded)
        store.find.return_value = user

        with self.assertRaises(Unauthorized):
            await service.login(login, "bad password", "")
        store.start_session.assert_not_awaited()

        _, token = await service.login(login, "my password", "")
        self.assertEqual(store.start_session.await_args.args[1], session_digest(token))
        with self.assertRaises(WrongPassword):
            await service.change_password(user, "bad password", "next password")
        store.change_password.assert_not_awaited()

        await service.change_password(user, "my password", "next password")
        new_hash = store.change_password.await_args.args[1]
        self.assertTrue(verify_password("next password", new_hash))
        self.assertFalse(verify_password("my password", new_hash))
