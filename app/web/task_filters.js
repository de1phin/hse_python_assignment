"use strict";

function setupDropdowns() {
  const bar = document.querySelector(".sort-bar");
  let opened;

  function close() {
    if (!opened) return;
    opened.setAttribute("aria-expanded", "false");
    el(opened.getAttribute("aria-controls")).hidden = true;
    opened = null;
  }

  function align() {
    if (!opened) return;
    const panel = el(opened.getAttribute("aria-controls"));
    const room = bar.getBoundingClientRect().right - opened.getBoundingClientRect().left;
    panel.style.left = Math.min(0, room - panel.offsetWidth) + "px";
  }

  for (const toggle of bar.querySelectorAll(".filter-toggle")) {
    toggle.onclick = () => {
      const same = toggle === opened;
      close();
      if (same) return;
      opened = toggle;
      toggle.setAttribute("aria-expanded", "true");
      const panel = el(toggle.getAttribute("aria-controls"));
      panel.hidden = false;
      align();
      panel.querySelector("input").focus({ preventScroll: true });
    };
  }
  function outside(event) {
    if (opened && !opened.parentElement.contains(event.target)) close();
  }
  document.addEventListener("pointerdown", outside);
  document.addEventListener("focusin", outside);
  window.addEventListener("resize", align);
  bar.addEventListener("keydown", event => {
    if (opened && event.key === "Escape") {
      event.preventDefault();
      opened.focus();
      close();
    }
  });
  return close;
}

