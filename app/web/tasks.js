"use strict";

function localTimes() {
  const format = new Intl.DateTimeFormat("ru-RU", {
    day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit",
  });
  for (const time of document.querySelectorAll("time")) {
    time.textContent = format.format(new Date(time.dateTime));
  }
}

function setupList() {
  const search = el("task-search");
  const form = el("filter-form");
  const params = new URLSearchParams(location.search);
  const active = el("active-filters");
  const direction = el("direction");

  function listUrl(query) {
    if (search.value.trim()) query.set("q", search.value.trim());
    else query.delete("q");
    query.delete("page");
    return "/tasks" + (query.size ? "?" + query : "");
  }

  let timer, controller;
  search.oninput = () => {
    clearTimeout(timer);
    controller?.abort();
    timer = setTimeout(async () => {
      const url = listUrl(params);
      controller = new AbortController();
      try {
        const response = await fetch(url, {
          signal: controller.signal, headers: { "X-Task-List": "1" },
        });
        if (response.redirected) return location.replace("/");
        if (!response.ok) throw new Error();
        const html = new DOMParser().parseFromString(await response.text(), "text/html");
        const results = html.getElementById("task-results");
        el("task-results").replaceWith(results);
        el("total").textContent = results.dataset.total;
        el("list-error").textContent = "";
        history.replaceState(null, "", url);
        localTimes();
      } catch (error) {
        if (error.name !== "AbortError") el("list-error").textContent = "Не удалось загрузить задачи.";
      }
    }, 220);
  };
  el("sort").onchange = event => {
    params.set("sort", event.target.value);
    location.assign(listUrl(params));
  };
  direction.onclick = () => {
    params.set("direction", direction.dataset.value === "asc" ? "desc" : "asc");
    location.assign(listUrl(params));
  };

  function chip(label, name, value) {
    const button = document.createElement("button");
    button.textContent = label + " ×";
    button.title = "Убрать фильтр";
    button.onclick = () => {
      params.delete(name, value);
      location.assign(listUrl(params));
    };
    active.append(button);
  }
  for (const input of form.querySelectorAll(":checked")) {
    const group = input.closest("fieldset").querySelector("legend").textContent;
    chip(group + " · " + input.parentNode.textContent.trim(), input.name, input.value);
  }
  for (const id of ["since", "until"]) {
    if (!params.has(id)) continue;
    const date = new Date(params.get(id));
    if (id === "until") date.setDate(date.getDate() - 1);
    const local = Date.UTC(date.getFullYear(), date.getMonth(), date.getDate());
    el(id).defaultValue = new Date(local).toISOString().slice(0, 10);
    chip((id === "since" ? "С " : "По ") + date.toLocaleDateString("ru-RU"), id);
  }
  el("since").onchange = () => { el("until").min = el("since").value; };
  el("reset-filters").onclick = () => {
    for (const input of form.querySelectorAll("input")) {
      if (input.type === "checkbox") input.checked = false;
      else input.value = "";
    }
    el("until").min = "";
  };
  form.onsubmit = event => {
    event.preventDefault();
    const selected = new URLSearchParams(new FormData(form));
    selected.set("sort", el("sort").value);
    selected.set("direction", direction.dataset.value);
    for (const id of ["since", "until"]) {
      if (!el(id).value) continue;
      // Правая граница — начало следующего дня в часовом поясе устройства.
      const date = new Date(el(id).value + "T00:00:00");
      if (id === "until") date.setDate(date.getDate() + 1);
      selected.set(id, date.toISOString());
    }
    location.assign(listUrl(selected));
  };
}

