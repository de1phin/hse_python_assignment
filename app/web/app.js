"use strict";

const el = id => document.getElementById(id);
const values = form => Object.fromEntries(new FormData(form));

async function api(path, method = "GET", data) {
  const headers = {};
  if (method !== "GET" && typeof tabId !== "undefined") headers["X-Tab-Id"] = tabId;
  let body;
  if (data instanceof File) {
    body = data;
  } else if (data) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(data);
  }
  const response = await fetch("/api/v1" + path, { method, headers, body });
  if (response.status === 204) return;
  const payload = await response.json();
  if (!response.ok) {
    if (response.status === 401 && !el("credentials")) location.replace("/");
    throw new Error(payload.detail);
  }
  return payload;
}

function displayName(user) {
  const fullName = [user.name, user.last_name].filter(Boolean).join(" ");
  const text = fullName || user.login;
  el("display-name").textContent = text;
  el("handle").textContent = fullName ? "@" + user.login : "";
  el("initials").textContent = text.split(/\s+/).slice(0, 2)
    .map(word => Array.from(word)[0]).join("").toUpperCase();
}

function photo(url) {
  const picture = el("picture");
  picture.hidden = el("remove").hidden = !url;
  el("upload").textContent = url ? "Изменить фото" : "Загрузить фото";
  if (url) picture.src = url + "?v=" + Date.now();
  else picture.removeAttribute("src");
}

async function run(buttons, status, action) {
  const output = el(status);
  output.classList.remove("danger");
  output.textContent = "";
  for (const id of buttons) el(id).disabled = true;
  try {
    await action();
  } catch (error) {
    output.classList.add("danger");
    output.textContent = error instanceof TypeError
      ? "Не удалось связаться с сервером." : error.message;
  } finally {
    for (const id of buttons) el(id).disabled = false;
  }
}

function setupLogin() {
  let registering = false;
  if (new URLSearchParams(location.search).get("password") === "changed") {
    el("notice").textContent = "Пароль изменён. Войдите с новым паролем.";
    history.replaceState(null, "", "/");
  }

  function mode(register) {
    registering = register;
    el("auth-title").textContent = register ? "Регистрация" : "Вход в аккаунт";
    el("login-hint").hidden = el("password-hint").hidden = !register;
    el("auth-password").autocomplete = register ? "new-password" : "current-password";
    el("submit-auth").textContent = register ? "Создать аккаунт" : "Войти";
    el("question").textContent = register ? "Уже есть аккаунт?" : "Нет аккаунта?";
    el("switch").textContent = register ? "Войти" : "Зарегистрироваться";
    el("auth-error").textContent = "";
    document.title = "Поток · " + el("auth-title").textContent;
  }

  el("switch").onclick = () => {
    el("auth-password").value = "";
    el("notice").textContent = "";
    mode(!registering);
  };
  el("credentials").onsubmit = event => {
    event.preventDefault();
    const credentials = values(event.currentTarget);
    run(["submit-auth", "switch"], "auth-error", async () => {
      if (registering) {
        await api("/auth/register", "POST", credentials);
        mode(false);
      }
      const user = await api("/auth/login", "POST", credentials);
      location.replace("/users/" + encodeURIComponent(user.login));
    });
  };
}

function setupEditor() {
  el("profile").oninput = () => { el("profile-status").textContent = ""; };
  el("profile").onsubmit = event => {
    event.preventDefault();
    const data = values(event.currentTarget);
    run(["save"], "profile-status", async () => {
      displayName(await api("/me", "PATCH", data));
      el("profile-status").textContent = "Сохранено";
    });
  };

  el("password").onsubmit = event => {
    event.preventDefault();
    const data = values(event.currentTarget);
    run(["change"], "password-error", async () => {
      await api("/me/password", "PUT", data);
      location.replace("/?password=changed");
    });
  };

  el("upload").onclick = () => el("file").click();
  el("file").onchange = () => {
    const file = el("file").files[0];
    el("file").value = "";
    if (!file) return;
    run(["upload", "remove"], "photo-status", async () => {
      if (file.size > 5 * 1024 * 1024) throw new Error("Фото больше 5 МБ.");
      el("photo-status").textContent = "Загружаем фото…";
      photo((await api("/me/avatar", "PUT", file)).avatar_url);
      el("photo-status").textContent = "";
    });
  };
  el("remove").onclick = () => run(["upload", "remove"], "photo-status", async () => {
    await api("/me/avatar", "DELETE");
    photo(null);
  });
}

if (el("credentials")) setupLogin();
if (el("profile")) setupEditor();
if (el("logout")) {
  el("logout").onclick = () => run(["logout"], "notice", async () => {
    await api("/auth/logout", "POST");
    location.replace("/");
  });
}
if (el("picture")) {
  el("picture").onerror = () => {
    el("picture").hidden = true;
    el("photo-status").textContent = "Не удалось показать фото.";
  };
}

function setupSearch() {
  const input = el("search");
  const rows = Array.from(document.querySelectorAll(".listing tbody tr"), row => {
    const fields = Array.from(row.cells, cell => cell.textContent.trim());
    return { row, text: [...fields, row.dataset.login].join(" ").toLowerCase() };
  });
  function filter() {
    const query = input.value.trim().toLowerCase();
    let count = 0;
    for (const { row, text } of rows) {
      row.hidden = !text.includes(query);
      if (!row.hidden) count++;
    }
    el("count").textContent = count;
    el("empty").hidden = count > 0;
  }
  input.oninput = filter;
  filter();
}

function setupQueues() {
  const dialog = el("queue-dialog");
  const form = el("queue-form");
  const name = el("queue-name");
  const description = el("queue-description");

  name.oninput = () => {
    const { selectionStart, selectionEnd } = name;
    name.value = name.value.replace(/[a-z]/g, letter => letter.toUpperCase());
    name.setSelectionRange(selectionStart, selectionEnd);
    const valid = /^[A-Z]{3,16}$/.test(name.value);
    name.setCustomValidity(valid ? "" : "Введите от 3 до 16 английских букв.");
    el("key-example").textContent = (valid ? name.value : "WEB") + "-1";
    el("queue-error").textContent = "";
  };
  description.oninput = () => {
    const length = Array.from(description.value).length;
    description.setCustomValidity(length > 255 ? "Максимум 255 символов." : "");
    el("description-count").textContent = length + " / 255";
    el("description-count").classList.toggle("danger", length > 255);
  };
  el("new-queue").onclick = () => {
    form.reset();
    name.oninput();
    description.oninput();
    dialog.showModal();
  };
  el("cancel-queue").onclick = el("close-queue").onclick = () => dialog.close();
  dialog.oncancel = event => {
    if (el("create-queue").disabled) event.preventDefault();
  };
  form.onsubmit = event => {
    event.preventDefault();
    run(["create-queue", "cancel-queue", "close-queue"], "queue-error", async () => {
      await api("/queues", "POST", values(form));
      location.replace("/queues");
    });
  };
}

if (el("search")) setupSearch();
if (el("queue-dialog")) setupQueues();
for (const img of document.querySelectorAll(".mini-avatar img")) {
  img.onerror = () => img.remove();
  if (img.complete && !img.naturalWidth) img.remove();
}
