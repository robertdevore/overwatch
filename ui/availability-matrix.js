"use strict";

function createAvailabilityMatrix({ api, time, inspect }) {
  const panel = document.getElementById("availability-matrix");
  const status = document.getElementById("availability-status");
  const table = document.getElementById("availability-table");
  const scroll = table.parentElement;
  const head = table.tHead;
  const body = table.tBodies[0];
  const sourceLabels = { local: "Registered Bluetooth", sensor: "Enrolled sensors", router: "Monitored gateways" };
  const stateLabels = {
    "interface-active": "Interface active", "interface-inactive": "No active interface", "interface-missing": "Interface missing",
    "echo-replied": "Echo replies", "echo-loss": "Partial echo loss", "no-echo": "No echo reply",
    seen: "Detected", "not-seen": "Not detected", online: "Online", degraded: "Degraded", down: "Down",
    "contact-observed": "Contact observed", "contact-restored": "Contact restored", "contact-overdue": "Contact overdue",
  };
  let generation = 0;
  let request = "";
  let lastFetch = -Infinity;
  let activeRequest;
  let pendingRender;

  function clear() {
    generation++;
    activeRequest?.abort();
    activeRequest = undefined;
    pendingRender = undefined;
    request = "";
    lastFetch = -Infinity;
    status.textContent = "";
    scroll.hidden = table.hidden = true;
    head.replaceChildren();
    body.replaceChildren();
  }

  function header(scope, text) {
    const th = document.createElement("th");
    th.scope = scope;
    th.textContent = text;
    return th;
  }

  function render(data, historical, module) {
    const source = data.source === "local" && module === "network" ? "Workstation network" : sourceLabels[data.source];
    status.textContent = `${source}${historical ? " playback" : ""} · ${time(data.since)} – ${time(data.until)}`;
    if (data.range_limited) status.textContent += " · Latest 31 days shown.";
    if (data.truncated) status.textContent += " · First 50 entries shown.";
    if (!data.rows.length) status.textContent += " · No entries for this time range.";

    const columns = document.createElement("tr");
    columns.append(header("col", "Equipment or infrastructure"));
    const times = [];
    for (let index = 0; index < data.bucket_count; index++) {
      const first = data.since + index * data.bucket_seconds;
      const last = Math.min(data.until, first + data.bucket_seconds - 1);
      const label = first === last ? time(first) : `${time(first)} – ${time(last)}`;
      times.push(label);
      const th = header("col", time(first));
      th.setAttribute("aria-label", label);
      th.title = label;
      columns.append(th);
    }
    const entries = data.rows.map(row => {
      const tr = document.createElement("tr");
      const label = row.retired ? `${row.label} (retired)` : row.label;
      tr.append(header("row", label));
      const cells = new Map(row.cells.map(cell => [cell.bucket, cell]));
      for (let index = 0; index < times.length; index++) {
        const td = document.createElement("td");
        const cell = cells.get(index);
        if (cell) {
          const state = stateLabels[cell.state];
          const button = document.createElement("button");
          button.type = "button";
          button.className = "secondary";
          button.dataset.state = cell.state;
          button.textContent = state;
          const summary = document.createElement("small");
          const impairments = cell.impairments ? ` · ${cell.impairments} impaired` : "";
          summary.textContent = `${cell.samples} sample${cell.samples === 1 ? "" : "s"} · ${cell.quality}${impairments}`;
          button.append(summary);
          button.setAttribute("aria-label", `${label}, ${state}, ${time(cell.observed_at)}, ${summary.textContent}. Inspect evidence`);
          button.addEventListener("click", () => inspect(cell.digest, true, data.source));
          td.append(button);
        } else {
          td.textContent = "No sample";
        }
        tr.append(td);
      }
      return tr;
    });
    head.replaceChildren(columns);
    body.replaceChildren(...entries);
    scroll.hidden = table.hidden = !entries.length;
  }

  function applyPendingRender() {
    if (!pendingRender || !panel.open || table.contains(document.activeElement)) return;
    const { data, historical, module } = pendingRender;
    pendingRender = undefined;
    render(data, historical, module);
  }

  table.addEventListener("focusout", () => setTimeout(applyPendingRender, 0));

  async function load(params, module) {
    if (!panel.open) return;
    const query = new URLSearchParams(params);
    const source = query.get("source");
    const modules = source === "local" ? ["bluetooth", "network"] : ["network"];
    if (!sourceLabels[source] || (module && !modules.includes(module))) {
      clear();
      status.textContent = "No availability history for this source and module.";
      return;
    }
    query.delete("latest");
    query.set("module", module);
    const next = query.toString();
    const historical = query.has("until");
    if (request === next && (historical || performance.now() - lastFetch < 15000 || table.contains(document.activeElement))) return;
    const current = ++generation;
    activeRequest?.abort();
    const controller = new AbortController();
    activeRequest = controller;
    pendingRender = undefined;
    request = next;
    lastFetch = performance.now();
    if (table.hidden) status.textContent = "Loading availability history…";
    try {
      const data = await api("availability-history?" + query, undefined, controller.signal);
      if (generation !== current || !panel.open) return;
      pendingRender = { data, historical, module };
      applyPendingRender();
    } catch {
      if (generation !== current) return;
      clear();
      status.textContent = "Availability history is unavailable.";
    } finally {
      if (activeRequest === controller) activeRequest = undefined;
    }
  }

  return { clear, load };
}
