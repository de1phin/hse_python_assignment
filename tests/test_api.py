import sqlite3
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.api.accounts import COOKIE
from app.config import Settings
from app.main import create_app
from app.services.avatars import MAX_BYTES
from app.services.ports import StorageError
from app.storage.local import LocalStorage

AUTH = "/api/v1/auth"
ME = "/api/v1/me"
PHOTO = ME + "/avatar"
HEADERS = {"Origin": "http://testserver"}
PASSWORD = "test password 42"


@pytest.fixture
def settings(tmp_path):
    return Settings(
        database_path=tmp_path / "db.sqlite3", media_root=tmp_path / "files"
    )


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings), headers=HEADERS) as http:
        yield http


def create_user(http, login="alice"):
    data = {"login": login, "password": PASSWORD}
    assert http.post(AUTH + "/register", json=data).status_code == 201
    result = http.post(AUTH + "/login", json=data)
    assert result.status_code == 200
    return result.json()


def picture(color="navy"):
    result = BytesIO()
    Image.new("RGB", (30, 40), color).save(result, format="JPEG")
    return result.getvalue()


def test_pages_and_errors(client):
    assert 'id="credentials"' in client.get("/").text
    assert client.get("/account").status_code == 404
    page = client.get("/users/alice", follow_redirects=False)
    assert page.status_code == 303 and page.headers["location"] == "/"
    assert client.get("/api/v1/users/alice/avatar").status_code == 401
    assert client.get(ME).status_code == client.get(PHOTO).status_code == 401
    data = {"login": "alice", "password": "secret"}
    response = client.post(AUTH + "/register", json=data)
    assert response.status_code == 422
    assert "secret" not in response.text
    data["password"] = PASSWORD
    assert client.post(AUTH + "/login", json=data).status_code == 401
    assert client.post(AUTH + "/register", json=data).status_code == 201
    assert client.get(ME).status_code == 401
    data["login"] = "ALICE"
    assert client.post(AUTH + "/register", json=data).status_code == 409
    data["password"] = "incorrect"
    assert client.post(AUTH + "/login", json=data).status_code == 401


def test_session_rotation_logout_and_secrets(client, settings):
    result = create_user(client)
    assert set(result) == {
        "id",
        "login",
        "name",
        "last_name",
        "team",
        "position",
        "avatar_url",
    }
    original = client.cookies[COOKIE]
    with sqlite3.connect(settings.database_path) as db:
        stored = db.execute("SELECT password_hash FROM users").fetchone()[0]
        assert stored.startswith("$argon2id$") and PASSWORD not in stored
        assert db.execute("SELECT digest FROM sessions").fetchone()[0] != original
    assert client.post(AUTH + "/refresh").status_code == 200
    assert client.cookies[COOKIE] != original
    current = client.cookies[COOKIE]
    assert client.post(AUTH + "/logout").status_code == 204
    for revoked in (original, current):
        client.cookies.clear()
        client.cookies.set(COOKIE, revoked)
        assert client.get(ME).status_code == 401


def test_password_change(client):
    create_user(client)
    old_token = client.cookies[COOKIE]
    client.cookies.clear()
    data = {"login": "alice", "password": PASSWORD}
    assert client.post(AUTH + "/login", json=data).status_code == 200
    change = {"current_password": "bad password", "new_password": "new password"}
    assert client.put(ME + "/password", json=change).status_code == 400
    change["current_password"] = PASSWORD
    assert client.put(ME + "/password", json=change).status_code == 204
    client.cookies.set(COOKIE, old_token)
    assert client.get(ME).status_code == 401
    client.cookies.clear()
    assert client.post(AUTH + "/login", json=data).status_code == 401
    data["password"] = change["new_password"]
    assert client.post(AUTH + "/login", json=data).status_code == 200


def test_profiles_isolated(client):
    alice = create_user(client)
    saved = client.cookies[COOKIE]
    fields = {
        "name": "Анна",
        "last_name": "Соколова",
        "position": "Инженер",
        "team": "Платформа",
    }
    assert client.patch(ME, json=fields).json() == {**alice, **fields}
    assert client.patch(ME, json={"team": "A" * 81}).status_code == 422
    assert client.patch(ME, json={}).status_code == 422
    assert client.put(PHOTO, content=picture()).status_code == 200
    client.cookies.clear()
    create_user(client, "bob")
    assert client.get(PHOTO).status_code == 404
    assert client.patch(ME, json={"id": alice["id"], "name": "X"}).status_code == 422
    assert client.get(ME).json()["team"] == ""
    client.headers["Origin"] = "https://other.example"
    assert client.patch(ME, json=fields).status_code == 403
    client.cookies.clear()
    client.cookies.set(COOKIE, saved)
    assert client.get(ME).json()["name"] == "Анна"
    assert client.get(PHOTO).status_code == 200


