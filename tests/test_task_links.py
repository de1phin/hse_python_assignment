from concurrent.futures import ThreadPoolExecutor

import pytest

from tests.factories import create, login, queue

TASKS = "/api/v1/tasks"


@pytest.fixture
def tickets(client):
    login(client, "alice")
    web = queue(client, "WEB")
    api = queue(client, "API")
    return (
        create(client, web, "Сделать форму"),
        create(client, api, "Авторизация"),
        create(client, web, "Проверить форму"),
    )


def link_url(task, other):
    return f"{TASKS}/{task['key']}/links/{other['id']}"


def get(client, task):
    return client.get(f"{TASKS}/{task['key']}").raise_for_status().json()


def test_link_access(client):
    path = TASKS + "/WEB-1/links/2"
    assert client.put(path, json={"kind": "related"}).status_code == 401
    assert client.delete(path).status_code == 401
    assert client.get(TASKS + "/WEB-1/link-options").status_code == 401


def test_link_directions_and_edits(client, tickets):
    a, b, _ = tickets
    login(client, "bob")
    for kind, reverse in (
        ("parent", "subtask"),
        ("blocks", "waits_for"),
        ("waits_for", "blocks"),
        ("related", "related"),
        ("subtask", "parent"),
    ):
        assert client.put(link_url(a, b), json={"kind": kind}).status_code == 204
        left, right = get(client, a), get(client, b)
        assert left["links"] == [
            dict(id=b["id"], title=b["title"], key=b["key"], kind=kind)
        ]
        assert right["links"][0]["kind"] == reverse
        assert left["updated_at"] == right["updated_at"] > a["updated_at"]
        assert client.put(link_url(b, a), json={"kind": reverse}).status_code == 204
        assert get(client, a) == left
        assert get(client, b) == right
        a = left
    assert client.delete(link_url(b, a)).status_code == 204
    assert not get(client, a)["links"] and not get(client, b)["links"]
    assert get(client, a)["updated_at"] > a["updated_at"]
    assert not client.get(TASKS + "/WEB-1/comments").json()


def test_link_validation_and_rollback(client, tickets):
    a, b, c = tickets
    parent = {"kind": "parent"}
    assert client.put(link_url(a, a), json=parent).status_code == 422
    assert client.put(link_url(a, b), json={"kind": "other"}).status_code == 422
    assert client.put(TASKS + "/WEB-1/links/999", json=parent).status_code == 422
    assert client.put(TASKS + "/WEB-99/links/1", json=parent).status_code == 404
    client.put(link_url(a, b), json=parent).raise_for_status()
    client.put(link_url(b, c), json=parent).raise_for_status()
    client.put(link_url(a, c), json={"kind": "blocks"}).raise_for_status()
    before = [get(client, ticket) for ticket in tickets]
    for left, right in ((a, c), (c, a)):
        assert client.put(link_url(left, right), json=parent).status_code == 422
        assert [get(client, ticket) for ticket in tickets] == before
    client.delete(link_url(a, b)).raise_for_status()
    client.put(link_url(c, a), json={"kind": "subtask"}).raise_for_status()
    assert [item["kind"] for item in get(client, c)["links"]] == ["subtask", "subtask"]


def test_concurrent_parent_assignment(client, tickets):
    a, b, c = tickets

    def assign(other):
        return client.put(link_url(a, other), json={"kind": "parent"}).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(assign, (b, c))) == [204, 422]
    assert len(get(client, a)["links"]) == 1


def test_link_search(client, tickets):
    a, b, c = tickets
    url = TASKS + "/WEB-1/link-options"

    def options(q):
        return [r["key"] for r in client.get(url, params={"q": q}).json()]

    assert options("ФОРМУ") == [c["key"]]
    assert options("api-1") == [b["key"]]
    client.put(link_url(b, a), json={"kind": "blocks"}).raise_for_status()
    assert options("") == options("  ") == []
    assert options("api") == []
    for _ in range(10):
        create(client, a["queue_id"])
    assert len(options("web")) == 5
    assert options("web-2")[0] == "WEB-2"


def test_board_parent_outside_filters(client, tickets):
    a, b, c = tickets
    board = client.post(
        "/api/v1/boards", json={"name": "WEB", "queue_ids": [a["queue_id"]]}
    ).json()
    path = f"/boards/{board['id']}"
    client.put(link_url(b, a), json={"kind": "subtask"}).raise_for_status()
    client.put(link_url(a, c), json={"kind": "related"}).raise_for_status()
    client.patch(TASKS + "/API-1", json={"title": "Имя <родителя>"}).raise_for_status()
    items = client.get("/api/v1" + path).json()["columns"][0]["items"]
    assert len(items) == 2
    assert {r["key"]: r["parent"] for r in items} == {
        "WEB-1": dict(id=b["id"], key="API-1", title="Имя <родителя>"),
        "WEB-2": None,
    }
    for headers in ({}, {"X-Board-Content": "1"}):
        html = client.get(path, headers=headers).text
        assert html.count('class="ticket-parent"') == 1
        assert 'href="/tasks/API-1"' in html and ">Имя &lt;родителя&gt;</a>" in html
    client.put(link_url(a, b), json={"kind": "blocks"}).raise_for_status()
    assert 'class="ticket-parent"' not in client.get(path).text
