import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from tests.factories import create, login, queue

BOARDS = "/api/v1/boards"
TASKS = "/api/v1/tasks"


def board(client, **data):
    response = client.post(BOARDS, json={"name": "Команда", **data})
    assert response.status_code == 201, response.text
    return response.json()


def columns(client, board_id):
    view = client.get(f"{BOARDS}/{board_id}").raise_for_status().json()
    return [[task["key"] for task in column["items"]] for column in view["columns"]]


def edit(client, key, **changes):
    return client.patch(f"{TASKS}/{key}", json=changes).raise_for_status().json()


@pytest.fixture
def web(client):
    login(client, "alice")
    return queue(client, "WEB")


def test_board_access_and_directory(client):
    for path in (BOARDS, BOARDS + "/1"):
        assert client.get(path).status_code == 401
        assert (
            client.get(path.removeprefix("/api/v1"), follow_redirects=False).status_code
            == 303
        )
    assert client.post(BOARDS, json={"name": "Board"}).status_code == 401
    alice = login(client, "alice")
    item = board(client, name="  Релиз  ", description="<script>Привет</script>")
    assert item["name"] == "Релиз"
    assert item["author"] == alice and item["archive_days"] == 7
    assert not item["queue_ids"] and not item["tags"]
    login(client, "bob")
    assert client.get(BOARDS).json() == [item]
    html = client.get("/boards").text
    assert 'href="/users/alice"' in html and "&lt;script&gt;" in html
    assert f'href="/boards/{item["id"]}"' in html
    assert client.get("/boards/999").status_code == 404
    assert client.get(BOARDS + "/999").status_code == 404
    page = client.get(f"/boards/{item['id']}")
    assert "no-store" in page.headers["cache-control"]
    assert page.text.count('class="lane"') == 4


def test_board_validation(client, web):
    for invalid in (
        {"name": "   "},
        {"name": "X" * 101},
        {"description": "ы" * 256},
        {"author_id": 1},
        {"queue_ids": [web, 2, 3, 4]},
        {"queue_ids": [web, 999]},
        {"tags": ["a1", "a2", "a3", "a4", "a5", "a6"]},
        {"tags": ["tag!"]},
        {"tags": ["a"]},
        {"tags": ["AB"]},
        {"tags": ["12345678901"]},
        {"archive_days": -1},
        {"archive_days": 1.1},
    ):
        response = client.post(BOARDS, json={"name": "Team", **invalid})
        assert response.status_code == 422
    assert not client.get(BOARDS).json()
    valid = board(
        client,
        queue_ids=[web, queue(client, "API"), queue(client, "APP")],
        tags=["a1", "b2", "1234567890", "a-b", "_2"],
    )
    assert len(valid["queue_ids"]) == 3 and len(valid["tags"]) == 5


def test_filter_groups_and_sort(client, web):
    api = queue(client, "API")
    app = queue(client, "APP")
    item = board(client, queue_ids=[api, web], tags=["one", "two"])
    create(client, web, tags=["one", "two"])
    create(client, api, tags=["two"])
    create(client, web, tags=["one"])
    create(client, api, tags=["other"])
    create(client, app, tags=["two"])
    assert columns(client, item["id"]) == [["WEB-2", "API-1", "WEB-1"], [], [], []]
    edit(client, "WEB-1", title="Свежее")
    assert columns(client, item["id"])[0] == ["WEB-1", "WEB-2", "API-1"]
    client.post(TASKS + "/API-1/comments", json={"body": "Текст"}).raise_for_status()
    assert columns(client, item["id"])[0] == ["API-1", "WEB-1", "WEB-2"]
    edit(client, "WEB-2", tags=[])
    assert columns(client, item["id"])[0] == ["API-1", "WEB-1"]
    assert len(columns(client, board(client, queue_ids=[web])["id"])[0]) == 2
    assert len(columns(client, board(client, tags=["two"])["id"])[0]) == 3
    assert len(columns(client, board(client)["id"])[0]) == 5


def test_all_statuses_on_board(client, web):
    item = board(client)
    for status in (
        "backlog",
        "todo",
        "in_progress",
        "testing",
        "review",
        "deploying",
        "done",
        "cancelled",
    ):
        task = create(client, web)
        edit(client, task["key"], status=status)
    assert columns(client, item["id"]) == [
        ["WEB-2", "WEB-1"],
        ["WEB-5", "WEB-4", "WEB-3"],
        ["WEB-6"],
        ["WEB-8", "WEB-7"],
    ]


