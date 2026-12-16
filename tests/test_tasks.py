import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest

from tests.factories import create, login, queue

TASKS = "/api/v1/tasks"


@pytest.fixture
def web(client):
    login(client, "alice")
    return queue(client, "WEB")


def test_access(client):
    assert client.delete(TASKS + "/WEB-1").status_code == 401
    path = TASKS + "/WEB-1/comments/1"
    assert client.patch(path, json={"body": "Изменение"}).status_code == 401
    for path in (TASKS, TASKS + "/WEB-1", TASKS + "/WEB-1/comments"):
        assert client.get(path).status_code == 401
    for path in ("/tasks", "/tasks/WEB-1"):
        page = client.get(path, follow_redirects=False)
        assert page.status_code == 303 and page.headers["location"] == "/"
    login(client, "alice")
    assert client.get("/tasks/WEB-1").status_code == 404
    assert client.get(TASKS + "/WEB-1").status_code == 404
    assert client.post(TASKS, json={"queue_id": 999, "title": "X"}).status_code == 422


def test_transactional_numbers(client, web):
    bad = {"queue_id": web, "title": "X", "assignee_ids": [999]}
    assert client.post(TASKS, json=bad).status_code == 422
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda i: create(client, web, str(i)), range(12)))
    assert {row["key"] for row in results} == {f"WEB-{i}" for i in range(1, 13)}
    assert create(client, queue(client, "API"))["key"] == "API-1"
    assert create(client, web)["key"] == "WEB-13"


def test_task_validation(client, web):
    data = {"queue_id": web, "title": "X"}
    task = create(client, web, "  X  ", tags=["a_", "a_", "12-3456789"])
    assert task["title"] == "X" and task["tags"] == ["12-3456789", "a_"]
    url = TASKS + "/" + task["key"]
    for invalid in (
        {"title": "   "},
        {"title": "\x00"},
        {"assignee_ids": [2**63]},
        {"assignee_ids": None},
        {"type": "other"},
        {"type": None},
        {"deleted_at": "now"},
        {"title": "x" * 201},
        {"description": "x" * 20001},
        {"tags": ["a"]},
        {"tags": ["a" * 11]},
        {"tags": ["AB"]},
        {"tags": ["тег"]},
        {"tags": ["a b"]},
        {"tags": ["abc."]},
        {"author_id": 1},
        {"created_at": "now"},
        {"updated_at": "now"},
        {"status_changed_at": "now"},
        {"number": 4},
    ):
        assert client.post(TASKS, json=data | invalid).status_code == 422
        assert client.patch(url, json=invalid).status_code == 422
    for invalid in (
        {},
        {"tags": None},
        {"queue_id": web},
        {"status": "custom"},
        {"assignee_ids": [99]},
    ):
        assert client.patch(url, json=invalid).status_code == 422
    assert client.get(url).json() == task


def test_shared_edits_and_comments(client, web):
    task = create(client, web)
    assert task["assignees"] == [] and task["status"] == "backlog"
    assert task["created_at"] == task["updated_at"]
    bob = login(client, "bob")
    url = TASKS + "/WEB-1"
    assert client.get(TASKS + "/" + str(task["id"])).json() == task
    changes = {
        "assignee_ids": [bob["id"]],
        "tags": ["one", "two"],
        "title": "Готово",
        "description": "<script>test</script>",
        "status": "done",
    }
    edited = client.patch(url, json=changes).raise_for_status().json()
    assert edited["created_at"] == task["created_at"]
    assert edited["updated_at"] > task["updated_at"]
    assert edited["assignees"] == [bob] and edited["author"]["login"] == "alice"
    assert client.patch(url, json=changes).json() == edited
    assert client.patch(url, json={"tags": ["one", "three"]}).json()["tags"] == [
        "one",
        "three",
    ]
    cleared = client.patch(url, json={"assignee_ids": [], "tags": []}).json()
    assert cleared["assignees"] == [] and not cleared["tags"]
    for body in ("", "  ", "\x00", "a" * 2049):
        assert client.post(url + "/comments", json={"body": body}).status_code == 422
    comments = client.get(url + "/comments").json()
    assert len(comments) == 1
    event = comments[0]
    assert event["author"] == bob and event["new_status"] == "done"
    assert event["created_at"] == edited["updated_at"]
    assert "status_changed_at" not in edited
    forged = {"body": "сменил статус на", "new_status": "done"}
    assert client.post(url + "/comments", json=forged).status_code == 422
    for body in ("Текст\n<b>123</b>", "🐘" * 2048):
        response = client.post(url + "/comments", json={"body": body})
        assert response.status_code == 201
        comment = response.json()
        assert comment["body"] == body and comment["author"] == bob
        comments.append(comment)
    assert client.get(url + "/comments").json() == comments
    assert (
        client.get(url).json()["updated_at"]
        == comment["created_at"]
        > cleared["updated_at"]
    )
    html = client.get("/tasks/web-1").text
    assert "сменил статус на" in html
    assert 'class="status done">Выполнено' in html
    assert "&lt;b&gt;123" in html and "&lt;script&gt;" in html
    assert 'href="/users/bob"' in html and 'href="/users/alice"' in html


