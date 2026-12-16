"use strict";

function setupBoardForm() {
  const dialog = el("board-dialog");
  const form = dialog.querySelector("form");
  const queue = el("queue");
  const tag = el("tag-input");
  const error = el("board-error");
  const queues = new Map();
  const tags = new Map();

  function renderChoices(input, container, selected, limit) {
    container.replaceChildren();
    for (const [key, label] of selected) {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = label + " ×";
      button.setAttribute("aria-label", "Убрать " + label);
      button.onclick = () => {
        selected.delete(key);
        renderChoices(input, container, selected, limit);
        error.textContent = "";
        input.focus();
      };
      container.append(button);
    }
    input.disabled = selected.size >= limit;
    if (input === tag) el("add-tag").disabled = input.disabled;
  }

  function addQueue(id, name) {
    queues.set(id, name);
    renderChoices(queue, el("board-queues"), queues, 3);
  }
  const queueId = setupPicker("queue", { onChoose: addQueue, selected: queues });

  function addTags() {
    const words = tag.value.split(/[\s,]+/).filter(Boolean);
    if (words.some(word => !/^[a-z0-9_-]{2,10}$/.test(word))) {
      error.textContent = "Проверьте длину и символы в тегах.";
      tag.focus();
      return false;
    }
    if (new Set([...tags.keys(), ...words]).size > 5) {
      error.textContent = "Можно добавить до пяти тегов.";
      tag.focus();
      return false;
    }
    for (const word of words) tags.set(word, word);
    tag.value = "";
    renderChoices(tag, el("board-tags"), tags, 5);
    return true;
  }

  tag.onkeydown = event => {
    if (["Enter", " ", ","].includes(event.key)) {
      event.preventDefault();
      addTags();
    }
  };
  el("add-tag").onclick = () => {
    addTags();
    tag.focus();
  };
  el("new-board").onclick = () => {
    form.reset();
    queues.clear();
    tags.clear();
    renderChoices(queue, el("board-queues"), queues, 3);
    renderChoices(tag, el("board-tags"), tags, 5);
    error.textContent = "";
    dialog.showModal();
  };
  for (const button of dialog.querySelectorAll("[data-close]")) {
    button.onclick = () => dialog.close();
  }
  form.oninput = () => { error.textContent = ""; };
  form.onsubmit = event => {
    event.preventDefault();
    run(["board-submit"], "board-error", async () => {
      const id = queueId();
      if (id) {
        addQueue(id, queue.value.trim().toUpperCase());
        queue.value = "";
      }
      if (!addTags()) return;
      const data = values(form);
      data.queue_ids = [...queues.keys()];
      data.tags = [...tags.keys()];
      data.archive_days = Number(data.archive_days);
      const board = await api("/boards", "POST", data);
      location.assign("/boards/" + board.id);
    });
  };
}

if (el("board-dialog")) {
  setupBoardForm();
  watchChanges(change => change.kind === "board", async () => {
    const response = await fetch(location.href);
    if (response.redirected) return location.replace("/");
    if (!response.ok) throw new Error();
    const html = new DOMParser().parseFromString(await response.text(), "text/html");
    document.querySelector(".listing").replaceWith(html.querySelector(".listing"));
    setupSearch();
  });
}