@pytest.mark.parametrize("status", ["done", "cancelled"])
def test_archive_only_on_this_board(client, web, settings, status):
    short = board(client)["id"]
    long = board(client, archive_days=14)["id"]
    create(client, web)
    edit(client, "WEB-1", status=status)
    assert columns(client, short)[3] == ["WEB-1"]
    assert not columns(client, board(client, archive_days=0)["id"])[3]
    last_change = (datetime.now(UTC) - timedelta(days=8)).replace(tzinfo=None)
    with sqlite3.connect(settings.database_path) as db:
        db.execute("UPDATE tasks SET status_changed_at=?", (str(last_change),))
    edit(client, "WEB-1", status=status, description="Правки")
    client.post(TASKS + "/WEB-1/comments", json={"body": "Проверка"}).raise_for_status()
    assert not columns(client, short)[3]
    assert columns(client, long)[3] == ["WEB-1"]
    assert client.get(TASKS).json()["total"] == 1
    assert len(client.get(TASKS + "/WEB-1/comments").json()) == 2
    edit(client, "WEB-1", status="todo")
    assert columns(client, short)[0] == ["WEB-1"]
    edit(client, "WEB-1", status=status)
    assert columns(client, short)[3] == ["WEB-1"]


def test_board_filter_edits(client, web):
    api = queue(client, "API")
    item = board(client, queue_ids=[web], tags=["ui", "next"], archive_days=10)
    path = f"{BOARDS}/{item['id']}"
    create(client, web, tags=["ui"])
    create(client, api, tags=["ui"])
    edit(client, "API-1", status="done")
    login(client, "bob")
    changed = client.patch(path, json={"queue_ids": [api]}).raise_for_status().json()
    assert changed["queue_names"] == ["API"]
    assert changed["author"] == item["author"]
    assert changed["tags"] == item["tags"] and changed["archive_days"] == 10
    assert columns(client, item["id"]) == [[], [], [], ["API-1"]]
    client.patch(path, json={"archive_days": 0}).raise_for_status()
    assert columns(client, item["id"]) == [[], [], [], []]
    update = {"queue_ids": [], "tags": ["ui", "mobile"], "archive_days": 7}
    changed = client.patch(path, json=update).raise_for_status().json()
    assert set(changed["tags"]) == {"mobile", "ui"}
    assert columns(client, item["id"]) == [["WEB-1"], [], [], ["API-1"]]
    assert client.get(BOARDS).json() == [changed]
    html = client.get(f"/boards/{item['id']}").text
    assert 'value="mobile" checked' in html
    assert 'data-key="WEB-1"' in html and 'data-key="API-1"' in html
    client.patch(path, json={"tags": []}).raise_for_status()
    assert client.get(path).json()["tags"] == []


def test_board_filter_validation(client, web):
    item = board(client, queue_ids=[web], tags=["ui"])
    path = f"{BOARDS}/{item['id']}"
    for data in (
        {},
        {"name": "Другая"},
        {"author_id": 7},
        {"archive_days": -1},
        {"queue_ids": [999], "tags": ["new"], "archive_days": 1},
        {"queue_ids": None},
        {"tags": ["UP"]},
        {"tags": ["aa", "bb", "cc", "dd", "ee", "ff"]},
        {"queue_ids": [1, 2, 3, 4]},
        {"archive_days": 1.5},
    ):
        assert client.patch(path, json=data).status_code == 422
    assert client.get(BOARDS).json() == [item]
    assert client.patch(BOARDS + "/999", json={"tags": []}).status_code == 404
    client.post("/api/v1/auth/logout")
    assert client.patch(path, json={"tags": []}).status_code == 401


def test_board_filter_only_lists_selected_tags(client, web):
    create(client, web, tags=["ui", "other"])
    item = board(client, tags=["ui", "next"])
    path = f"/boards/{item['id']}"
    html = client.get(path).text
    assert "до 3" not in html and "до 5" not in html
    assert 'name="tags" value="ui" checked' in html
    assert 'name="tags" value="next" checked' in html
    assert 'name="tags" value="other"' not in html
    client.patch("/api/v1" + path, json={"tags": ["next"]}).raise_for_status()
    html = client.get(path).text
    assert 'name="tags" value="ui"' not in html
    assert html.count('name="tags"') == 1


def test_board_columns_are_independent(client, web):
    a = board(client)
    b = board(client)
    task = create(client, web)
    create(client, web)
    edit(client, "WEB-2", status="testing")
    path = f"{BOARDS}/{a['id']}"
    layout = [
        {"name": "Проверка", "statuses": ["testing"]},
        {
            "name": "Остальные",
            "statuses": [
                "backlog",
                "todo",
                "in_progress",
                "review",
                "deploying",
                "done",
                "cancelled",
            ],
        },
    ]
    data = client.patch(path, json={"columns": layout}).raise_for_status().json()
    assert data["columns"] == layout
    assert columns(client, a["id"]) == [["WEB-2"], ["WEB-1"]]
    assert columns(client, b["id"]) == [["WEB-1"], ["WEB-2"], [], []]
    assert client.get(TASKS + "/WEB-1").json() == task
    assert not client.get(TASKS + "/WEB-1/comments").json()
    assert client.patch(path, json={"archive_days": 0}).json()["columns"] == layout
    edit(client, "WEB-1", status="done")
    assert columns(client, a["id"]) == [["WEB-2"], []]
    login(client, "bob")
    client.patch(path, json={"columns": layout[::-1]}).raise_for_status()
    assert columns(client, a["id"]) == [[], ["WEB-2"]]
    client.patch(path, json={"columns": a["columns"]}).raise_for_status()
    assert columns(client, a["id"]) == [[], ["WEB-2"], [], []]