def test_markdown_is_rendered_only_on_the_task_page(client, web):
    description = "## План\n\n- **Шаг**\n- [Проверка](/tasks/WEB-1)"
    create(client, web, description=description)
    url = TASKS + "/WEB-1"
    body = (
        "*Текст* и ~~правка~~\n<script>alert(1)</script>\n"
        "[ссылка](javascript:alert(1))\n</textarea><img src=x>"
    )
    client.post(url + "/comments", json={"body": body}).raise_for_status()
    assert client.get(url).json()["description"] == description
    assert client.get(url + "/comments").json()[0]["body"] == body
    html = client.get("/tasks/WEB-1").text
    assert "<h2>План</h2>" in html and "<li><strong>Шаг</strong></li>" in html
    assert '<a href="/tasks/WEB-1">Проверка</a>' in html
    assert "<em>Текст</em> и <s>правка</s>" in html
    assert "&lt;script&gt;" in html and "<script>alert" not in html
    assert 'href="javascript:' not in html and "<img src=x>" not in html


def test_edit_own_comment(client, web):
    create(client, web)
    create(client, web)
    url = TASKS + "/WEB-1"
    comments = url + "/comments"
    first = client.post(comments, json={"body": "Первый"}).json()
    path = f"{comments}/{first['id']}"
    client.patch(url, json={"status": "testing"}).raise_for_status()
    event = client.get(comments).json()[1]
    task = client.get(url).json()
    data = {"body": "**Исправлено**"}
    for invalid in (
        {},
        {"body": "  "},
        {"body": "я" * 2049},
        {"body": "\x00"},
        data | {"author_id": 5},
        data | {"new_status": "done"},
        data | {"created_at": "now"},
    ):
        assert client.patch(path, json=invalid).status_code == 422
    assert client.patch(path.replace("WEB-1", "WEB-2"), json=data).status_code == 404
    assert client.patch(f"{comments}/{event['id']}", json=data).status_code == 403
    assert client.get(url).json() == task
    assert client.patch(path, json=data).raise_for_status().json() == first | data
    updated = client.get(url).json()
    assert updated["updated_at"] > task["updated_at"]
    assert "<strong>Исправлено</strong>" in client.get("/tasks/WEB-1").text
    assert client.patch(path, json=data).status_code == 200
    assert client.get("/tasks/WEB-1").text.count('class="comment-editor"') == 1

    login(client, "bob")
    assert 'class="comment-editor"' not in client.get("/tasks/WEB-1").text
    assert client.patch(path, json={"body": "Чужая правка"}).status_code == 403
    assert client.get(comments).json() == [first | data, event]
    assert client.get(url).json() == updated


