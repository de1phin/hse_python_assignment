from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest

TASKS = "/api/v1/tasks"


def login(client, name):
    data = {"login": name, "password": uuid4().hex}
    assert client.post("/api/v1/auth/register", json=data).status_code == 201
    return client.post("/api/v1/auth/login", json=data).raise_for_status().json()


def queue(client, name):
    return (
        client.post("/api/v1/queues", json={"name": name})
        .raise_for_status()
        .json()["id"]
    )


@pytest.fixture
def web(client):
    login(client, "alice")
    return queue(client, "WEB")


def create(client, queue_id, title="Задача", **fields):
    data = dict(queue_id=queue_id, title=title, **fields)
    response = client.post(TASKS, json=data)
    assert response.status_code == 201, response.text
    return response.json()


def test_access(client):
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
    comments = []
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
    assert "&lt;b&gt;123" in html and "&lt;script&gt;" in html
    assert 'href="/users/bob"' in html and 'href="/users/alice"' in html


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
    assert f'value="{web}" selected' in html
