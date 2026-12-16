"use strict";

// Одна вкладка может менять данные, пока в другой открыт тот же аккаунт.
const tabId = Array.from(crypto.getRandomValues(new Uint8Array(16)),
  byte => byte.toString(16).padStart(2, "0")).join("");

function watchChanges(matches, refresh) {
  let timer, busy = false, pending = false, sync = false;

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

  window.addEventListener("potok:change", ({ detail: change }) => {
    if (change.kind !== "sync" && !matches(change)) return;
    pending = true;
    if (change.kind === "sync" || change.kind === "board") sync = true;
    schedule();
  });
  window.addEventListener("pagehide", () => {
    clearTimeout(timer);
    timer = null;
  });
}

function connectEvents() {
  let socket, reconnect, delay = 500;
  function connect() {
    const url = new URL("/api/v1/events", location.href);
    url.protocol = location.protocol === "https:" ? "wss:" : "ws:";
    socket = new WebSocket(url);
    socket.onmessage = event => {
      delay = 500;
      const change = JSON.parse(event.data);
      if (change.source !== tabId) {
        window.dispatchEvent(new CustomEvent("potok:change", { detail: change }));
      }
    };
    socket.onclose = event => {
      if (event.code === 4401) return location.replace("/");
      reconnect = setTimeout(connect, delay);
      delay = Math.min(delay * 2, 15000);
    };
  }

  window.addEventListener("pagehide", () => {
    clearTimeout(reconnect);
    socket.onclose = null;
    socket.close();
  });
  window.addEventListener("pageshow", event => {
    if (event.persisted) connect();
  });
  connect();
}

document.addEventListener("DOMContentLoaded", connectEvents);
