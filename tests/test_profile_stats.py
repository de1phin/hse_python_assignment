import sqlite3

from tests.factories import create, login, queue

TASKS = "/api/v1/tasks"
STATS = "/api/v1/users/{}/stats"


def stats(client, name="alice", **params):
    return client.get(STATS.format(name), params=params).raise_for_status().json()


def edit(client, task, **fields):
    client.patch(f"{TASKS}/{task['key']}", json=fields).raise_for_status()


def test_profile_stats_access(client):
    assert client.get(STATS.format("alice")).status_code == 401
    login(client, "alice")
    assert 'id="activity"' in client.get("/users/alice").text
    assert client.get(STATS.format("missing")).status_code == 404
    assert client.get(STATS.format("alice") + "?timezone=bad").status_code == 422
    empty = {
        "total": 0,
        "done": 0,
        "done_percent": 0,
        "created": {},
        "completed": {},
    }
    assert stats(client) == empty
    login(client, "bob")
    page = client.get("/users/ALICE").text
    assert 'data-login="alice"' in page and 'id="profile"' not in page
    assert stats(client, "ALICE") == empty


def test_stats_for_current_assignees(client):
    alice = login(client, "alice")["id"]
    web = queue(client, "WEB")
    create(client, web)
    bob = login(client, "bob")["id"]
    shared = create(client, web, assignee_ids=[alice, bob], type="incident")
    create(client, web, assignee_ids=[alice])
    cancelled = create(client, queue(client, "API"), assignee_ids=[alice])
    edit(client, cancelled, status="cancelled")
    edit(client, shared, status="done")
    login(client, "viewer")
    assert stats(client, "viewer")["total"] == 0
    result = stats(client)
    assert result["total"] == 3 and result["done"] == 1
    assert result["done_percent"] == 33.3
    assert sum(result["created"].values()) == 3
    assert sum(result["completed"].values()) == 1
    assert stats(client, "bob")["done_percent"] == 100
    edit(client, shared, status="review")
    assert stats(client)["completed"] == {}
    edit(client, shared, status="done")
    edit(client, shared, assignee_ids=[bob])
    assert stats(client)["total"] == 2 and stats(client)["done"] == 0
    assert stats(client, "bob")["done"] == 1
    client.delete(f"{TASKS}/{shared['key']}").raise_for_status()
    assert stats(client, "bob")["total"] == 0
    assert stats(client, "bob")["completed"] == {}


def test_stats_use_local_days_and_completion_time(client, settings):
    alice = login(client, "alice")["id"]
    web = queue(client, "WEB")
    for _ in range(2):
        task = create(client, web, assignee_ids=[alice])
        edit(client, task, status="done")
    with sqlite3.connect(settings.database_path) as db:
        db.execute("""
            UPDATE tasks SET created_at = '2024-02-28 15:00:00',
                             status_changed_at = '2024-03-10 04:59:00'
        """)
        db.execute("""
            UPDATE tasks SET status_changed_at = '2024-03-10 05:00:00' WHERE id = 2
        """)
    client.post(TASKS + "/WEB-1/comments", json={"body": "Ок"}).raise_for_status()
    assert stats(client)["created"] == {"2024-02-28": 2}
    assert stats(client, timezone="Asia/Seoul")["created"] == {"2024-02-29": 2}
    assert stats(client)["completed"] == {"2024-03-10": 2}
    assert stats(client, timezone="America/New_York")["completed"] == {
        "2024-03-09": 1,
        "2024-03-10": 1,
    }


def test_calendar_rendered_without_scripts(client):
    login(client, "alice")
    page = client.get("/users/alice").raise_for_status().text
    assert page.index('id="activity"') < page.index('id="security"')
    assert 365 <= page.count("data-date=") <= 366
    assert page.count('data-level="0"') >= 365
    assert "Пока нет назначенных задач" in page
    assert "profile_stats.css?v=" in page and "profile_stats.js?v=" in page
    login(client, "bob")
    visitor = client.get("/users/alice").text
    assert "data-date=" in visitor and 'id="security"' not in visitor


def test_profile_calendar_period_and_zone(client, settings):
    alice = login(client, "alice")["id"]
    web = queue(client, "WEB")
    task = create(client, web, assignee_ids=[alice])
    edit(client, task, status="done")
    with sqlite3.connect(settings.database_path) as db:
        db.execute("""
            UPDATE tasks SET created_at = '2024-02-28 15:00:00',
                             status_changed_at = '2024-02-29 01:00:00'
        """)
    headers = {"X-Profile-Activity": "1", "X-Timezone": "Asia/Seoul"}
    html = client.get("/users/alice?year=2024", headers=headers).raise_for_status().text
    assert 'id="profile"' not in html
    assert 'data-zone="Asia/Seoul"' in html
    assert html.count("data-date=") == 366
    assert 'data-date="2024-02-29" data-completed="1" data-created="1"' in html
    assert 'value="2024" selected' in html
    assert "Выполнено за период · 1" in html
