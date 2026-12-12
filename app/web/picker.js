"use strict";

function setupPicker(id, { onChoose, selected, allowUnassigned = false, loadOptions } = {}) {
  const input = el(id);
  const picker = input.closest(".picker");
  const list = picker.querySelector(".suggestions");
  const empty = list.querySelector("p");
  const buttons = loadOptions ? [] : el(input.dataset.source).content.querySelectorAll("button");
  const options = Array.from(buttons, button => {
    const { value, name } = button.dataset;
    const words = name ? [value, name, ...name.split(/\s+/)] : [value];
    return { button, words: words.map(word => word.toLowerCase()) };
  });
  let matches = [], index = -1;
  let timer, revision = 0, chosen;

  function query() {
    const text = input.value.trim().toLowerCase();
    return input.dataset.source === "user-options" ? text.replace(/^@/, "") : text;
  }

  function close() {
    clearTimeout(timer);
    revision++;
    list.hidden = true;
    input.setAttribute("aria-expanded", "false");
    input.removeAttribute("aria-activedescendant");
  }
  function choose(option) {
    close();
    if (onChoose) {
      const key = option.dataset.id;
      onChoose(key === "none" ? key : Number(key), option.dataset.value);
      input.value = "";
      if (allowUnassigned) suggest();
    } else {
      input.value = option.dataset.value;
      chosen = option.dataset;
    }
    input.focus();
  }
  function suggest() {
    const prefix = query();
    close();
    const showUnassigned = allowUnassigned && !selected?.has("none");
    if (!prefix && !showUnassigned) return;
    matches = [];
    index = -1;
    if (loadOptions) {
      const current = revision;
      timer = setTimeout(async () => {
        try {
          const items = await loadOptions(prefix);
          if (current !== revision) return;
          matches = items;
          empty.textContent = "Нет совпадений";
        } catch {
          if (current !== revision) return;
          empty.textContent = "Не удалось загрузить подсказки.";
        }
        show();
      }, 180);
      return;
    }
    if (!prefix) {
      const option = document.createElement("button");
      option.type = "button";
      option.tabIndex = -1;
      option.setAttribute("role", "option");
      option.dataset.id = "none";
      option.textContent = "Не указан";
      matches.push(option);
    } else {
      for (const { button, words } of options) {
        if (selected?.has(Number(button.dataset.id))) continue;
        if (!words.some(word => word.startsWith(prefix))) continue;
        matches.push(button.cloneNode(true));
        if (matches.length === 5) break;
      }
    }
    show();
  }
  function show() {
    for (const option of matches) {
      option.id = id + "-option-" + option.dataset.id;
      option.setAttribute("aria-selected", "false");
    }
    empty.hidden = matches.length > 0;
    list.replaceChildren(empty, ...matches);
    list.hidden = false;
    input.setAttribute("aria-expanded", "true");
  }
  input.onfocus = () => {
    input.select();
    if (onChoose || (loadOptions && !chosen)) suggest();
  };
  input.oninput = () => {
    chosen = null;
    suggest();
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
  input.form?.addEventListener("reset", () => {
    chosen = null;
    close();
  });
  return () => {
    if (loadOptions) return chosen ? Number(chosen.id) : null;
    const value = query();
    if (!value && !input.required) return null;
    const match = options.find(option => option.words[0] === value);
    if (!match) {
      throw new Error(id === "queue" ? "Выберите очередь из списка." :
        "Выберите исполнителя из списка или очистите поле.");
    }
    return Number(match.button.dataset.id);
  };
}