function setupList() {
  const close = setupDropdowns();
  const search = el("task-search");
  const params = new URLSearchParams(location.search);
  const active = el("active-filters");
  const direction = el("direction");
  const choices = document.querySelectorAll(".status-choice input");
  const choiceLabels = name => new Map(Array.from(choices)
    .filter(box => box.name === name)
    .map(box => [box.value, box.parentElement.textContent.trim()]));
  const names = source => new Map(Array.from(
    el(source).content.querySelectorAll("button"),
    option => [option.dataset.id, option.textContent.trim()]
  ));
  const queues = names("queue-options");
  const people = names("user-options");
  const labels = {
    queue_id: queues,
    author_id: people,
    assignee_id: new Map([...people, ["none", "Не указан"]]),
    status: choiceLabels("status"),
    type: choiceLabels("type"),
  };
  let timer, controller;

  watchChanges(change => change.kind === "task", () => {
    clearTimeout(timer);
    controller?.abort();
    return loadResults();
  });

  async function loadResults() {
    const url = "/tasks" + (params.size ? "?" + params : "");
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
  }

  function chip(label, name, value) {
    const button = document.createElement("button");
    button.textContent = label + " ×";
    button.setAttribute("aria-label", "Убрать " + label);
    button.onclick = () => {
      params.delete(name, value);
      apply();
    };
    active.append(button);
  }

  function render() {
    active.replaceChildren();
    for (const filter of document.querySelectorAll(".task-filter")) {
      const name = filter.dataset.field;
      const selected = params.getAll(name);
      const enabled = name === "period" ? params.has("since") || params.has("until") : selected.length > 0;
      filter.classList.toggle("applied", enabled);
      const label = filter.querySelector(".filter-toggle span").textContent;
      for (const value of selected) {
        chip(label + " · " + (labels[name]?.get(value) || value), name, value);
      }
    }
    for (const box of choices) box.checked = params.has(box.name, box.value);
    for (const id of ["since", "until"]) {
      el(id).value = "";
      if (!params.has(id)) continue;
      const date = new Date(params.get(id));
      if (id === "until") date.setDate(date.getDate() - 1);
      const local = Date.UTC(date.getFullYear(), date.getMonth(), date.getDate());
      el(id).value = new Date(local).toISOString().slice(0, 10);
      chip((id === "since" ? "С " : "По ") + date.toLocaleDateString("ru-RU"), id);
    }
    el("until").min = el("since").value;
    el("date-field").textContent = el("sort").value === "updated_at" ? "Дата обновления" : "Дата создания";
    if (active.childElementCount) {
      const reset = document.createElement("button");
      reset.id = "clear-task-filters";
      reset.textContent = "Сбросить";
      reset.onclick = () => {
        for (const name of ["queue_id", "author_id", "assignee_id", "tag", "status", "type", "since", "until"]) {
          params.delete(name);
        }
        apply();
      };
      active.append(reset);
    }
    const ids = params.getAll("queue_id");
    if (el("queue")) el("queue").defaultValue = ids.length === 1 ? queues.get(ids[0]) || "" : "";
  }

  function apply() {
    clearTimeout(timer);
    controller?.abort();
    params.delete("page");
    render();
    loadResults();
  }

  search.oninput = () => {
    clearTimeout(timer);
    controller?.abort();
    if (search.value.trim()) params.set("q", search.value.trim());
    else params.delete("q");
    params.delete("page");
    timer = setTimeout(loadResults, 220);
  };
  for (const input of document.querySelectorAll(".task-filter .picker input")) {
    const name = input.closest(".task-filter").dataset.field;
    setupPicker(input.id, {
      allowUnassigned: name === "assignee_id",
      selected: { has: value => params.has(name, String(value)) },
      onChoose(value) {
        params.append(name, value);
        apply();
      },
    });
  }
  for (const box of choices) {
    box.onchange = () => {
      if (box.checked) params.append(box.name, box.value);
      else params.delete(box.name, box.value);
      apply();
    };
  }

  const tag = el("filter-tag");
  tag.oninput = () => tag.setCustomValidity("");
  el("tag-filter-form").onsubmit = event => {
    event.preventDefault();
    const tags = tag.value.split(/[\s,]+/).filter(Boolean);
    if (!tags.length || tags.some(word => !/^[a-z0-9_-]{2,10}$/.test(word))) {
      tag.setCustomValidity("Проверьте длину и символы в тегах.");
      tag.reportValidity();
      return;
    }
    for (const word of tags) {
      if (!params.has("tag", word)) params.append("tag", word);
    }
    tag.value = "";
    tag.focus();
    apply();
  };

  el("since").onchange = () => { el("until").min = el("since").value; };
  el("period-form").onsubmit = event => {
    event.preventDefault();
    for (const id of ["since", "until"]) {
      params.delete(id);
      if (!el(id).value) continue;
      // Правая граница — начало следующего дня в часовом поясе устройства.
      const date = new Date(el(id).value + "T00:00:00");
      if (id === "until") date.setDate(date.getDate() + 1);
      params.set(id, date.toISOString());
    }
    close();
    apply();
  };
  el("sort").onchange = event => {
    params.set("sort", event.target.value);
    apply();
  };
  direction.onclick = () => {
    const next = direction.dataset.value === "asc" ? "desc" : "asc";
    direction.dataset.value = next;
    direction.title = next === "asc" ? "По возрастанию" : "По убыванию";
    direction.setAttribute("aria-label", direction.title);
    params.set("direction", next);
    apply();
  };
  render();
}

setupList();

function setupRecommendations() {
  const dialog = el("recommendations");
  const list = el("recommend-list");
  const message = el("recommend-message");
  const free = el("free-tasks");
  const button = el("recommend");

  button.onclick = async () => {
    button.disabled = true;
    list.replaceChildren();
    free.hidden = true;
    message.textContent = "Подбираем задачи…";
    dialog.showModal();
    try {
      const result = await api("/me/recommendations");
      free.hidden = false;
      if (!result.has_history) {
        message.textContent = "Когда вы выполните первую задачу, здесь появятся похожие.";
      } else if (!result.items.length) {
        message.textContent = "Среди свободных задач пока нет похожих на ваши выполненные.";
      } else {
        message.textContent = "Свободные задачи из всех очередей, похожие на те, что вы уже выполнили.";
      }
      for (const task of result.items) {
        const row = document.createElement("li");
        const link = document.createElement("a");
        link.href = "/tasks/" + task.key;
        const key = document.createElement("span");
        key.textContent = task.key;
        const reasons = document.createElement("small");
        reasons.textContent = "Совпадения · " + task.matched_words.join(", ");
        link.append(key, task.title, reasons);
        row.append(link);
        list.append(row);
      }
    } catch {
      message.textContent = "Не удалось подобрать задачи. Попробуйте ещё раз.";
    } finally {
      button.disabled = false;
    }
  };
}

setupRecommendations();
