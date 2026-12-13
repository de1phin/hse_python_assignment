"use strict";

function setupBoardColumns() {
  const panel = el("column-editor");
  const list = el("column-list");
  const add = el("add-column");
  const selects = [...panel.querySelectorAll("select")];
  const error = el("column-error");
  let columns, original;

  function showColumns(active) {
    panel.hidden = !active;
    el("column-hint").hidden = !active;
    el("board-filters").hidden = active;
    el("show-columns").setAttribute("aria-pressed", String(active));
    el("show-filters").setAttribute("aria-pressed", String(!active));
    el("reset-filters").textContent = active ? "По умолчанию" : "Сбросить";
  }
  el("show-columns").onclick = () => {
    if (el("filter-form").elements.archive_days.reportValidity()) showColumns(true);
  };
  el("show-filters").onclick = () => showColumns(false);

  function label(column, index) {
    return column.name.trim() || "Колонка " + (index + 1);
  }

  function render() {
    error.textContent = "";
    list.replaceChildren();
    add.disabled = columns.length >= selects.length;
    columns.forEach((column, i) => {
      const row = el("column-template").content.firstElementChild.cloneNode(true);
      const input = row.querySelector("input");
      input.value = column.name;
      input.setAttribute("aria-label", "Название колонки " + (i + 1));
      input.oninput = () => {
        error.textContent = "";
        column.name = input.value;
        for (const select of selects) select.options[i].textContent = label(column, i);
      };
      for (const button of row.querySelectorAll("button")) {
        button.setAttribute("aria-label", button.title + " · " + (i + 1));
        const move = Number(button.dataset.move);
        const next = i + move;
        button.disabled = move ? next < 0 || next >= columns.length : columns.length === 1;
        button.onclick = () => {
          columns.splice(i, 1);
          const destination = move ? next : Math.min(i, columns.length - 1);
          if (move) columns.splice(destination, 0, column);
          else columns[destination].statuses.push(...column.statuses);
          render();
          list.children[destination].querySelector("input").focus();
        };
      }
      list.append(row);
    });
    for (const select of selects) {
      const status = select.dataset.status;
      select.replaceChildren(...columns.map((c, i) => new Option(label(c, i), i)));
      select.selectedIndex = columns.findIndex(c => c.statuses.includes(status));
      select.onchange = () => {
        error.textContent = "";
        const previous = columns.find(c => c.statuses.includes(status));
        previous.statuses = previous.statuses.filter(s => s !== status);
        columns[select.selectedIndex].statuses.push(status);
      };
    }
  }

  add.onclick = () => {
    columns.push({ name: "", statuses: [] });
    render();
    list.lastElementChild.querySelector("input").focus();
  };

  function open() {
    original = JSON.parse(el("board-content").dataset.layout);
    columns = structuredClone(original);
    render();
    showColumns(false);
  }

  function reset() {
    columns = JSON.parse(panel.dataset.defaults);
    render();
  }

  function changes() {
    const names = new Set();
    const result = [];
    for (const [index, column] of columns.entries()) {
      const name = column.name.trim();
      const key = name.toLowerCase();
      let reason = "";
      if (!name) reason = "Укажите название колонки.";
      else if (names.has(key)) reason = "Названия колонок должны различаться.";
      else if (!column.statuses.length) reason = "Назначьте хотя бы один статус колонке «" + name + "».";
      if (reason) {
        showColumns(true);
        error.textContent = reason;
        list.children[index].querySelector("input").focus();
        return false;
      }
      names.add(key);
      const statuses = selects.map(s => s.dataset.status).filter(s => column.statuses.includes(s));
      result.push({ name, statuses });
    }
    return JSON.stringify(original) === JSON.stringify(result) ? null : result;
  }

  return { open, reset, changes, active: () => !panel.hidden };
}