function setupBoard(view) {
  const feedback = el("board-feedback");
  let dialog = el("filter-dialog");
  let settingsChanged = false;
  let archiveTimer, revision = 0;

  function scheduleArchive() {
    clearTimeout(archiveTimer);
    const seconds = Number(el("board-content").dataset.refresh);
    // Запасное обновление, если событие от сервера не дошло.
    if (seconds) archiveTimer = setTimeout(refresh, Math.min((seconds + 5) * 1000, 2147483647));
  }

  async function refresh(key, assignee, includeSettings = false) {
    const current = ++revision;
    try {
      const settings = includeSettings && !dialog.open;
      const headers = settings ? {} : { "X-Board-Content": "1" };
      const response = await fetch(location.href, { headers });
      if (response.redirected) return location.replace("/");
      if (!response.ok) throw new Error();
      const html = new DOMParser().parseFromString(await response.text(), "text/html");
      if (settings && !dialog.open) {
        settingsChanged = false;
        const updated = html.getElementById("filter-dialog");
        dialog.replaceWith(updated);
        dialog = updated;
        bindSettings();
      }
      if (current !== revision) return;
      const next = html.getElementById("board-content");
      const content = el("board-content");
      if (key || !content.isEqualNode(next)) {
        const left = content.querySelector(".columns").scrollLeft;
        content.replaceWith(next);
        next.querySelector(".columns").scrollLeft = left;
      }
      scheduleArchive();
      if (key && !dialog.open) {
        const row = assignee && next.querySelector('[data-assignee="' + assignee + '"]');
        const status = (row || next).querySelector('select[data-key="' + key + '"]');
        if (status) {
          status.focus({ preventScroll: true });
          status.closest(".ticket").scrollIntoView({ block: "nearest", inline: "nearest" });
        } else {
          feedback.textContent = key + " больше не отображается на этой доске.";
        }
      }
    } catch {
      if (current !== revision) return;
      feedback.classList.add("danger");
      feedback.textContent = "Не удалось обновить доску. ";
      const retry = document.createElement("button");
      retry.className = "link";
      retry.textContent = "Повторить";
      retry.onclick = () => {
        feedback.textContent = "";
        refresh(key, assignee, includeSettings);
      };
      feedback.append(retry);
    }
  }

  view.onchange = async event => {
    const status = event.target;
    if (!status.matches("select.status")) return;
    const key = status.dataset.key;
    const assignee = status.closest(".assignee-row")?.dataset.assignee;
    const previous = status.querySelector("[selected]").value;
    if (status.value === previous) return;
    feedback.textContent = "";
    feedback.classList.remove("danger");
    status.disabled = true;
    try {
      const task = await api("/tasks/" + key, "PATCH", { status: status.value });
      status.className = "status " + task.status;
      for (const option of status.options) option.defaultSelected = option.value === task.status;
      await refresh(key, assignee);
    } catch (error) {
      status.value = previous;
      feedback.classList.add("danger");
      feedback.textContent = error instanceof TypeError ? "Не удалось сохранить статус." : error.message;
    } finally {
      status.disabled = false;
    }
  };

  function bindSettings() {
    setupBoardFilters(dialog, refresh);
    dialog.onclose = () => {
      if (settingsChanged) refresh(null, null, true);
    };
  }

  bindSettings();
  scheduleArchive();
  watchChanges(change => change.kind === "task" || change.ids?.includes(Number(view.dataset.id)),
    full => {
      if (full) settingsChanged = true;
      return refresh(null, null, full);
    });
}

