"use strict";

// Одна вкладка может менять данные, пока в другой открыт тот же аккаунт.
const tabId = Array.from(crypto.getRandomValues(new Uint8Array(16)),
  byte => byte.toString(16).padStart(2, "0")).join("");

function watchChanges(matches, refresh) {
  let socket, reconnect, timer, busy = false, pending = false, sync = false;
  let delay = 500;

  function schedule() {
    if (!busy && !timer) timer = setTimeout(update, 80);
  }

  async function update() {
    timer = null;
    busy = true;
    const full = sync;
    pending = sync = false;
    try {
      await refresh(full);
    } catch {
      pending = sync = true;
      timer = setTimeout(update, 2000);
    } finally {
      busy = false;
      if (pending) schedule();
    }
  }

  function connect() {
    const url = new URL("/api/v1/events", location.href);
    url.protocol = location.protocol === "https:" ? "wss:" : "ws:";
    socket = new WebSocket(url);
    socket.onmessage = event => {
      delay = 500;
      const change = JSON.parse(event.data);
      if (change.source === tabId || (change.kind !== "sync" && !matches(change))) return;
      pending = true;
      if (change.kind !== "task") sync = true;
      schedule();
    };
    socket.onclose = event => {
      if (event.code === 4401) return location.replace("/");
      reconnect = setTimeout(connect, delay);
      delay = Math.min(delay * 2, 15000);
    };
  }

  window.addEventListener("pagehide", () => {
    clearTimeout(reconnect);
    clearTimeout(timer);
    timer = null;
    socket.onclose = null;
    socket.close();
  });
  window.addEventListener("pageshow", event => {
    if (event.persisted) connect();
  });
  connect();
}