function setupPicker() {
  const input = el("assignee");
  const list = el("suggestions");
  const options = Array.from(list.querySelectorAll("button"));
  let matches = [], index = -1;

  function close() {
    list.hidden = true;
    input.setAttribute("aria-expanded", "false");
    input.removeAttribute("aria-activedescendant");
  }
  function choose(option) {
    input.value = option.dataset.login;
    close();
    input.focus();
  }
  input.onfocus = () => input.select();
  input.oninput = () => {
    const prefix = input.value.trim().toLowerCase().replace(/^@/, "");
    if (!prefix) return close();
    matches = [];
    index = -1;
    input.removeAttribute("aria-activedescendant");
    for (const option of options) {
      const { login, name } = option.dataset;
      const words = [login, name, ...name.split(/\s+/)];
      option.hidden = matches.length === 5 || !words.some(word => word.toLowerCase().startsWith(prefix));
      option.setAttribute("aria-selected", "false");
      if (!option.hidden) matches.push(option);
    }
    list.querySelector("p").hidden = matches.length > 0;
    list.hidden = false;
    input.setAttribute("aria-expanded", "true");
  };
  input.onkeydown = event => {
    if (list.hidden) return;
    if (event.key === "Escape") {
      event.preventDefault();
      close();
    } else if (matches.length && ["ArrowDown", "ArrowUp", "Enter"].includes(event.key)) {
      event.preventDefault();
      if (event.key === "Enter") return choose(matches[Math.max(0, index)]);
      matches[index]?.setAttribute("aria-selected", "false");
      const step = event.key === "ArrowDown" ? 1 : -1;
      index = index < 0 && step < 0 ? matches.length - 1 :
        (index + step + matches.length) % matches.length;
      matches[index].setAttribute("aria-selected", "true");
      matches[index].scrollIntoView({ block: "nearest" });
      input.setAttribute("aria-activedescendant", matches[index].id);
    }
  };
  list.onmousedown = event => event.preventDefault();
  list.onclick = event => {
    const option = event.target.closest("button");
    if (option) choose(option);
  };
  input.onblur = close;
  return () => {
    const login = input.value.trim().toLowerCase().replace(/^@/, "");
    if (!login) return null;
    const user = options.find(option => option.dataset.login === login);
    if (!user) throw new Error("Выберите исполнителя из списка или очистите поле.");
    return Number(user.dataset.id);
  };
}

function setupDialogs() {
  const assigneeId = el("assignee") && setupPicker();
  for (const button of document.querySelectorAll("[data-open]")) {
    button.onclick = () => {
      const dialog = el(button.dataset.open);
      dialog.querySelector("form")?.reset();
      const error = dialog.querySelector("[role=alert]");
      if (error) error.textContent = "";
      if (dialog.id === "filter-dialog") el("since").onchange();
      dialog.showModal();
    };
  }
  for (const button of document.querySelectorAll("[data-close]")) {
    button.onclick = () => button.closest("dialog").close();
  }
  for (const dialog of document.querySelectorAll(".editor")) {
    const field = dialog.id.replace("-dialog", "");
    const form = dialog.querySelector("form");
    form.onsubmit = event => {
      event.preventDefault();
      run([field + "-submit"], field + "-error", async () => {
        const data = values(form);
        if ("queue_id" in data) data.queue_id = Number(data.queue_id);
        if (form.contains(el("assignee"))) data.assignee_id = assigneeId();
        if ("tags" in data) {
          data.tags = data.tags.split(/[\s,]+/).filter(Boolean);
          if (data.tags.some(tag => !/^[a-z0-9_-]{2,10}$/.test(tag))) {
            throw new Error("Проверьте длину и символы в тегах.");
          }
        }
        if (field === "create") {
          const task = await api("/tasks", "POST", data);
          location.assign("/tasks/" + task.key);
        } else {
          await api(location.pathname, "PATCH", data);
          await refreshTask();
        }
      });
    };
  }
}

async function refreshTask(commentId) {
  const response = await fetch(location.href);
  if (!response.ok || response.redirected) return location.reload();
  const html = new DOMParser().parseFromString(await response.text(), "text/html");
  const draft = el("comment-form").elements.body.value;
  const scroll = el("discussion").scrollTop;
  el("task").replaceWith(html.getElementById("task"));
  el("comment-form").elements.body.value = draft;
  setupTask();
  setupDialogs();
  localTimes();
  el("discussion").scrollTop = scroll;
  if (commentId) el("comment-" + commentId).scrollIntoView({ block: "nearest" });
}

function setupTask() {
  if (document.referrer) {
    const previous = new URL(document.referrer);
    if (previous.origin === location.origin && previous.pathname === "/tasks") {
      el("back").href = previous.href;
    }
  }
  const status = el("status");
  status.onchange = () => run(["status"], "notice", async () => {
    try {
      await api(location.pathname, "PATCH", { status: status.value });
      await refreshTask();
    } catch (error) {
      status.value = status.querySelector("[selected]").value;
      throw error;
    }
  });
  const form = el("comment-form");
  const body = form.elements.body;
  body.oninput = () => {
    const length = Array.from(body.value).length;
    body.setCustomValidity(length > 2048 ? "Максимум 2048 символов." :
      body.value.trim() ? "" : "Введите комментарий.");
    el("comment-count").textContent = length + " / 2048";
    el("comment-count").classList.toggle("danger", length > 2048);
  };
  body.oninput();
  form.onsubmit = event => {
    event.preventDefault();
    run(["post-comment"], "comment-error", async () => {
      const comment = await api(location.pathname + "/comments", "POST", { body: body.value });
      body.value = "";
      await refreshTask(comment.id);
    });
  };
}

localTimes();
setupDialogs();
if (el("task-search")) setupList();
if (el("task")) setupTask();
