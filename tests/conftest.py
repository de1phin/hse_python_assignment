import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

HEADERS = {"Origin": "http://testserver"}


@pytest.fixture
def settings(tmp_path):
    return Settings(
        database_path=tmp_path / "db.sqlite3", media_root=tmp_path / "files"
    )


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings), headers=HEADERS) as http:
        yield http