def test_avatar_and_restart(settings):
    with TestClient(create_app(settings), headers=HEADERS) as client:
        create_user(client)
        assert client.put(PHOTO, content=picture()).status_code == 200
        first = client.get(PHOTO).content
        assert client.put(PHOTO, content=b"bad").status_code == 415
        assert client.put(PHOTO, content=b"x" * (MAX_BYTES + 1)).status_code == 413
        assert client.get(PHOTO).content == first
        assert client.put(PHOTO, content=picture("red")).status_code == 200
        second = client.get(PHOTO)
        assert second.headers["content-type"] == "image/png"
        assert second.content != first
        cookie = client.cookies[COOKIE]

    with TestClient(create_app(settings), headers=HEADERS) as client:
        client.cookies.set(COOKIE, cookie)
        assert client.get(PHOTO).content == second.content
        assert client.delete(PHOTO).status_code == 204
        assert client.get(PHOTO).status_code == 404
        assert client.get(ME).json()["avatar_url"] is None


def test_storage_outage(settings, monkeypatch):
    storage = LocalStorage(settings.media_root)

    async def failed(*args):
        raise StorageError

    with TestClient(create_app(settings, storage), headers=HEADERS) as client:
        create_user(client)
        assert client.put(PHOTO, content=picture()).status_code == 200
        original = client.get(PHOTO).content
        monkeypatch.setattr(storage, "put", failed)
        assert client.put(PHOTO, content=picture("red")).status_code == 503
        assert client.get(PHOTO).content == original


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", AUTH + "/refresh"),
        ("POST", AUTH + "/logout"),
        ("PATCH", ME),
        ("PUT", ME + "/password"),
        ("PUT", PHOTO),
        ("DELETE", PHOTO),
    ],
)
def test_writes_require_session(client, method, path):
    response = client.request(method, path, json={})
    assert response.status_code == 401


def test_expired_session_cannot_be_renewed(client, settings):
    create_user(client)
    with sqlite3.connect(settings.database_path) as db:
        db.execute("UPDATE sessions SET expires = 0")
    assert client.get(ME).status_code == 401
    assert client.post(AUTH + "/refresh").status_code == 401


def test_partial_update_and_sql_input(client):
    create_user(client)
    team = "QA', login='other"
    assert client.patch(ME, json={"team": team}).status_code == 200
    response = client.patch(ME, json={"last_name": " Иванова "})
    assert response.status_code == 200
    assert response.json()["last_name"] == "Иванова"
    saved = client.get(ME).json()
    assert saved["team"] == team
    assert saved["login"] == "alice"
    assert client.patch(ME, json={"login": "other"}).status_code == 422


def test_user_page_owner_and_viewer(client):
    create_user(client, "Alice")
    home = client.get("/", follow_redirects=False)
    assert home.status_code == 303
    assert home.headers["location"] == "/users/alice"
    fields = {
        "name": "Алиса",
        "last_name": "Иванова",
        "team": "Разработка",
        "position": "<script>alert(1)</script>",
    }
    client.patch(ME, json=fields).raise_for_status()
    client.put(PHOTO, content=picture()).raise_for_status()
    photo = client.get(PHOTO).content
    own = client.get("/users/ALICE")
    assert own.status_code == 200
    assert 'id="profile"' in own.text
    assert 'id="password"' in own.text
    assert 'id="upload"' in own.text
    assert 'value="Иванова"' in own.text
    assert fields["position"] not in own.text

    create_user(client, "bob")
    page = client.get("/users/alice")
    assert page.status_code == 200
    assert "no-store" in page.headers["cache-control"]
    assert "Алиса Иванова" in page.text and "Разработка" in page.text
    assert "&lt;script&gt;" in page.text and fields["position"] not in page.text
    assert "<form" not in page.text and 'id="upload"' not in page.text
    assert 'href="/users/bob"' in page.text
    assert 'src="/api/v1/users/alice/avatar"' in page.text
    assert "password_hash" not in page.text and "avatars/" not in page.text
    assert client.get("/api/v1/users/alice/avatar").content == photo
    assert client.get(PHOTO).status_code == 404
    assert client.patch("/users/alice", json={"name": "X"}).status_code == 405
    assert client.delete("/api/v1/users/alice/avatar").status_code == 405
    assert client.get("/api/v1/users/bob/avatar").status_code == 404
    assert client.get("/users/missing").status_code == 404
    assert client.get("/api/v1/users/missing/avatar").status_code == 404
