import os
from dataclasses import replace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi.testclient import TestClient
from redis.exceptions import RedisError
from sqlalchemy.exc import OperationalError

from app.main import create_app

HEALTH = "/api/v1/health"


def test_health_without_redis(client):
    response = client.get(HEALTH)
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok", "redis": "disabled"}
    assert "no-store" in response.headers["cache-control"]


@pytest.mark.skipif(not os.getenv("REDIS_URL"), reason="Нужен Redis")
def test_health_with_redis(settings):
    with TestClient(
        create_app(replace(settings, redis_url=os.environ["REDIS_URL"]))
    ) as http:
        response = http.get(HEALTH)
        assert response.status_code == 200
        assert response.json() == {"status": "ok", "database": "ok", "redis": "ok"}


@pytest.mark.parametrize("error", [RedisError("connection failed"), TimeoutError()])
def test_redis_outage_and_recovery(client, monkeypatch, error):
    redis = AsyncMock()
    redis.ping.side_effect = [error, True]
    monkeypatch.setattr(client.app.state.events, "redis", redis)
    response = client.get(HEALTH)
    assert response.status_code == 503
    assert response.json() == {"status": "error", "database": "ok", "redis": "error"}
    assert client.get(HEALTH).status_code == 200


def test_database_error_is_private(client, monkeypatch):
    engine = Mock()
    engine.connect.side_effect = OperationalError("SELECT id FROM tasks", {}, OSError())
    monkeypatch.setattr(client.app.state, "engine", engine)
    response = client.get(HEALTH)
    assert response.status_code == 503
    assert response.json() == {
        "status": "error",
        "database": "error",
        "redis": "disabled",
    }
