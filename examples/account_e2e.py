"""Запускайте на тестовом стенде. Скрипт создаёт аккаунт."""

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
    http.post("auth/logout").raise_for_status()
    assert http.get("me").status_code == 401
    http.post("auth/login", json=credentials).raise_for_status()
    saved = http.get("me").raise_for_status().json()
    assert all(saved[key] == value for key, value in profile.items())
    assert http.get("me/avatar").raise_for_status().content.startswith(b"\x89PNG")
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
