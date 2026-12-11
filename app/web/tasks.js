"use strict";

function localTimes() {
  const format = new Intl.DateTimeFormat("ru-RU", {
    day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit",
  });
  for (const time of document.querySelectorAll("time")) {
    time.textContent = format.format(new Date(time.dateTime));
  }
}

function setupDialogs() {
  const queueId = el("queue") && setupPicker("queue");
  const assigneeId = el("assignee") && setupPicker("assignee");
  for (const button of document.querySelectorAll("[data-open]")) {
    button.onclick = () => {
      const dialog = el(button.dataset.open);
      dialog.querySelector("form")?.reset();
      const error = dialog.querySelector("[role=alert]");
      if (error) error.textContent = "";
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
        if (field === "create") data.queue_id = queueId();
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
if (el("task")) setupTask();
