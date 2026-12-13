"use strict";

function setupActivity() {
  const root = el("activity");
  const period = el("activity-period");
  const weeks = el("activity-weeks");
  const tip = el("activity-tip");
  const modes = root.querySelectorAll("[data-event]");
  const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  const dateLabel = new Intl.DateTimeFormat("ru-RU", {
    weekday: "short", day: "numeric", month: "long", year: "numeric", timeZone: "UTC",
  });
  let mode = "completed";

  function draw() {
    tip.hidden = true;
    const label = mode === "completed" ? "Выполнено" : "Создано";
    let total = 0;
    for (const cell of weeks.querySelectorAll("button")) {
      const count = Number(cell.dataset[mode]);
      total += count;
      cell.dataset.level = count >= 5 ? 4 : Math.min(count, 3);
      const date = dateLabel.format(new Date(cell.dataset.date));
      cell.setAttribute("aria-label", date + " · " + label + " " + count);
    }
    el("period-count").textContent = label + " за период · " + total;
  }

  function showDay(event) {
    const cell = event.target.closest("[data-date]");
    if (!cell) return;
    const rect = cell.getBoundingClientRect();
    const box = el("calendar").getBoundingClientRect();
    tip.textContent = cell.getAttribute("aria-label");
    tip.hidden = false;
    const half = tip.offsetWidth / 2;
    const center = rect.left + rect.width / 2 - box.left;
    tip.style.left = Math.max(half, Math.min(box.width - half, center)) + "px";
    tip.style.top = (rect.top - box.top - 7) + "px";
  }

  weeks.onpointerover = weeks.onfocusin = weeks.onclick = showDay;
  weeks.onpointerleave = weeks.onfocusout = () => { tip.hidden = true; };
  weeks.onkeydown = event => {
    if (event.key === "Escape") tip.hidden = true;
    const offset = { ArrowLeft: -7, ArrowRight: 7, ArrowUp: -1, ArrowDown: 1 }[event.key];
    if (!offset) return;
    event.preventDefault();
    const days = Array.from(weeks.querySelectorAll("button"));
    const next = days[days.indexOf(event.target) + offset];
    if (!next) return;
    event.target.tabIndex = -1;
    next.tabIndex = 0;
    next.focus();
  };
  for (const button of modes) {
    button.onclick = () => {
      mode = button.dataset.event;
      for (const option of modes) option.setAttribute("aria-pressed", String(option === button));
      draw();
    };
  }

  async function loadPeriod() {
    period.disabled = true;
    const url = new URL(location.pathname, location.origin);
    if (period.value) url.searchParams.set("year", period.value);
    try {
      const response = await fetch(url, {
        headers: { "X-Profile-Activity": "1", "X-Timezone": timezone },
      });
      if (response.redirected) return location.replace("/");
      if (!response.ok) throw new Error();
      const html = new DOMParser().parseFromString(await response.text(), "text/html");
      const next = html.getElementById("activity");
      weeks.replaceChildren(...next.querySelector("#activity-weeks").children);
      const select = next.querySelector("select");
      const year = select.value;
      period.replaceChildren(...select.children);
      period.value = year;
      el("activity-summary").textContent = next.querySelector("#activity-summary").textContent;
      root.dataset.zone = next.dataset.zone;
      el("activity-status").textContent = "";
      draw();
    } catch {
      period.value = period.querySelector("[selected]")?.value || "";
      el("activity-status").textContent = "Не удалось обновить календарь. Показаны данные в " + root.dataset.zone + ".";
    } finally {
      period.disabled = false;
    }
  }

  period.onchange = loadPeriod;
  draw();
  if (root.dataset.zone !== timezone) loadPeriod();
}

setupActivity();
