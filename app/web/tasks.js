"use strict";

function localTimes() {
  const format = new Intl.DateTimeFormat("ru-RU", {
    day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit",
  });
  for (const time of document.querySelectorAll("time")) {
    time.textContent = format.format(new Date(time.dateTime));
  }
}

function setupAssignees() {
  const input = el("assignee");
  const list = el("selected-assignees");
  const initial = JSON.parse(list.dataset.ids);
  const names = new Map(Array.from(el("user-options").content.querySelectorAll("button"),
    option => [Number(option.dataset.id), option.textContent.trim()]));
  const selected = new Set();

  function add(id) {
    selected.add(id);
    const chip = document.createElement("button");
    chip.type = "button";
    chip.textContent = names.get(id) + " ×";
    chip.setAttribute("aria-label", "Убрать " + names.get(id));
    chip.onclick = () => {
      selected.delete(id);
      chip.remove();
      input.focus();
    };
    list.append(chip);
  }

  input.form.addEventListener("reset", () => {
    selected.clear();
    list.replaceChildren();
    initial.forEach(add);
  });
  const current = setupPicker("assignee", { selected, onChoose: add });
  return () => {
    const ids = new Set(selected);
    const id = current();
    if (id) ids.add(id);
    return [...ids];
  };
}

function setupDialogs() {
  const queueId = el("queue") && setupPicker("queue");
  const assigneeIds = el("assignee") && setupAssignees();
  const linkedId = el("link-search") && setupPicker("link-search", { loadOptions: linkedTaskOptions });
  for (const button of document.querySelectorAll("[data-open]")) {
    button.onclick = () => {
      const dialog = el(button.dataset.open);
      dialog.querySelector("form")?.reset();
      const error = dialog.querySelector("[role=alert]");
      if (error) error.textContent = "";
      dialog.showModal();
      if (dialog.id === "link-dialog") setupLinkHint(dialog);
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
        if (field === "create") data.queue_id = queueId();
        if (form.contains(el("assignee"))) data.assignee_ids = assigneeIds();
        if ("tags" in data) {
          data.tags = data.tags.split(/[\s,]+/).filter(Boolean);
          if (data.tags.some(tag => !/^[a-z0-9_-]{2,10}$/.test(tag))) {
            throw new Error("Проверьте длину и символы в тегах.");
          }
        }
        if (field === "create") {
          const task = await api("/tasks", "POST", data);
          location.assign("/tasks/" + task.key);
        } else if (field === "delete") {
          await api(location.pathname, "DELETE");
          location.replace(el("back").href);
        } else if (field === "link") {
          const id = linkedId();
          if (!id) throw new Error("Выберите задачу из подсказок.");
          await saveTaskLink(id, data.kind);
        } else {
          await api(location.pathname, "PATCH", data);
          await refreshTask();
        }
      });
    };
  }
}

function setupLinkHint(dialog) {
  const search = el("link-search");
  const kind = dialog.querySelector("select");
  const key = el("task").dataset.key;
  const hints = {
    parent: "Выбранная задача станет родительской для " + key + ".",
    subtask: "Выбранная задача станет подзадачей " + key + ".",
    blocks: key + " блокирует выбранную задачу.",
    waits_for: key + " ожидает выполнения выбранной задачи.",
    related: "Связь будет одинаковой в обеих задачах.",
  };
  kind.onchange = () => { el("link-hint").textContent = hints[kind.value]; };
  kind.onchange();
  dialog.oninput = () => { el("link-error").textContent = ""; };
  search.focus();
}

async function linkedTaskOptions(q) {
  const items = await api(location.pathname + "/link-options?" + new URLSearchParams({ q }));
  return items.map(item => {
    const option = document.createElement("button");
    option.type = "button";
    option.tabIndex = -1;
    option.setAttribute("role", "option");
    option.dataset.id = item.id;
    option.dataset.value = item.key + " — " + item.title;
    const title = document.createElement("span");
    title.textContent = item.title;
    option.append(item.key + " ", title);
    return option;
  });
}

async function saveTaskLink(id, kind) {
  const path = location.pathname + "/links/" + id;
  if (kind === "remove") await api(path, "DELETE");
  else await api(path, "PUT", { kind });
  await refreshTask();
}

let taskRevision = 0;

function editingTask() {
  return document.querySelector("#task dialog[open], #task button:disabled, #task select:disabled");
}

