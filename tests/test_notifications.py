from fastapi.testclient import TestClient

from app.main import create_app
from tests.factories import create, login, queue

INBOX = "/api/v1/me/notifications"
TASKS = "/api/v1/tasks/"
EVENTS = "/api/v1/events"


def account(client, name):
    client.cookies.clear()
    user = login(client, name)
    return user["id"], dict(client.cookies)


def inbox(client, **params):
    return client.get(INBOX, params=params).raise_for_status().json()


def test_notification_access(client):
    assert client.get(INBOX).status_code == 401
    assert client.patch(INBOX, json={"id": 1}).status_code == 401
    login(client, "alice")
    assert inbox(client) == {"unread": 0, "items": [], "has_more": False}
    for params in ({"limit": 101}, {"limit": -1}, {"before": 0}):
        assert client.get(INBOX, params=params).status_code == 422
    for data in ({}, {"id": True}, {"id": 1, "through_id": 2}, {"through_id": -1}):
        assert client.patch(INBOX, json=data).status_code == 422
    assert client.patch(INBOX, json={"id": 1}).status_code == 404


def test_participants_and_read_state(client):
    bob, bob_session = account(client, "bob")
    _, stranger = account(client, "user")
    alice, author = account(client, "alice")
    web = queue(client, "WEB")
    task = create(client, web, assignee_ids=[alice, bob])
    path = TASKS + task["key"]
    assert not inbox(client)["items"]
    client.cookies = bob_session
    first = inbox(client)["items"][0]
    assert first["kind"] == "created" and first["actor"]["login"] == "alice"
    assert first["task"]["key"] == task["key"]
    assert first["read"] is False
    client.patch(path, json={"status": "testing"}).raise_for_status()
    client.patch(path, json={"status": "testing"}).raise_for_status()
    comment = client.post(path + "/comments", json={"body": "Текст"}).json()
    client.patch(path, json={"title": "Другое имя"}).raise_for_status()
    assert inbox(client)["unread"] == 1
    client.cookies = stranger
    assert not inbox(client)["items"]
    assert client.patch(INBOX, json={"id": first["id"]}).status_code == 404
    client.cookies = author
    data = inbox(client, limit=2)
    assert data["has_more"] and data["unread"] == 3
    update, reply = data["items"]
    assert update["kind"] == "updated"
    assert reply["kind"] == "comment" and reply["comment_id"] == comment["id"]
    older = inbox(client, before=reply["id"])
    assert not older["has_more"]
    assert older["items"][0]["status_label"] == "Тестируется"
    assert client.patch(INBOX, json={"id": update["id"]}).status_code == 204
    assert inbox(client, limit=0)["unread"] == 2
    client.cookies = bob_session
    client.post(path + "/comments", json={"body": "Ещё текст"}).raise_for_status()
    client.cookies = author
    assert client.patch(INBOX, json={"through_id": update["id"]}).status_code == 204
    assert inbox(client)["unread"] == 1
    client.cookies = bob_session
    assert inbox(client)["unread"] == 1
    client.delete(path).raise_for_status()
    assert not inbox(client)["items"]
    client.cookies = author
    assert not inbox(client)["items"]


def test_assignment_changes(client):
    bob, recipient = account(client, "bob")
    _, author = account(client, "alice")
    web = queue(client, "WEB")
    task = create(client, web)
    path = TASKS + task["key"]
    assert client.patch(path, json={"assignee_ids": [bob, 100]}).status_code == 422
    change = {"assignee_ids": [bob, bob], "status": "todo"}
    client.patch(path, json=change).raise_for_status()
    client.patch(path, json=change).raise_for_status()
    client.patch(path, json={"assignee_ids": []}).raise_for_status()
    client.post(path + "/comments", json={"body": "Позже"}).raise_for_status()
    client.cookies = recipient
    assert [item["kind"] for item in inbox(client)["items"]] == [
        "unassigned",
        "assigned",
    ]
    client.cookies = author
    assert not inbox(client)["items"]


def test_private_delivery_and_restart(settings):
    with TestClient(create_app(settings)) as client:
        bob, recipient = account(client, "bob")
        with client.websocket_connect(EVENTS) as incoming:
            assert incoming.receive_json()["kind"] == "sync"
            _, author = account(client, "alice")
            with client.websocket_connect(EVENTS) as outgoing:
                assert outgoing.receive_json()["kind"] == "sync"
                web = queue(client, "WEB")
                task = create(client, web, assignee_ids=[bob])
                assert incoming.receive_json()["kind"] == "task"
                assert incoming.receive_json() == {"kind": "inbox"}
                assert outgoing.receive_json()["kind"] == "task"
                create(client, web)
                assert outgoing.receive_json()["kind"] == "task"
    with TestClient(create_app(settings), cookies=recipient) as client:
        data = inbox(client)
        assert data["unread"] == 1
        assert data["items"][0]["task"]["id"] == task["id"]
        with client.websocket_connect(EVENTS) as ws:
            assert ws.receive_json()["kind"] == "sync"
            client.patch(INBOX, json={"id": data["items"][0]["id"]}).raise_for_status()
            assert ws.receive_json() == {"kind": "inbox"}
    with TestClient(create_app(settings), cookies=recipient) as client:
        assert inbox(client)["items"][0]["read"]
        client.cookies = author
        assert inbox(client)["items"] == []
