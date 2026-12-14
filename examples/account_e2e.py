"""Запускайте на тестовом стенде. Скрипт создаёт аккаунт, очередь и задачи."""

import secrets
import string
import sys
from io import BytesIO
from uuid import uuid4

import httpx
from PIL import Image

url = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
credentials = {"login": uuid4().hex, "password": uuid4().hex}
profile = {
    "name": "Анна",
    "last_name": "Соколова",
    "position": "Инженер",
    "team": "API",
}
photo = BytesIO()
Image.new("RGB", (64, 64), "blue").save(photo, "PNG")

with httpx.Client(base_url=url + "/api/v1/", timeout=15) as http:
    http.post("auth/register", json=credentials).raise_for_status()
    http.post("auth/login", json=credentials).raise_for_status()
    home = http.get(url + "/")
    assert home.status_code == 303
    assert home.headers["location"] == "/users/" + credentials["login"]
    assert (
        'id="profile"'
        in http.get(url + home.headers["location"]).raise_for_status().text
    )
    http.post("auth/refresh").raise_for_status()
    http.patch("me", json=profile).raise_for_status()
    http.put("me/avatar", content=photo.getvalue()).raise_for_status()
    prefix = "".join(secrets.choice(string.ascii_lowercase) for _ in range(10))
    created = http.post("queues", json={"name": prefix, "description": "Проверка"})
    assert created.raise_for_status().json()["name"] == prefix.upper()
    http.post("auth/logout").raise_for_status()
    assert http.get("me").status_code == 401
    http.post("auth/login", json=credentials).raise_for_status()
    saved = http.get("me").raise_for_status().json()
    assert all(saved[key] == value for key, value in profile.items())
    assert http.get("me/avatar").raise_for_status().content.startswith(b"\x89PNG")
    users = http.get("users").raise_for_status().json()
    assert saved["login"] in {user["login"] for user in users}
    queues = http.get("queues").raise_for_status().json()
    queue = next(item for item in queues if item["name"] == prefix.upper())
    assert queue["author"]["login"] == saved["login"]
    assert prefix.upper() in http.get(url + "/queues").raise_for_status().text
    data = {"queue_id": queue["id"], "title": "Проверка задач", "tags": ["test"]}
    task = http.post("tasks", json=data).raise_for_status().json()
    assert task["key"] == prefix.upper() + "-1"
    path = "tasks/" + task["key"]
    http.patch(path, json={"assignee_ids": [saved["id"]]}).raise_for_status()
    http.post(path + "/comments", json={"body": "Взяла задачу"}).raise_for_status()
    assert "Взяла задачу" in http.get(url + "/" + path).raise_for_status().text
    assert (
        task["key"] in http.get(url + "/tasks?q=" + task["key"]).raise_for_status().text
    )
    board_data = {"name": "Релиз", "queue_ids": [queue["id"]], "tags": ["test"]}
    board = http.post("boards", json=board_data).raise_for_status().json()
    http.patch(path, json={"status": "testing"}).raise_for_status()
    view = http.get(f"boards/{board['id']}").raise_for_status().json()
    assert view["columns"][1]["items"][0]["key"] == task["key"]
    assert "сменил статус на" in http.get(url + "/" + path).raise_for_status().text
    http.patch(
        path, json={"status": "done", "tags": ["test", prefix]}
    ).raise_for_status()
    candidate = {**data, "title": "Повторить проверку задач", "tags": ["test", prefix]}
    other = http.post("tasks", json=candidate).raise_for_status().json()
    picks = http.get("me/recommendations").raise_for_status().json()["items"]
    assert picks[0]["key"] == other["key"] and prefix in picks[0]["matched_words"]
    http.delete("tasks/" + other["key"]).raise_for_status()
    avatar = "users/" + credentials["login"] + "/avatar"
    assert http.get(avatar).raise_for_status().content == http.get("me/avatar").content
    http.delete("me/avatar").raise_for_status()
    assert http.get("me/avatar").status_code == 404
    new_password = uuid4().hex
    change = {"current_password": credentials["password"], "new_password": new_password}
    http.put("me/password", json=change).raise_for_status()
    assert http.get("me").status_code == 401
    credentials["password"] = new_password
    http.post("auth/login", json=credentials).raise_for_status()
    http.post("auth/logout").raise_for_status()
print("Account E2E passed")
