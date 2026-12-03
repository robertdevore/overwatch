"use strict";

function createDiagnosticsPanel(api) {
  const tile = document.getElementById("observation-rate-tile");
  const rate = document.getElementById("observation-rate");
  const panel = document.getElementById("operational-diagnostics");
  const content = document.getElementById("diagnostics-content");
  const status = document.getElementById("diagnostics-api");
  const sampledAt = document.getElementById("diagnostics-sampled-at");
  const resourceHistory = document.getElementById("diagnostics-resource-history");
  const resourceSamples = resourceHistory.querySelector("ul");
  const stream = document.getElementById("diagnostics-events");
  let currentScope = "";
  let updatedAt = 0;
  let generation = 0;
  let inFlight = false;
  let diagnosticsUnavailable = false;
  const logPanel = document.getElementById("diagnostic-history");
  const logLevel = document.getElementById("diagnostic-level");
  const logStatus = document.getElementById("diagnostic-log-status");
  const logItems = document.getElementById("diagnostic-log");
  let logGeneration = 0;
  let logUpdatedAt = 0;

  function announce(message) {
    if (status.textContent !== message) status.textContent = message;
  }

  function clearResources() {
    resourceHistory.open = false;
    resourceHistory.hidden = true;
    resourceSamples.replaceChildren();
  }

  function reset() {
    generation++;
    currentScope = "";
    updatedAt = 0;
    inFlight = false;
    diagnosticsUnavailable = false;
    tile.hidden = true;
    rate.textContent = "Unavailable";
    announce("");
    sampledAt.textContent = "";
    stream.textContent = "";
    delete stream.dataset.delivery;
    content.replaceChildren();
    clearResources();
    logGeneration++;
    logUpdatedAt = 0;
    logPanel.open = false;
    logItems.replaceChildren();
    logStatus.textContent = "";
  }

  function connection(state, delivery) {
    const labels = {
      paused: "Event feed paused", connecting: "Connecting to event feed", live: "Event feed receiving updates",
      locked: "Event feed requires unlock", "rate-limited": "Event feed waiting to reconnect", retrying: "Event feed retrying",
    };
    stream.textContent = labels[state] || "";
    if (delivery) stream.dataset.delivery = delivery;
    else delete stream.dataset.delivery;
  }

  const bytes = value => value == null ? "Unavailable" : `${(value / 1048576).toLocaleString(undefined, { maximumFractionDigits: 1 })} MiB`;
  const fileBytes = value => value == null || value >= 1048576 ? bytes(value) : `${value.toLocaleString()} B`;
  const percent = value => value == null ? "Unavailable" : `${value.toFixed(1)}%`;

  function measurements(title, entries) {
    const section = element("section");
    const list = element("dl");
    for (const [label, value] of entries) list.append(element("dt", label), element("dd", String(value)));
    section.append(element("h3", title), list);
    return section;
  }

  function draw(data) {
    const { observations, resources, sensors, storage, workflows } = data;
    rate.textContent = observations.accepted_last_minute.toLocaleString();
    sampledAt.textContent = `Diagnostics received ${time(data.as_of)}`;
    const last = observations.last_observation;
    const rows = [
      ["Scope", [data.source, data.module].filter(Boolean).join(" · ")],
      ["Accepted in last five minutes", observations.accepted_last_five_minutes],
      ["Last retained observation", last ? time(last.measurement_time) : "Unavailable"],
      ["Last ingestion", last ? time(last.ingested_at) : "Unavailable"],
    ];
    const arrivals = measurements("Observation ingress", rows);
    const byModule = element("ul");
    for (const module of observations.modules) {
      const lag = module.mean_nonnegative_ingestion_lag_seconds;
      const duration = lag == null ? "unavailable" : `${lag.toFixed(1)} s`;
      byModule.append(element("li", `${names[module.module]} · ${module.accepted_last_minute}/min · ${module.accepted_last_five_minutes} in five minutes · mean ingestion lag ${duration} · ${module.future_timestamps} future timestamps`));
    }
    if (byModule.children.length) arrivals.append(byModule);
    const latest = resources.latest;
    const values = latest?.metrics;
    const system = measurements("Workstation resources", [
      ["Sample", latest ? `${time(latest.recorded_at)}${resources.status === "stale" ? " · stale" : ""}` : "Unavailable"],
      ["Host CPU", percent(values?.host_cpu_percent)],
      ["Collector CPU · one core", percent(values?.collector_cpu_percent_of_core)],
      ["Collector resident memory", bytes(values?.collector_resident_bytes)],
      ["Collector physical footprint", bytes(values?.collector_footprint_bytes)],
      ["Host physical memory", bytes(values?.host_memory_bytes)],
      ...(values?.host_memory_available_bytes == null ? [] : [["Host available memory", bytes(values.host_memory_available_bytes)]]),
      ["Host wired memory", bytes(values?.memory_wired_bytes)],
      ["Host compressed memory", bytes(values?.memory_compressed_bytes)],
      ["State volume free for writes", bytes(values?.volume_available_bytes)],
      ["State volume capacity", bytes(values?.volume_bytes)],
    ]);
    const pollTimings = Object.entries(values?.module_poll_timing ?? {});
    if (pollTimings.length) {
      const timings = element("ul");
      for (const [module, timing] of pollTimings) {
        const count = `${timing.count} ${timing.count === 1 ? "poll" : "polls"}`;
        const call = values.adapter_call_timing?.[module];
        const adapter = call ? ` · ${call.count} adapter ${call.count === 1 ? "call" : "calls"} · mean ${call.mean_ms.toFixed(1)} ms · max ${call.max_ms.toFixed(1)} ms` : "";
        timings.append(element("li", `${names[module]} · ${count} · mean ${timing.mean_ms.toFixed(1)} ms · max ${timing.max_ms.toFixed(1)} ms${adapter}`));
      }
      system.append(element("h4", "Module poll timings · latest sample"), timings);
    }
    resourceHistory.hidden = resources.history.length < 2;
    const history = resourceHistory.hidden ? [] : resources.history.map(sample =>
      `${time(sample.recorded_at)} · host CPU ${percent(sample.metrics.host_cpu_percent)} · collector resident memory ${bytes(sample.metrics.collector_resident_bytes)}`);
    if (history.length !== resourceSamples.children.length ||
        history.some((label, index) => resourceSamples.children[index].textContent !== label)) {
      resourceSamples.replaceChildren(...history.map(label => element("li", label)));
    }
    const platform = data.platform;
    const platformName = { macos: "macOS", linux: "Linux", windows: "Windows" };
    const support = { supported: "Supported", experimental: "Experimental",
      unsupported: "Unsupported", "hardware-dependent": "Hardware dependent" };
    const capabilities = measurements("Platform capabilities", [
      ["Workstation", `${platformName[platform.platform] ?? "Unknown"} · ${platform.architecture}`],
      ["Native adapter", platform.native_adapter === "ready" ? "Available" : "Unavailable"],
      ...platform.features.map(feature => [feature.label, `${support[feature.status]} · ${feature.requirement}`]),
    ]);
    content.replaceChildren(arrivals, capabilities, system, measurements("Workstation queues and storage", [
      ["Recently connected sensors", `${sensors.recently_connected} of ${sensors.enrolled}`],
      ["Sensors with stale contact", sensors.stale],
      ["Reported queue depth · connected sensors", sensors.reported_queue_depth],
      ["Running workflows", workflows.running],
      ["Unsuccessful workflows · last day", workflows.unsuccessful_last_day],
      ["SQLite allocated pages", `${storage.pages.toLocaleString()} of ${storage.page_limit.toLocaleString()}`],
      ["SQLite reusable pages", storage.reusable_pages.toLocaleString()],
      ["SQLite page headroom", storage.write_headroom_pages == null ? "Unavailable" :
        `${storage.write_headroom_pages.toLocaleString()} pages including reusable pages`],
      ["SQLite database file", fileBytes(data.storage_footprint?.database_bytes)],
      ["SQLite write-ahead log", fileBytes(data.storage_footprint?.wal_bytes)],
      ["SQLite shared-memory file", fileBytes(data.storage_footprint?.shared_memory_bytes)],
      ["SQLite total file size", fileBytes(data.storage_footprint?.total_bytes)],
    ]));
  }

  async function load(filters, module, force = false) {
    const source = filters.get("source");
    if (source === "synthetic" || filters.has("since") || filters.has("until")) {
      if (currentScope) reset();
      announce("Choose a live source and clear the time filter to view diagnostics.");
      return;
    }
    const scope = new URLSearchParams({ source, module }).toString();
    if (currentScope !== scope) {
      reset();
      currentScope = scope;
    }
    tile.hidden = false;
    if (inFlight || (!force && Date.now() - updatedAt < 10000)) return;
    const ticket = ++generation;
    inFlight = true;
    updatedAt = Date.now();
    try {
      const data = await api("diagnostics?" + scope);
      if (ticket === generation) {
        draw(data);
        if (diagnosticsUnavailable) announce("Diagnostics connection restored");
        diagnosticsUnavailable = false;
        refreshLog();
      }
    } catch {
      if (ticket !== generation) return;
      diagnosticsUnavailable = true;
      rate.textContent = "Unavailable";
      announce("Diagnostics request unavailable");
      sampledAt.textContent = "";
      content.replaceChildren();
      clearResources();
    } finally {
      if (ticket === generation) inFlight = false;
    }
  }

  async function refreshLog(force = false) {
    if (!currentScope || !panel.open || !logPanel.open || (!force && Date.now() - logUpdatedAt < 10000)) return;
    const ticket = ++logGeneration;
    logUpdatedAt = Date.now();
    try {
      const data = await api("diagnostic-events?" + new URLSearchParams({ level: logLevel.value }));
      if (ticket !== logGeneration) return;
      logStatus.textContent = data.events.length ? "" : "No events at this severity.";
      logItems.replaceChildren(...data.events.map(row => {
        const item = element("li");
        item.append(element("strong", `${row.code} · ${row.message}`),
          element("p", `${time(row.last_at)} · ${[row.level, row.module].filter(Boolean).join(" · ")}${row.occurrences > 1 ? ` · ${row.occurrences} occurrences` : ""}`),
          element("p", row.recovery));
        return item;
      }));
    } catch {
      if (ticket !== logGeneration) return;
      logStatus.textContent = "Health history unavailable";
      logItems.replaceChildren();
    }
  }

  logPanel.addEventListener("toggle", () => { if (logPanel.open) refreshLog(true); });
  logLevel.addEventListener("change", () => refreshLog(true));
  return { load, reset, connection };
}