async function refreshTask(commentId, live = false) {
  if (el("task").dataset.deleted) return;
  const revision = ++taskRevision;
  const response = await fetch(location.href);
  if (response.redirected) return location.replace("/");
  if (!response.ok && response.status !== 404) throw new Error("Не удалось обновить задачу.");
  const html = new DOMParser().parseFromString(await response.text(), "text/html");
  if (revision !== taskRevision) return;
  if (live && editingTask()) return updateOpenTask();
  const task = el("task");
  if (response.status === 404) {
    task.querySelector("dialog[open]")?.close();
    const banner = document.createElement("p");
    banner.setAttribute("role", "alert");
    banner.textContent = "Задача удалена. Черновики комментариев можно скопировать.";
    task.prepend(banner);
    for (const field of task.querySelectorAll("button, select")) field.disabled = true;
    task.dataset.deleted = "true";
    return;
  }
  const next = html.getElementById("task");
  if (live && task.dataset.updated === next.dataset.updated &&
      el("task-links").isEqualNode(html.getElementById("task-links"))) return;
  const focused = document.activeElement;
  const cursor = focused.matches("textarea") && focused.form ?
    [focused.form.id, focused.selectionStart, focused.selectionEnd, focused.scrollTop] : null;
  const draft = el("comment-form").elements.body.value;
  for (const form of document.querySelectorAll(".comment-editor:not([hidden])")) {
    if (form.dataset.id === String(commentId)) continue;
    const editor = html.getElementById(form.id);
    if (editor) {
      editor.hidden = false;
      editor.elements.body.value = form.elements.body.value;
    }
  }
  const scroll = el("discussion").scrollTop;
  task.querySelector("dialog[open]")?.close();
  task.replaceWith(next);
  el("comment-form").elements.body.value = draft;
  setupTask();
  setupDialogs();
  localTimes();
  if (cursor) {
    const [id, start, end, top] = cursor;
    const field = el(id)?.elements.body;
    if (field && !field.form.hidden) {
      field.focus({ preventScroll: true });
      field.setSelectionRange(start, end);
      field.scrollTop = top;
    }
  }
  el("discussion").scrollTop = scroll;
  if (commentId) el("comment-" + commentId).scrollIntoView({ block: "nearest" });
}

function setupTask() {
  if (document.referrer) {
    const previous = new URL(document.referrer);
    if (previous.origin === location.origin) {
      if (previous.pathname === "/tasks") el("back").href = previous.href;
      if (/^\/boards\/\d+$/.test(previous.pathname)) {
        el("back").href = previous.href;
        el("back").textContent = "← К доске";
      }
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
  setupComment(el("comment-form"));
  for (const editor of document.querySelectorAll(".comment-editor")) setupComment(editor);
  el("task-links").onchange = event => {
    const select = event.target;
    select.disabled = true;
    run([], "links-error", async () => {
      try {
        await saveTaskLink(select.dataset.id, select.value);
      } finally {
        select.value = select.querySelector("[selected]").value;
        select.disabled = false;
      }
    });
  };
}

function setupComment(form) {
  const id = form.dataset.id;
  const body = form.elements.body;
  const count = form.querySelector("small");
  if (id) {
    const section = form.closest(".comment");
    const pencil = section.querySelector(".pencil");
    pencil.onclick = () => {
      form.hidden = false;
      body.focus();
    };
    const cancel = () => {
      form.reset();
      form.hidden = true;
      form.querySelector("[role=alert]").textContent = "";
      body.oninput();
      pencil.focus();
    };
    section.querySelector(".comment-actions .quiet").onclick = cancel;
    section.onkeydown = event => {
      if (event.key === "Escape" && !form.hidden) cancel();
    };
  }
  body.oninput = () => {
    const length = Array.from(body.value).length;
    body.setCustomValidity(length > 2048 ? "Максимум 2048 символов." :
      body.value.trim() ? "" : "Введите комментарий.");
    count.textContent = length + " / 2048";
    count.classList.toggle("danger", length > 2048);
  };
  body.oninput();
  form.onsubmit = event => {
    event.preventDefault();
    const submit = id ? "save-comment-" + id : "post-comment";
    const path = location.pathname + "/comments" + (id ? "/" + id : "");
    run([submit], form.querySelector("[role=alert]").id, async () => {
      const comment = await api(path, id ? "PATCH" : "POST", { body: body.value });
      if (!id) body.value = "";
      await refreshTask(comment.id);
    });
  };
}

localTimes();
setupDialogs();

async function updateOpenTask() {
  // Дожидаемся закрытия редактора и завершения сохранения.
  while (!el("task").dataset.deleted && editingTask()) {
    const dialog = document.querySelector("#task dialog[open]");
    if (dialog) {
      await new Promise(resolve => dialog.addEventListener("close", resolve, { once: true }));
    } else {
      await new Promise(resolve => setTimeout(resolve, 100));
    }
  }
  await refreshTask(null, true);
}

if (el("task")) {
  setupTask();
  const taskId = Number(el("task").dataset.id);
  watchChanges(change => change.kind === "task" && change.ids.some(id =>
    id === taskId || document.querySelector('#task-links select[data-id="' + id + '"]')),
    updateOpenTask);
}
