"use strict";

function setupInbox() {
  const bell = el("bell");
  const badge = el("unread-count");
  const panel = el("inbox");
  const list = el("inbox-list");
  const empty = el("inbox-empty");
  const more = el("inbox-more");
  const all = el("read-all");
  const error = el("inbox-error");
  const path = "/me/notifications";
  const format = new Intl.DateTimeFormat("ru-RU", {
    day: "numeric", month: "short", hour: "2-digit", minute: "2-digit",
  });
  const actions = {
    created: "назначает вам новую задачу",
    assigned: "добавляет вас в исполнители",
    unassigned: "убирает вас из исполнителей",
    comment: "оставляет комментарий",
    updated: "изменяет задачу",
    status: "меняет статус на",
  };
  let revision = 0;
  // Даже при недоступном WebSocket показываем счётчик.
  const initial = setTimeout(() => load(), 1200);

  function counter(count) {
    badge.hidden = !count;
    badge.textContent = count > 99 ? "99+" : String(count);
    all.hidden = !count || panel.hidden;
    bell.setAttribute("aria-label", count ? "Уведомления, непрочитанных " + count : "Уведомления");
  }

  async function mark(data) {
    await api(path, "PATCH", data);
    await load();
  }

  function item(row) {
    const node = el("inbox-item").content.firstElementChild.cloneNode(true);
    const actor = node.querySelector(".inbox-actor");
    const avatar = node.querySelector(".mini-avatar");
    const link = node.querySelector(".inbox-task");
    const button = node.querySelector(".read-one");
    const time = node.querySelector("time");
    const user = row.actor;
    const name = [user.name, user.last_name].filter(Boolean).join(" ") || user.login;
    actor.href = avatar.href = "/users/" + encodeURIComponent(user.login);
    actor.textContent = name;
    avatar.setAttribute("aria-label", name);
    avatar.firstElementChild.textContent = name.split(/\s+/).slice(0, 2)
      .map(word => word[0]).join("").toUpperCase();
    if (user.avatar_url) {
      const img = new Image();
      img.alt = "";
      img.loading = "lazy";
      img.src = user.avatar_url;
      avatar.append(img);
    }
    node.dataset.id = row.id;
    node.querySelector(".inbox-event").textContent = actions[row.kind] +
      (row.status_label ? " «" + row.status_label + "»" : "");
    link.href = "/tasks/" + row.task.key + (row.comment_id ? "#comment-" + row.comment_id : "");
    link.querySelector("b").textContent = row.task.key;
    link.querySelector("span").textContent = row.task.title;
    time.dateTime = row.created_at;
    time.textContent = format.format(new Date(row.created_at));
    button.hidden = row.read;
    if (row.read) {
      link.onclick = close;
    } else {
      node.className = "unread";
      button.onclick = () => run([], error.id, () => mark({ id: row.id }));
      link.onclick = async event => {
        if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
        event.preventDefault();
        try {
          await api(path, "PATCH", { id: row.id });
        } catch {
          error.textContent = "Не удалось отметить уведомление прочитанным.";
          return;
        }
        close();
        location.assign(link.href);
      };
    }
    return node;
  }

  async function load(append = false) {
    clearTimeout(initial);
    const current = ++revision;
    const params = new URLSearchParams();
    if (panel.hidden) params.set("limit", 0);
    else if (append) params.set("before", list.lastElementChild.dataset.id);
    else if (list.childElementCount > 20) params.set("limit", Math.min(100, list.childElementCount));
    try {
      const data = await api(path + "?" + params);
      if (current !== revision) return;
      counter(data.unread);
      if (panel.hidden) return;
      error.textContent = "";
      const nodes = data.items.map(item);
      if (append) list.append(...nodes);
      else list.replaceChildren(...nodes);
      more.hidden = !data.has_more;
      empty.textContent = "Пока нет уведомлений";
      empty.hidden = list.childElementCount > 0;
    } catch {
      if (current !== revision) return;
      error.textContent = "Не удалось загрузить уведомления. Откройте список ещё раз.";
      empty.hidden = true;
    }
  }

  function close() {
    panel.hidden = true;
    bell.setAttribute("aria-expanded", "false");
  }

  bell.onclick = () => {
    if (!panel.hidden) return close();
    panel.hidden = false;
    bell.setAttribute("aria-expanded", "true");
    el("inbox-scroll").scrollTop = 0;
    load();
  };
  more.onclick = () => load(true);
  all.onclick = () => {
    if (!list.firstElementChild) return;
    const through_id = Number(list.firstElementChild.dataset.id);
    run([all.id], error.id, () => mark({ through_id }));
  };
  document.addEventListener("pointerdown", event => {
    if (!panel.contains(event.target) && !bell.contains(event.target)) close();
  });
  document.addEventListener("keydown", event => {
    if (event.key === "Escape" && !panel.hidden) {
      close();
      bell.focus();
    }
  });
  watchChanges(change => change.kind === "inbox", () => load());
}

setupInbox();