def test_board_columns_validation(client, web):
    from app.task_schemas import STATUSES

    all_statuses = list(STATUSES)
    layout = [{"name": "Все", "statuses": all_statuses}]
    a = board(client, columns=layout)
    path = f"{BOARDS}/{a['id']}"
    assert len(columns(client, a["id"])) == 1
    for invalid in [
        [],
        None,
        [{"name": " ", "statuses": all_statuses}],
        [{"name": "X" * 101, "statuses": all_statuses}],
        [{"name": "Все", "statuses": all_statuses[:-1]}],
        [{"name": "Все", "statuses": all_statuses[:-1] + ["custom"]}],
        layout + [{"name": "Пустая", "statuses": []}],
        layout + [{"name": "Дубль", "statuses": ["done"]}],
        [
            {"name": "Все", "statuses": all_statuses[:2]},
            {"name": " ВСЕ ", "statuses": all_statuses[2:]},
        ],
    ]:
        assert (
            client.patch(path, json={"columns": invalid, "archive_days": 0}).status_code
            == 422
        )
    assert client.get(BOARDS).json() == [a]
    maximum = [
        {"name": name, "statuses": [status]} for status, name in STATUSES.items()
    ]
    assert client.patch(path, json={"columns": maximum}).json()["columns"] == maximum
    assert len(columns(client, a["id"])) == 8


def test_board_assignee_rows(client, web):
    board_id = board(client, queue_ids=[web])["id"]
    client.patch("/api/v1/me", json={"name": "Яна"}).raise_for_status()
    alice = create(client, web)["author"]
    bob = login(client, "bob")
    client.patch("/api/v1/me", json={"name": "Анна"}).raise_for_status()
    create(client, web, assignee_ids=[bob["id"]])
    create(client, web, assignee_ids=[alice["id"]])
    create(client, web, assignee_ids=[alice["id"]])
    edit(client, "WEB-3", status="review")
    create(client, queue(client, "API"), assignee_ids=[bob["id"]])
    path = f"/boards/{board_id}"
    assert 'class="assignee-row"' not in client.get(path).text
    for headers in ({}, {"X-Board-Content": "1"}):
        html = (
            client.get(path + "?view=assignee", headers=headers).raise_for_status().text
        )
        assert html.count('class="ticket"') == 4
        assert html.count('class="lane"') == 12
        _, one, two, none = html.split('class="assignee-row"')
        assert "/users/alice" in one and "WEB-3" in one and "WEB-4" in one
        assert "/users/bob" in two and "WEB-2" in two
        assert "Без исполнителя" in none and "WEB-1" in none
        assert "API-1" not in html
    create(client, web, assignee_ids=[bob["id"]])
    html = client.get(path + "?view=assignee", headers={"X-Board-Content": "1"}).text
    _, one, two, none = html.split('class="assignee-row"')
    assert "/users/bob" in one and "/users/alice" in two
    assert "Без исполнителя" in none
    assert client.get(path + "?view=other").status_code == 422


def test_shared_task_in_each_assignee_row(client, web):
    board_id = board(client)["id"]
    bob = login(client, "bob")
    carol = login(client, "carol")
    create(client, web, assignee_ids=[bob["id"], carol["id"]])
    path = f"/boards/{board_id}"
    assert client.get(path).text.count('class="ticket"') == 1
    grouped = path + "?view=assignee"
    assert client.get(grouped).text.count('class="ticket"') == 2
    edit(client, "WEB-1", status="testing")
    body = client.get(grouped, headers={"X-Board-Content": "1"}).text
    assert body.count('class="status testing"') == 2
    assert "Без исполнителя" not in body
    assert len(client.get(TASKS + "/WEB-1/comments").json()) == 1


def test_strict_queue_ids(client, web):
    item = board(client)
    path = f"{BOARDS}/{item['id']}"
    for value in (True, False, "1", 1.0, 0, -1, None, 2**63):
        data = {"queue_ids": [value]}
        assert client.post(BOARDS, json={"name": "X", **data}).status_code == 422
        assert client.patch(path, json=data).status_code == 422
    assert client.get(BOARDS).json() == [item]
    assert client.patch(path, json={"queue_ids": [web]}).json()["queue_ids"] == [web]