function setupBoardFilters(dialog, refresh) {
  const columns = setupBoardColumns();
  const form = el("filter-form");
  const days = form.elements.archive_days;
  const queues = el("queue-options");
  const tags = el("tag-options");
  const tag = el("tag-filter");
  const selected = group => Array.from(group.querySelectorAll(":checked"), box => box.value);
  const snapshot = () => ({
    queue_ids: selected(queues).map(Number),
    tags: selected(tags),
    archive_days: days.valueAsNumber,
  });
  let saved = snapshot();
  let confirming = false;
  let timer, saving, pendingColumns;

  function message(text, failed = false) {
    const state = el(dialog.open ? "save-state" : "board-feedback");
    state.classList.toggle("danger", failed);
    state.textContent = text;
  }

  function limitChoices() {
    for (const [group, limit] of [[queues, 3], [tags, 5]]) {
      const full = selected(group).length >= limit;
      for (const input of group.querySelectorAll("input")) input.disabled = full && !input.checked;
      if (group === tags) el("new-tag").disabled = full;
    }
  }

  // Пока сохраняется один набор изменений, пользователь может выбрать следующий.
  async function persist() {
    try {
      while (days.validity.valid) {
        const values = snapshot();
        const changes = {};
        const keepTags = dialog.open && !confirming && saved.tags.some(value => !values.tags.includes(value));
        for (const field of Object.keys(values)) {
          if (field === "tags" && keepTags) continue;
          if (JSON.stringify(values[field]) !== JSON.stringify(saved[field])) changes[field] = values[field];
        }
        if (pendingColumns) changes.columns = pendingColumns;
        if (!Object.keys(changes).length) {
          if (dialog.open) message(keepTags ? "Нажмите «Готово», чтобы убрать снятые теги." : "Фильтры сохранены");
          return true;
        }
        message("Сохраняем…");
        await api(location.pathname, "PATCH", changes);
        if (changes.columns) pendingColumns = null;
        Object.assign(saved, changes);
        if (!dialog.open) message("");
        await refresh();
      }
      return false;
    } catch (error) {
      pendingColumns = null;
      for (const box of form.querySelectorAll("input[type=checkbox]")) {
        const value = box.name === "queue_ids" ? Number(box.value) : box.value;
        box.checked = saved[box.name].includes(value);
      }
      days.value = saved.archive_days;
      limitChoices();
      const reason = error instanceof TypeError ? "Не удалось сохранить настройки." : error.message;
      message(reason + " Восстановлены сохранённые настройки.", true);
      return false;
    }
  }

  function save() {
    clearTimeout(timer);
    if (!saving) saving = persist().finally(() => { saving = null; });
    return saving;
  }

  function changed() {
    limitChoices();
    clearTimeout(timer);
    if (days.validity.valid) {
      message("Сохраняем…");
      timer = setTimeout(save, 250);
    } else {
      message("Введите целое число дней от нуля.", true);
    }
  }

  function searchQueues() {
    const prefix = el("queue-filter").value.trim().toLowerCase();
    let any = false;
    for (const label of queues.querySelectorAll("label")) {
      label.hidden = !label.textContent.trim().toLowerCase().startsWith(prefix);
      if (!label.hidden) any = true;
    }
    queues.querySelector("p").hidden = any;
  }

  function addTag() {
    const value = tag.value.trim();
    if (!/^[a-z0-9_-]{2,10}$/.test(value)) {
      message("Тег должен содержать от 2 до 10 символов — a–z, 0–9, дефис или подчёркивание.", true);
      return;
    }
    let box = tags.querySelector('input[value="' + value + '"]');
    if (!box) {
      const label = document.createElement("label");
      box = document.createElement("input");
      box.type = "checkbox";
      box.name = "tags";
      box.value = value;
      label.append(box, value);
      tags.prepend(label);
    }
    box.checked = true;
    tag.value = "";
    changed();
  }

  el("queue-filter").oninput = searchQueues;
  el("new-tag").onclick = addTag;
  tag.onkeydown = event => {
    if (event.key === "Enter" && tag.value.trim()) {
      event.preventDefault();
      el("new-tag").click();
    }
  };
  form.onchange = event => {
    if (event.target.type === "checkbox") changed();
  };
  days.oninput = changed;

  function clearSearch() {
    el("queue-filter").value = tag.value = "";
    searchQueues();
  }
  el("filters").onclick = () => {
    columns.open();
    for (const box of tags.querySelectorAll("input:not(:checked)")) box.closest("label").remove();
    clearSearch();
    limitChoices();
    el("save-state").textContent = "";
    el("board-feedback").textContent = "";
    dialog.showModal();
  };
  el("reset-filters").onclick = () => {
    if (columns.active()) return columns.reset();
    for (const box of form.querySelectorAll("input:checked")) box.checked = false;
    clearSearch();
    days.value = "7";
    changed();
  };
  form.onsubmit = async event => {
    event.preventDefault();
    if (confirming) return;
    const layout = columns.changes();
    if (layout === false) return;
    pendingColumns = layout;
    confirming = true;
    el("apply-filters").disabled = true;
    if (await save()) dialog.close();
    el("apply-filters").disabled = false;
    confirming = false;
  };
  function dismiss() {
    if (confirming) return;
    columns.open();
    if (!days.validity.valid) days.value = saved.archive_days;
    if (saved.tags.some(value => !selected(tags).includes(value))) {
      for (const box of tags.querySelectorAll("input")) box.checked = saved.tags.includes(box.value);
    }
    form.requestSubmit();
  }
  el("close-filters").onclick = dismiss;
  dialog.oncancel = event => {
    event.preventDefault();
    dismiss();
  };
}

const boardView = document.querySelector(".board-view");
if (boardView) setupBoard(boardView);
