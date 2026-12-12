"""Small same-origin progressive enhancement for the diagnostic event table."""

LIVE_SCRIPT_PATH = "/assets/diagnostics-live.js"

LIVE_SCRIPT = b"""(() => {
  "use strict";
  const controls = document.getElementById("diagnostic-live-controls");
  const rows = document.getElementById("diagnostic-live-rows");
  const toggle = document.getElementById("diagnostic-live-toggle");
  const refreshed = document.getElementById("diagnostic-live-time");
  const status = document.getElementById("diagnostic-live-status");
  const reload = document.getElementById("diagnostic-live-reload");
  if (!controls || !rows || !toggle || !refreshed || !status || !reload) return;

  const url = new URL(controls.dataset.url, window.location.origin);
  if (url.origin !== window.location.origin || url.pathname !== "/admin/diagnostics/live") return;
  const preference = "news-playlist-diagnostics-paused";
  let paused = false;
  try { paused = localStorage.getItem(preference) === "1"; } catch (_) { /* optional */ }
  let timer = null;
  let running = false;
  let stopped = false;
  let active = true;
  let generation = 0;

  function stamp() {
    const now = new Date();
    refreshed.dateTime = now.toISOString();
    refreshed.textContent = now.toLocaleTimeString(document.documentElement.lang);
  }

  function cancelTimer() {
    if (timer !== null) clearTimeout(timer);
    timer = null;
    generation += 1;
  }

  function schedule() {
    if (paused || stopped || running || !active || document.hidden || timer !== null) return;
    timer = setTimeout(poll, 10000);
  }

  function current(epoch) {
    return epoch === generation && !paused && !stopped && active && !document.hidden;
  }

  // Recreate only inert table cells from the shared, escaped server-rendered rows.
  // Never insert returned markup, attributes, URLs or event handlers into the page.
  function replacement(text) {
    const parsed = new DOMParser().parseFromString(text, "text/html");
    const table = parsed.getElementById("diagnostic-live-rows");
    if (!table || table.tagName !== "TBODY") throw new Error("Missing diagnostic rows");
    const result = [];
    for (const row of table.rows) {
      if (row.cells.length !== 8 && row.cells.length !== 1) throw new Error("Invalid rows");
      const next = document.createElement("tr");
      for (const cell of row.cells) {
        const td = document.createElement("td");
        if (row.cells.length === 1) td.colSpan = 8;
        if (cell.firstElementChild && cell.firstElementChild.tagName === "CODE") {
          const code = document.createElement("code");
          code.textContent = cell.textContent;
          td.append(code);
        } else {
          td.textContent = cell.textContent;
          if (cell.firstElementChild && cell.firstElementChild.lang === "es") td.lang = "es";
        }
        next.append(td);
      }
      result.push(next);
    }
    if (result.length === 0 || result.length > 500) throw new Error("Invalid row count");
    return result;
  }

  async function poll() {
    timer = null;
    if (paused || stopped || running || !active || document.hidden) return;
    const epoch = generation;
    running = true;
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 8000);
    try {
      const response = await fetch(url, {
        credentials: "same-origin", cache: "no-store", redirect: "error", signal: controller.signal,
      });
      if (!current(epoch)) return;
      if ([401, 403, 404].includes(response.status)) {
        stopped = true;
        toggle.disabled = true;
        status.textContent = controls.dataset.expired;
        reload.hidden = false;
        return;
      }
      if (!response.ok) throw new Error("Diagnostic refresh failed");
      const next = replacement(await response.text());
      if (!current(epoch)) return;
      const x = window.scrollX;
      const y = window.scrollY;
      rows.replaceChildren(...next);
      window.scrollTo(x, y);
      stamp();
      status.textContent = "";
    } catch (_) {
      if (current(epoch)) status.textContent = controls.dataset.stale;
    } finally {
      clearTimeout(timeout);
      running = false;
      schedule();
    }
  }

  function label() {
    toggle.textContent = paused ? controls.dataset.resume : controls.dataset.pause;
  }

  toggle.addEventListener("click", () => {
    paused = !paused;
    cancelTimer();
    try { localStorage.setItem(preference, paused ? "1" : "0"); } catch (_) { /* optional */ }
    label();
    schedule();
  });
  document.addEventListener("visibilitychange", () => { cancelTimer(); schedule(); });
  window.addEventListener("pagehide", () => { active = false; cancelTimer(); });
  window.addEventListener("pageshow", () => { active = true; schedule(); });
  label();
  stamp();
  controls.hidden = false;
  schedule();
})();
"""
