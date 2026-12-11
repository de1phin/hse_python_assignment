from concurrent.futures import ThreadPoolExecutor

import pytest

from tests.factories import create, login, queue

TASKS = "/api/v1/tasks"


@pytest.fixture
def web(client):
    login(client, "alice")
    return queue(client, "WEB")


def test_access(client):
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
    bad = {"queue_id": web, "title": "X", "assignee_id": 999}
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
        {"assignee_id": 2**63},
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
        {"assignee_id": 99},
    ):
        assert client.patch(url, json=invalid).status_code == 422
    assert client.get(url).json() == task


def test_shared_edits_and_comments(client, web):
    task = create(client, web)
    assert task["assignee"] is None and task["status"] == "backlog"
    assert task["created_at"] == task["updated_at"]
    bob = login(client, "bob")
    url = TASKS + "/WEB-1"
    assert client.get(TASKS + "/" + str(task["id"])).json() == task
    changes = {
        "assignee_id": bob["id"],
        "tags": ["one", "two"],
        "title": "Готово",
        "description": "<script>test</script>",
        "status": "done",
    }
    edited = client.patch(url, json=changes).raise_for_status().json()
    assert edited["created_at"] == task["created_at"]
    assert edited["updated_at"] > task["updated_at"]
    assert edited["assignee"] == bob and edited["author"]["login"] == "alice"
    assert client.patch(url, json=changes).json() == edited
    assert client.patch(url, json={"tags": ["one", "three"]}).json()["tags"] == [
        "one",
        "three",
    ]
    cleared = client.patch(url, json={"assignee_id": None, "tags": []}).json()
    assert cleared["assignee"] is None and not cleared["tags"]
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
    second = create(client, api, "Проверка", tags=["bar"], assignee_id=bob)
    third = create(client, web, "Тест", assignee_id=alice, tags=["test"])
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
