from fastapi.testclient import TestClient

from app.main import create_app
from app.services.recommendations import TaskText, keywords, recommend
from tests.factories import create, login, queue

URL = "/api/v1/me/recommendations"
TASKS = "/api/v1/tasks/"


def test_keywords():
    text = "Нужно **проверить** пароли и пароль для [API](https://test.ru/help)"
    assert keywords(text) == {"пароль", "api"}
    assert keywords("Добавить в задачу авторизацию") == keywords("Авторизации")
    assert keywords("Please fix the task and update it") == set()
    assert keywords("S3 OAuth2 2026 42") == {"s3", "oauth2"}


def test_ranking_and_repetition():
    tasks = [
        TaskText(1, "WEB-1", "Пароль", "Сессия", "", True),
        TaskText(2, "WEB-2", "Пароли", "", "", True),
        TaskText(3, "WEB-3", "Сессия " * 20, "", "", False),
        TaskText(4, "WEB-4", "Пароль", "", "", False),
        TaskText(5, "WEB-5", "Сессия", "Пароли", "", False),
        TaskText(6, "WEB-6", "Сессия", "Графики отчётов", "", False),
    ]
    items = recommend(tasks).items
    assert [item.id for item in items] == [5, 4, 3, 6]
    assert items[0].matched_words == ["пароль", "сессия"]


def test_common_terms_and_limit():
    history = TaskText(1, "WEB-1", "service API", "", "", True)
    candidates = [
        TaskText(i, f"WEB-{i}", "service", "", "api" if i <= 7 else "", False)
        for i in range(2, 11)
    ]
    result = recommend([history, *reversed(candidates)])
    assert [item.id for item in result.items] == [2, 3, 4, 5, 6]
    assert all(item.matched_words == ["api"] for item in result.items)


def change(client, task, **fields):
    client.patch(TASKS + task["key"], json=fields).raise_for_status()


def test_recommendations_access_and_empty_results(client):
    assert client.get(URL).status_code == 401
    alice = login(client, "alice")
    web = queue(client, "WEB")
    create(client, web, "Нужно реализовать графики")
    assert client.get(URL).json() == {"has_history": False, "items": []}
    done = create(client, web, "Нужно реализовать импорт", assignee_ids=[alice["id"]])
    change(client, done, status="done")
    assert client.get(URL).json() == {"has_history": True, "items": []}


def test_personal_results_and_changes(client, settings):
    alice = login(client, "alice")["id"]
    web = queue(client, "WEB")
    api = queue(client, "API")
    first = create(client, web, "Формы", description="Пароли", assignee_ids=[alice])
    change(client, first, status="done")
    password = create(client, api, "Сброс пароля", tags=["web", "ui"])
    report = create(client, web, "Отчёт", tags=["pdf"])
    change(client, report, status="todo")
    busy = create(client, web, "Пароли", assignee_ids=[alice])
    other = create(client, web, "Пароль")
    change(client, other, status="testing")
    cancelled = create(client, web, "Пароль")
    change(client, cancelled, status="cancelled")
    with TestClient(create_app(settings), headers=client.headers) as second:
        bob = login(second, "bob")["id"]
        shared = create(second, api, "Экспорт", tags=["pdf"], assignee_ids=[bob])
        change(second, shared, status="done")
        items = client.get(URL).raise_for_status().json()["items"]
        assert [item["key"] for item in items] == [password["key"]]
        assert items[0]["matched_words"] == ["пароль"]
        assert second.get(URL).json()["items"][0]["key"] == report["key"]
        change(second, shared, assignee_ids=[alice, bob])
        assert len(client.get(URL).json()["items"]) == 2
        change(second, report, assignee_ids=[bob])
        assert second.get(URL).json()["items"] == []
        change(second, shared, status="review")
        assert not second.get(URL).json()["has_history"]
        client.delete(TASKS + password["key"]).raise_for_status()
        assert client.get(URL).json()["items"] == []
        change(client, busy, assignee_ids=[])
        assert client.get(URL).json()["items"][0]["key"] == busy["key"]
        client.delete(TASKS + first["key"]).raise_for_status()
        assert not client.get(URL).json()["has_history"]
