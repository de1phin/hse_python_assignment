from uuid import uuid4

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


def create(client, queue_id, title="Задача", **fields):
    data = dict(queue_id=queue_id, title=title, **fields)
    response = client.post(TASKS, json=data)
    assert response.status_code == 201, response.text
    return response.json()