def test_filters_search_and_order(client, web):
    api = queue(client, "API")
    first = create(client, web, "Проверить 10%", tags=["foo", "bar"])
    alice = first["author"]["id"]
    bob = login(client, "bob")["id"]
    second = create(client, api, "Проверка", tags=["bar"], assignee_ids=[bob])
    third = create(client, web, "Тест", assignee_ids=[alice], tags=["test"])
    client.patch(TASKS + "/WEB-1", json={"status": "done"}).raise_for_status()

    def keys(**params):
        result = client.get(TASKS, params=params).raise_for_status().json()
        assert result["total"] >= len(result["items"])
        return [item["key"] for item in result["items"]]

    assert keys(q="ПРОВЕР") == ["API-1", "WEB-1"]
    assert keys(q="web-2") == ["WEB-2"]
    assert keys(q="%") == ["WEB-1"]
    assert keys(
        queue_id=[web, api],
        author_id=[alice, bob],
        assignee_id=[bob, "none"],
        tag=["foo", "bar"],
        status=["backlog", "done"],
    ) == ["API-1", "WEB-1"]
    assert keys(queue_id=web, author_id=bob, assignee_id=alice, status="backlog") == [
        "WEB-2"
    ]
    assert keys(sort="updated_at") == ["WEB-1", "WEB-2", "API-1"]
    assert keys(direction="asc", page=2, page_size=1) == ["API-1"]
    assert keys(since=second["created_at"], until=third["created_at"]) == ["API-1"]
    assert keys(sort="updated_at", since=third["created_at"]) == ["WEB-1", "WEB-2"]
    assert (
        client.get(
            TASKS, params={"since": third["created_at"], "until": first["created_at"]}
        ).status_code
        == 422
    )
    assert f'href="/tasks?queue_id={web}"' in client.get("/queues").text
    html = client.get("/tasks", params={"queue_id": web}).text
    assert "WEB-1" in html and "API-1" not in html
    assert 'id="queue" value="WEB"' in html
    assert 'id="queue-suggestions"' in html
    multiple = client.get("/tasks", params={"queue_id": [web, api]}).text
    assert 'id="queue" value=""' in multiple


def test_testing_and_deploying(client, web):
    task = create(client, web)
    path = TASKS + "/" + task["key"]
    for status, label in [("testing", "Тестируется"), ("deploying", "Выкладывается")]:
        assert client.patch(path, json={"status": status}).json()["status"] == status
        assert client.get(path).json()["status"] == status
        assert label in client.get("/tasks/" + task["key"]).text
        assert client.get(TASKS, params={"status": status}).json()["total"] == 1
        assert client.get(TASKS, params={"status": "backlog"}).json()["total"] == 0
        html = client.get("/tasks", params={"status": status}).text
        assert f'class="status {status}">{label}<' in html


def test_task_filter_controls(client, web):
    create(client, web, tags=["web"])
    page = client.get("/tasks?assignee_id=none&tag=web&status=backlog")
    assert page.status_code == 200
    html = page.text
    assert 'id="filter-dialog"' not in html
    for field in ("queue_id", "author_id", "assignee_id", "tag", "status", "period"):
        toggle = html.index(f'id="toggle-{field}"')
        assert html.index('id="task-search"') < toggle < html.index('id="task-results"')
    assert 'id="filter-tag" type="text"' in html
    assert 'id="filter-author"' in html and 'id="filter-assignee"' in html
    assert 'value="backlog" checked' in html
    assert 'id="user-options"' in html and 'id="queue-options"' in html


def test_task_types_and_sorting(client, web):
    assert create(client, web)["type"] == "task"
    create(client, web, type="bug")
    create(client, web, type="research")
    last = create(client, web, type="incident")

    def types(**params):
        page = client.get(TASKS, params={"sort": "type", **params}).raise_for_status()
        return [item["type"] for item in page.json()["items"]]

    expected = ["task", "incident", "research", "bug"]
    assert types(direction="asc") == expected
    assert types(direction="desc") == expected[::-1]
    assert types(type=["research", "incident"]) == ["research", "incident"]
    assert types(since=last["created_at"]) == ["incident"]
    assert client.get(TASKS + "?type=bad").status_code == 422
    edited = client.patch(TASKS + "/WEB-1", json={"type": "bug"}).json()
    assert edited["type"] == "bug" and edited["status"] == "backlog"
    assert client.get(TASKS + "/WEB-1/comments").json() == []


def test_multiple_assignees(client, web):
    alice = create(client, web)["author"]
    users = [login(client, f"dev{i}") for i in range(3)] + [alice]
    ids = [user["id"] for user in users]
    task = create(client, web, assignee_ids=ids + ids)
    path = TASKS + "/WEB-2"
    assert task["assignees"] == users
    assert "Ещё 2" in client.get("/tasks/WEB-2").text
    for selection in [ids, ids[2:], ids[:1]]:
        page = client.get(TASKS, params={"assignee_id": selection}).json()
        assert page["total"] == 1 and page["items"][0]["key"] == "WEB-2"
    assert client.get(TASKS + "?assignee_id=none").json()["total"] == 1
    assert client.patch(path, json={"assignee_ids": ids + [99]}).status_code == 422
    assert client.get(path).json() == task
    data = {"assignee_ids": [ids[3], ids[0], ids[1]]}
    changed = client.patch(path, json=data).raise_for_status().json()
    assert changed["assignees"] == [alice, users[0], users[1]]
    assert changed["updated_at"] > task["updated_at"]
    assert client.patch(path, json=data).json() == changed
    assert "Ещё " not in client.get("/tasks/WEB-2").text
    assert client.patch(path, json={"assignee_ids": []}).json()["assignees"] == []


def test_deleted_task_keeps_key_and_disappears_everywhere(client, web, settings):
    create(client, web, "Подзадача")
    create(client, web, "Замена")
    task = create(client, web, "Родитель", type="bug")
    path = TASKS + "/WEB-3"
    child = TASKS + "/WEB-1"
    assert client.put(child + "/links/3", json={"kind": "parent"}).status_code == 204
    assert client.put(path + "/links/2", json={"kind": "blocks"}).status_code == 204
    client.post(path + "/comments", json={"body": "Текст"}).raise_for_status()
    client.post("/api/v1/boards", json={"name": "Команда"}).raise_for_status()
    login(client, "bob")
    assert client.delete(path).status_code == 204
    with sqlite3.connect(settings.database_path) as db:
        assert db.execute(
            "SELECT number, deleted_at IS NOT NULL FROM tasks WHERE id=?", (task["id"],)
        ).fetchone() == (3, 1)
    for url in [
        path,
        TASKS + "/3",
        "/tasks/WEB-3",
        path + "/comments",
        path + "/link-options?q=WEB",
    ]:
        assert client.get(url).status_code == 404
    assert client.delete(path).status_code == 404
    assert client.patch(path, json={"title": "Текст"}).status_code == 404
    assert client.post(path + "/comments", json={"body": "Текст"}).status_code == 404
    assert client.get(TASKS).json()["total"] == 2
    for params in [{"q": "web-3"}, {"q": "Родитель"}, {"type": "bug"}]:
        assert client.get(TASKS, params=params).json()["total"] == 0
    for url in ["/tasks", "/boards/1", "/boards/1?view=assignee"]:
        assert "WEB-3" not in client.get(url).raise_for_status().text
    assert client.get(child + "/link-options?q=WEB-3").json() == []
    assert client.get(child).json()["links"] == []
    assert client.get(TASKS + "/WEB-2").json()["links"] == []
    assert client.put(child + "/links/3", json={"kind": "parent"}).status_code == 422
    assert client.put(child + "/links/2", json={"kind": "parent"}).status_code == 204
    assert create(client, web)["key"] == "WEB-4"


def test_strict_json_ids(client, web):
    data = {"title": "Тест", "queue_id": web}
    for value in (True, False, "1", 1.0, 0, -1, None, 2**63):
        for invalid in ({"queue_id": value}, {"assignee_ids": [value]}):
            assert client.post(TASKS, json=data | invalid).status_code == 422
    task = create(client, web)
    assert task["key"] == "WEB-1"
    path = TASKS + "/" + task["key"]
    for value in (True, "1", 1.0):
        assert client.patch(path, json={"assignee_ids": [value]}).status_code == 422
    assert client.get(path).json() == task
    assert client.get(TASKS + f"?queue_id={web}").json()["total"] == 1
