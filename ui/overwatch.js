"use strict";

const byId = id => document.getElementById(id);
const dashboardWritable = document.documentElement.dataset.dashboardAccess === "read-write";
byId("read-only-dashboard").hidden = dashboardWritable;
const names = { wifi: "Wi-Fi", bluetooth: "Bluetooth", network: "Network", radio: "Radio" };
const sourceNames = { local: "Workstation", synthetic: "Synthetic replay", sensor: "Enrolled sensor", router: "Router telemetry" };
let key = "";
let rows = [];
let activeRefresh;
let activeSensorRefresh;
let refreshRequested = false;
let generation = 0;
let initialView = true;
let pendingModuleSettings = 0;
let moduleSettingsRevision = 0;
let radioScenario;
let receiverScenario;
let activeReview;

function element(tag, text, className) {
  const node = document.createElement(tag);
  node.textContent = text ?? "";
  if (className) node.className = className;
  return node;
}

function button(text, action) {
  const node = element("button", text, "secondary");
  node.type = "button";
  node.addEventListener("click", action);
  return node;
}

function showError(message = "") {
  byId("error").textContent = message;
  byId("error").hidden = !message;
}

function waitForRetry(milliseconds, signal) {
  signal.throwIfAborted();
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      signal.removeEventListener("abort", cancel);
      resolve();
    }, milliseconds);
    function cancel() {
      clearTimeout(timer);
      reject(signal.reason);
    }
    signal.addEventListener("abort", cancel, { once: true });
  });
}

async function apiResponse(path, data, pendingRefresh, timeoutMs = 8000) {
  const headers = { "X-Overwatch-Key": key };
  const deadline = AbortSignal.timeout(timeoutMs);
  const signal = pendingRefresh ? AbortSignal.any([pendingRefresh, deadline]) : deadline;
  const options = { headers, signal };
  if (data) {
    if (!dashboardWritable) throw new Error("This dashboard is read-only.");
    options.method = "POST";
    options.body = JSON.stringify(data);
    headers["Content-Type"] = "application/json";
  }
  const url = "/api/v1/" + path;
  let response = await fetch(url, options);
  // The runtime sends Retry-After when its bounded HTTP worker pool is full.
  const retryAfter = response.status === 503 ? response.headers.get("Retry-After") : null;
  const retryDelay = /^[1-7]$/.test(retryAfter) ? Number(retryAfter) * 1000 : null;
  if (!data && (response.status === 408 || retryDelay !== null) && !signal.aborted && key === headers["X-Overwatch-Key"]) {
    await response.body?.cancel();
    if (retryDelay !== null) await waitForRetry(retryDelay, signal);
    if (key !== headers["X-Overwatch-Key"]) throw new DOMException("Dashboard session changed", "AbortError");
    response = await fetch(url, options);
  }
  if (!response.ok) {
    const problem = await response.json().catch(() => ({}));
    throw new Error(problem.error ?? `Request failed (${response.status})`);
  }
  return response;
}

async function api(path, data, pendingRefresh, timeoutMs) {
  return (await apiResponse(path, data, pendingRefresh, timeoutMs)).json();
}

function query() {
  const params = new URLSearchParams({ source: byId("source").value, latest: "1" });
  for (const name of ["since","until"]) {
    const date = byId(name).value;
    if (date) params.set(name, String(Math.floor(new Date(date).getTime() / 1000)));
  }
  return params;
}

function time(seconds) {
  return new Date(seconds * 1000).toLocaleString();
}

async function viewEvidence(digest, includeEarlier = false, source) {
  const requestedView = generation;
  try {
    const params = query();
    if (includeEarlier) params.delete("since");
    if (source) params.set("source", source);
    params.set("digest", digest);
    const evidence = await api("evidence?" + params);
    if (!key || generation !== requestedView) return;
    const dialog = byId("evidence");
    const summary = byId("evidence-summary");
    byId("evidence-integrity").textContent = evidence.verified ? "Stored digest verified." : "Stored digest verification failed.";
    summary.replaceChildren();
    if (evidence.verified) {
      const record = evidence.record;
      const fields = [
        ["Observation", `${names[record.module]} · ${record.metric} · ${time(record.ts)}`],
        ["Measurement", `${record.value} ${record.unit} · ${record.quality} quality`],
        ["Source", `${sourceNames[record.source]} · ${record.sensor} / ${record.subject}`],
      ];
      if (record.provenance) fields.push(["Collection method", record.provenance.collection_method]);
      for (const [label, value] of fields) summary.append(element("dt", label), element("dd", value));
    }
    const asset = byId("evidence-asset");
    const linked = evidence.verified && evidence.linked_asset;
    asset.hidden = !linked;
    asset.replaceChildren();
    if (linked) {
      const action = button("Inspect linked equipment", () => {
        if (generation !== requestedView || !dialog.open) return;
        dialog.close();
        inspectAsset(linked.id, params.get("until"));
        assetDialog.querySelector("button").focus();
      });
      action.setAttribute("aria-label", `Inspect linked equipment ${linked.label}`);
      asset.append(`${linked.label} · Operational importance ${linked.importance} `, action);
    }
    byId("evidence-json").open = false;
    byId("evidence-body").textContent = JSON.stringify(evidence, null, 2);
    dialog.showModal();
  } catch (error) {
    if (key && generation === requestedView) showError(error.message);
  }
}

function list(node, items, render, empty) {
  node.replaceChildren(...(items.length ? items.map(render) : [element("p", empty, "note")]));
}

let assetSequence = 0;
const assetDialog = byId("asset-inspector");
const assetCategories = ["computer", "mobile-device", "router", "access-point", "server", "camera", "iot-device",
  "bluetooth-peripheral", "sensor", "sdr-receiver", "development-board", "other", "peripheral", "receiver"];
const assetProfileFields = [
  ["manufacturer", "Manufacturer"], ["model", "Model"], ["interfaces", "Interfaces", "list"],
  ["network_identifiers", "Network identifiers", "list"], ["bluetooth_identifiers", "Bluetooth identifiers", "list"],
  ["expected_availability", "Expected availability", ["unspecified", "continuous", "scheduled", "on-demand"]],
  ["operational_importance", "Operational importance", ["unspecified", "routine", "important", "critical"]],
  ["operating_characteristics", "Operating characteristics", "area"], ["sensors", "Enrolled sensor IDs", "list"],
  ["routers", "Router profile IDs", "list"], ["tags", "Tags", "list"], ["notes", "Notes", "area"],
];

function clearAsset() {
  assetSequence++;
  assetDialog.close();
  byId("asset-content").replaceChildren();
  byId("asset-status").textContent = "";
}

assetDialog.addEventListener("close", () => {
  if (!assetDialog.open) clearAsset();
});

function assetField(name, title, value = "", mode, required = false) {
  const label = element("label", title);
  let control;
  if (Array.isArray(mode)) {
    control = element("select");
    for (const option of mode) {
      const item = element("option", option);
      item.value = option;
      control.append(item);
    }
  } else {
    control = element(mode === "area" || mode === "list" ? "textarea" : "input");
    if (mode === "list") control.placeholder = "One entry per line";
  }
  control.name = name;
  control.required = required;
  control.value = Array.isArray(value) ? value.join("\n") : value;
  label.append(control);
  return label;
}

function assetForm(label, fields, save) {
  const form = element("form", "", "row");
  const submit = element("button", label, "secondary");
  form.append(...fields, submit);
  form.addEventListener("submit", async event => {
    event.preventDefault();
    const request = assetSequence;
    submit.disabled = true;
    byId("asset-status").textContent = "";
    try {
      await save(Object.fromEntries(new FormData(form)));
    } catch (error) {
      if (assetSequence === request) byId("asset-status").textContent = error.message;
    } finally {
      submit.disabled = false;
    }
  });
  return form;
}

function renderSensors(sensors) {
  const container = byId("sensor-list");
  if (!sensors.length) {
    if (!container.querySelector(":scope > .note")) container.replaceChildren(element("p", "No enrolled sensors.", "note"));
    return;
  }
  const existing = new Map(Array.from(container.querySelectorAll("details"), row => [row.dataset.sensorId, row]));
  const status = { enrolled: "Awaiting first contact", online: "Online", offline: "Offline", revoked: "Revoked" };
  for (const [index, sensor] of sensors.entries()) {
    const row = existing.get(sensor.id) ?? sensorDetails(sensor.id);
    existing.delete(sensor.id);
    if (container.children[index] !== row) container.insertBefore(row, container.children[index] ?? null);
    const heading = `${sensor.label} · ${status[sensor.status] ?? "Unavailable"}`;
    const summary = row.querySelector("summary");
    if (summary.textContent !== heading) summary.textContent = heading;
    const offset = sensor.clock_offset;
    const fields = [
      ["Sensor ID", sensor.id], ["Authorized scope", sensor.scope],
      ["Authorized modules", sensor.modules.map(module => names[module] ?? module).join(", ")],
      ["Reported modules", Array.isArray(sensor.capabilities) && sensor.capabilities.length ? sensor.capabilities.map(module => names[module] ?? module).join(", ") : "Unavailable"],
      ["Last contact", sensor.last_seen == null ? "Unavailable" : time(sensor.last_seen)],
      ["Clock offset", offset == null ? "Unavailable" : offset === 0 ? "0 s" : `${Math.abs(offset)} s ${offset < 0 ? "behind" : "ahead"}`],
      ["Reported queue depth", sensor.queue_depth ?? "Unavailable"],
      ["Adapter", sensor.adapter || "Unavailable"], ["Software", sensor.software || "Unavailable"],
      ["Accepted observations", `${sensor.good_rows ?? 0} good · ${sensor.limited_rows ?? 0} limited`],
    ];
    const list = row.querySelector("dl");
    for (const [i, [label, value]] of fields.entries()) {
      const current = list.children[2 * i + 1];
      if (!current) list.append(element("dt", label), element("dd", String(value)));
      else if (current.textContent !== String(value)) current.textContent = String(value);
    }
  }
  for (const row of existing.values()) row.remove();
  container.querySelector(":scope > .note")?.remove();
}

async function refreshSensors(visible) {
  const panel = byId("sensor-panel");
  const list = byId("sensor-list");
  const status = byId("sensor-list-status");
  panel.hidden = !visible;
  if (!visible) {
    if (list.firstChild) list.replaceChildren();
    status.hidden = true;
    status.textContent = "";
    return;
  }
  if (activeSensorRefresh) return;
  const controller = new AbortController();
  activeSensorRefresh = controller;
  if (!list.firstChild) {
    status.textContent = "Loading enrolled sensors…";
    status.hidden = false;
  }
  try {
    const sensors = await api("sensors", undefined, controller.signal);
    if (controller.signal.aborted) return;
    renderSensors(sensors);
    status.hidden = true;
    status.textContent = "";
  } catch {
    if (controller.signal.aborted) return;
    status.textContent = list.firstChild ? "Unable to refresh enrolled sensors." : "Enrolled sensors unavailable.";
    status.hidden = false;
  } finally {
    if (activeSensorRefresh === controller) activeSensorRefresh = undefined;
  }
}

function sensorDetails(id) {
  const row = element("details");
  row.dataset.sensorId = id;
  const status = element("p", "", "note");
  status.setAttribute("role", "status");
  const readings = element("ul");
  let request = 0;
  // Disclosure events are deferred. Keep authorization tied to the selected view.
  const inLiveSensorView = () => key && row.isConnected && row.open &&
    byId("source").value === "sensor" && !byId("until").value;
  const load = async () => {
    if (!inLiveSensorView()) return;
    const ticket = ++request;
    const current = () => inLiveSensorView() && ticket === request;
    status.textContent = "Loading recent observations…";
    try {
      const params = new URLSearchParams({ source: "sensor", sensor: id, latest: "1" });
      const records = await api("observations?" + params);
      if (!current()) return;
      const latest = records.slice(-6).reverse();
      readings.replaceChildren(...latest.map(record => {
        const reading = element("li", `${time(record.ts)} · ${names[record.module] ?? record.module} · ${record.metric} · ${record.value} ${record.unit} · ${record.quality} `);
        reading.append(button("Inspect evidence", () => viewEvidence(record.digest, true, "sensor")));
        return reading;
      }));
      status.textContent = latest.length ? "" : "No retained observations for this sensor.";
    } catch {
      if (!current()) return;
      readings.replaceChildren();
      status.textContent = "Recent observations are unavailable.";
    }
  };
  row.addEventListener("toggle", () => {
    if (row.open) load();
    else request++;
  });
  row.append(element("summary"), element("dl"), element("h3", "Recent retained observations"),
    button("Refresh observations", load), status, readings);
  return row;
}

function renderAsset(asset) {
  const item = element("div", "", "row");
  item.append(element("strong", asset.label),
    element("span", `${asset.category} · ${asset.scope} · ${asset.authorization}`),
    button("Inspect asset", () => inspectAsset(asset.id)));
  return item;
}

function assetEvidenceLink(link) {
  const item = element("li", `${time(link.observed_at)} · ${link.source} · ${link.subject} · ${link.reason}`);
  if (link.unlinked_at != null) item.append(element("span", ` · Unlinked at ${time(link.unlinked_at)} · ${link.unlink_reason}`));
  if (link.retained) item.append(" ", button("Inspect observation", () => viewEvidence(link.digest, true, link.source)));
  else item.append(" · Observation expired");
  return item;
}

async function inspectAsset(id, until = query().get("until")) {
  const request = ++assetSequence;
  const params = new URLSearchParams({ id });
  if (until) params.set("until", until);
  const content = byId("asset-content");
  content.replaceChildren();
  byId("asset-title").textContent = "Asset";
  byId("asset-status").textContent = "Loading…";
  if (!assetDialog.open) assetDialog.showModal();
  try {
    const asset = await api("asset?" + params);
    if (assetSequence !== request || !assetDialog.open || !key) return;
    byId("asset-title").textContent = asset.label;
    byId("asset-status").textContent = `${asset.id} · ${asset.scope} · ${asset.authorization} · ${asset.identity_confidence}`;
    content.append(element("p", `Registered ${time(asset.created)} · Last verified observation ${asset.last_verified_observation == null ? "unavailable" : time(asset.last_verified_observation)}`));
    const profile = element("dl");
    for (const [field, label] of assetProfileFields) {
      const value = asset.profile[field];
      if (value == null || value.length === 0) continue;
      profile.append(element("dt", label), element("dd", Array.isArray(value) ? value.join(", ") : value));
    }
    content.append(profile, element("h3", "Observation links"));
    const links = element("ul");
    links.append(...(asset.observation_links.length ? asset.observation_links.map(assetEvidenceLink) : [element("li", "No linked observations.", "note")]));
    content.append(links, element("h3", "Revision history"));
    const history = element("ul");
    for (const revision of asset.history) {
      const item = element("li", `${time(revision.recorded_at)} · ${revision.label} · ${revision.category} · ${revision.authorization} · ${revision.reason}`);
      const details = element("details");
      details.append(element("summary", "Profile at revision"), element("pre", JSON.stringify(revision.profile, null, 2)));
      item.append(details);
      history.append(item);
    }
    content.append(history);
    if (until || !dashboardWritable) return;
    const edit = element("details");
    edit.append(element("summary", "Correct asset"));
    const fields = [assetField("label", "Name", asset.label, undefined, true),
      assetField("category", "Category", asset.category, assetCategories),
      assetField("authorization", "Authorization", asset.authorization, ["authorized", "owned", "revoked"]),
      assetField("identity_confidence", "Identity confidence", asset.identity_confidence, ["declared", "operator-confirmed"]),
      ...assetProfileFields.map(([field, label, mode]) => assetField(field, label, asset.profile[field] ?? (Array.isArray(mode) ? mode[0] : ""), mode)),
      assetField("reason", "Reason for correction", "", undefined, true)];
    edit.append(assetForm("Save correction", fields, async values => {
      const { label, category, authorization, identity_confidence, reason } = values;
      const patch = {};
      for (const [field, , mode] of assetProfileFields) {
        const value = mode === "list" ? values[field].split("\n").map(entry => entry.trim()).filter(Boolean) : values[field];
        const previous = asset.profile[field] ?? (mode === "list" ? [] : (Array.isArray(mode) ? mode[0] : ""));
        if (JSON.stringify(value) !== JSON.stringify(previous)) patch[field] = value;
      }
      await api("asset?" + params, { revision: asset.revision, label, category, authorization, identity_confidence, reason, profile: patch });
      if (assetSequence === request) inspectAsset(id);
      refresh();
    }));
    content.append(edit);
    if (asset.authorization === "revoked") return;
    const attach = element("details");
    attach.append(element("summary", "Manage observation link"),
      assetForm("Save observation link", [assetField("action", "Action", "link", ["link", "unlink"]),
        assetField("digest", "Observation SHA-256", "", undefined, true), assetField("reason", "Evidence for this association", "", undefined, true)], async values => {
        await api("asset-evidence?" + params, values);
        if (assetSequence === request) inspectAsset(id);
        refresh();
      }));
    content.append(attach);
  } catch (error) {
    if (assetSequence === request) byId("asset-status").textContent = error.message;
  }
}

byId("asset-register").addEventListener("click", () => {
  const request = ++assetSequence;
  byId("asset-title").textContent = "Register asset";
  byId("asset-status").textContent = "";
  byId("asset-content").replaceChildren(assetForm("Register", [
    assetField("id", "Stable ID", "", undefined, true), assetField("label", "Name", "", undefined, true),
    assetField("category", "Category", "computer", assetCategories), assetField("scope", "Authorized scope", "", undefined, true),
  ], async values => {
    await api("assets", values);
    if (assetSequence === request) inspectAsset(values.id);
    refresh();
  }));
  assetDialog.showModal();
});

const bluetoothPanel = createBluetoothPanel();
let bluetoothHealth;
byId("bluetooth-tools").addEventListener("toggle", () => bluetoothPanel.load(query(), bluetoothHealth));
byId("bluetooth-equipment").addEventListener("change", () => bluetoothPanel.load(query(), bluetoothHealth));
byId("bluetooth-refresh").addEventListener("click", () => bluetoothPanel.load(query(), bluetoothHealth, rows, true));

const wifiPanel = createWifiPanel();
byId("wifi-tools").addEventListener("toggle", () => wifiPanel.load(rows, query()));
byId("wifi-link").addEventListener("change", () => wifiPanel.load(rows, query()));
byId("wifi-compare").addEventListener("change", () => wifiPanel.load(rows, query()));
byId("wifi-band").addEventListener("change", () => wifiPanel.load(rows, query()));

const registryTopology = createTopologyView(byId("registry-topology"));
const routerTopology = createTopologyView(byId("router-snapshot-view"));
let registryRequest = 0;
let routerRequest = 0;
let routerRenderRequest = 0;

function topologyQuery(view) {
  const params = new URLSearchParams({ view });
  const cutoff = query().get("until");
  if (cutoff) params.set("until", cutoff);
  return params;
}

async function loadRegistryTopology() {
  const request = ++registryRequest;
  registryTopology.clear();
  if (!key || !byId("topology-tools").open) return;
  const params = topologyQuery("registry");
  const scope = byId("topology-scope").value.trim();
  if (scope) params.set("scope", scope);
  const status = element("p", "Loading topology…");
  status.setAttribute("role", "status");
  byId("registry-topology").append(status);
  try {
    const data = await api("topology?" + params);
    if (key && request === registryRequest) registryTopology.draw(data);
  } catch (error) {
    if (key && request === registryRequest) status.textContent = error.message;
  }
}

const networkConfiguration = byId("network-configuration");
const networkConfigurationData = byId("network-configuration-data");
const networkConfigurationStatus = byId("network-configuration-status");
let networkConfigurationRequest = 0;

function clearNetworkConfiguration() {
  networkConfigurationRequest++;
  networkConfigurationData.replaceChildren();
  networkConfigurationStatus.textContent = "";
}

function currentNetworkView() {
  return key && networkConfiguration.open && byId("topology-tools").open &&
    byId("source").value === "local" && !query().has("since") && !query().has("until");
}

function renderNetworkConfiguration(data) {
  const rows = element("dl");
  const add = (label, value) => rows.append(element("dt", label), element("dd", value));
  add("Default gateways", data.gateways.map(item =>
    `${item.family} ${item.address}${item.interface ? ` · ${item.interface}` : ""}`).join(", ") || "None reported");
  add("Primary DNS servers", data.dns_servers.join(", ") || "None reported");
  add("DNS search domains", data.search_domains.join(", ") || "None reported");
  for (const item of data.interfaces) {
    const addresses = item.addresses.map(address => address.address +
      (address.prefix_length === null ? "" : "/" + address.prefix_length)).join(", ");
    add(`${item.name} · ${item.link}`, addresses || "No IP address");
  }
  networkConfigurationData.prepend(rows);
}

function networkSnapshotPanel(id, title, render) {
  const details = element("details");
  details.id = id;
  const status = element("p");
  status.setAttribute("role", "status");
  const data = element("div", "", "scroll");
  details.append(element("summary", title), status, data);
  let generation = 0;
  details.addEventListener("toggle", async () => {
    const request = ++generation;
    data.replaceChildren();
    status.textContent = "";
    const current = () => details.isConnected && details.open && request === generation && currentNetworkView();
    if (!current()) return;
    status.textContent = "Reading current settings…";
    try {
      const result = await api(id);
      if (!current()) return;
      status.textContent = result.status === "ready" ? render(result, data, current) : title + " unavailable.";
    } catch (error) {
      if (current()) status.textContent = error.message;
    }
  });
  return details;
}

function appendSnapshotTable(target, labels, rows) {
  const table = element("table");
  const header = element("tr");
  for (const label of labels) {
    const cell = element("th", label);
    cell.scope = "col";
    header.append(cell);
  }
  const head = element("thead");
  const body = element("tbody");
  head.append(header);
  for (const values of rows) {
    const row = element("tr");
    for (const value of values) row.append(element("td", value));
    body.append(row);
  }
  table.append(head, body);
  target.append(table);
}

function renderNetworkRoutes(result, target) {
  if (result.routes.length === 0) {
    return result.truncated ? "No routes reported. The snapshot is incomplete." : "No routes reported.";
  }
  const rows = result.routes.map(route => {
    const destination = route.destination + (route.prefix_length === null ? "" : "/" + route.prefix_length);
    return [destination, route.gateway ?? "—", route.interface ?? "—", route.state, route.scoped ? "Interface" : "General"];
  });
  appendSnapshotTable(target, ["Destination", "Gateway", "Interface", "State", "Scope"], rows);
  return result.truncated ? "Showing a partial routing table." : "";
}

function renderDNSResolvers(result, target) {
  const scope = { default: "Default", supplemental: "Supplemental", interface: "Interface", service: "Service" };
  const rows = result.resolvers.map(resolver => [
    `${scope[resolver.scope]} #${resolver.position}${resolver.service_id === null ? "" : ` · ID ${resolver.service_id}`}`,
    resolver.domain ?? "—",
    resolver.interface ?? "—",
    [...resolver.servers, ...(resolver.multicast ? ["Multicast DNS"] : [])].join(", ") || "—",
    resolver.search_domains.join(", ") || "—",
    resolver.port ?? "—",
    resolver.order ?? "—",
  ]);
  appendSnapshotTable(target, ["Resolver", "Domain", "Interface", "Name servers", "Search domains", "Port", "Order"], rows);
  return result.truncated ? "The configuration snapshot is incomplete." : "";
}

function renderProbeControls(result, target, current, options) {
  const probe = result.probe;
  const notice = element("p");
  notice.setAttribute("role", "status");

  const actions = [];
  async function update(data, message, route = options.route) {
    if (!current() || actions.some(action => action.disabled)) return;
    for (const action of actions) action.disabled = true;
    try {
      if (data) await api(route, data);
      const next = await api(options.route);
      if (!current()) return;
      target.replaceChildren();
      options.render(next, target, current);
      target.querySelector("[role=status]").textContent = message;
    } catch (error) {
      if (current()) notice.textContent = error.message === "invalid" ? options.invalid : error.message;
    } finally {
      for (const action of actions) action.disabled = false;
    }
  }
  const lastSample = element("p", options.label + " probing is off.");
  if (probe) {
    lastSample.textContent = probe.network_enabled ? options.describe() :
      options.label + " probe paused while the Network module is off.";
  }
  if (!dashboardWritable) {
    target.append(lastSample, notice);
    if (probe) {
      target.append(element("p", options.target(probe)));
      if (result.monitor) {
        target.append(element("p", `Interruption alert · ${result.monitor.required} missed batches · ${alertPriorities[result.monitor.priority]}`));
      }
    }
    const refresh = button("Refresh result", () => update(null, "Result refreshed."));
    actions.push(refresh);
    target.append(refresh);
    return "";
  }

  const form = element("form");
  const field = (title, name, input) => {
    const label = element("label", title);
    input.name = name;
    label.append(input);
    form.append(label);
    return input;
  };
  const address = field(options.addressLabel, "address", element("input"));
  address.value = probe?.address ?? "";
  address.autocomplete = "off";
  address.required = true;
  address.maxLength = options.addressLength;
  const settings = options.settings(field);
  const authorized = field(options.authorization, "authorized", element("input"));
  authorized.type = "checkbox";
  authorized.required = true;
  const save = element("button", "Authorize " + options.label + " probe");
  save.type = "submit";
  actions.push(save);
  form.append(save);
  form.addEventListener("submit", event => {
    event.preventDefault();
    update({ address: address.value.trim(), ...settings(), authorized: authorized.checked }, options.label + " probe saved.");
  });

  if (probe) {
    const refresh = button("Refresh result", () => update(null, "Result refreshed."));
    const disable = button("Disable " + options.label + " probe", () => update({ enabled: false }, options.label + " probe disabled."));
    actions.push(refresh, disable);
    target.append(refresh, disable);
  }
  target.prepend(lastSample, form, notice);
  if (probe && options.extra) options.extra(target, actions, update);
  return "";
}

function probeResultLabel(probe, stamp, description) {
  const stale = Date.now() / 1000 - stamp > Math.max(probe.interval_s * 2, 30);
  return `${stale ? "Last recorded result" : "Latest result"} · ${description} · ${time(stamp)}`;
}

const dnsHealthStates = ["No response", "Resolved", "Name does not exist", "No address answer", "Resolver error"];

function renderDNSHealth(result, target, current) {
  const probe = result.probe;
  const status = renderProbeControls(result, target, current, {
    route: "dns-health", label: "DNS", addressLabel: "Resolver IP", addressLength: 45,
    target: ({ address, port, name, record_type }) => `Resolver ${address} · Port ${port} · ${name} ${record_type}`,
    authorization: "I am authorized to probe this resolver and name",
    invalid: "Enter a literal resolver IP, valid port, and absolute DNS name.",
    render: renderDNSHealth,
    settings(field) {
      const port = field("Port", "port", element("input"));
      port.type = "number";
      port.min = "1";
      port.max = "65535";
      port.required = true;
      port.value = probe?.port ?? 53;
      const name = field("Absolute DNS name ending in a dot", "name", element("input"));
      name.value = probe?.name ?? "";
      name.autocomplete = "off";
      name.required = true;
      name.maxLength = 254;
      const recordType = field("Record type", "record_type", element("select"));
      recordType.append(new Option("A (IPv4)", "A"), new Option("AAAA (IPv6)", "AAAA"));
      recordType.value = probe?.record_type ?? "A";
      return () => ({ port: port.valueAsNumber, name: name.value.trim(), record_type: recordType.value });
    },
    describe() {
      return probe.last_sample ? probeResultLabel(probe, probe.last_sample, dnsHealthStates[probe.last_state]) :
        "Waiting for a recorded DNS sample.";
    },
  });
  if (probe?.last_sample && probe.last_state !== 1) {
    const previous = element("p", probe.last_resolved_at ?
      `Last successful resolution · ${time(probe.last_resolved_at)}` : "No retained successful DNS result.");
    if (probe.last_resolved_digest) {
      previous.append(" ", button("Inspect successful DNS result", () => {
        if (current()) viewEvidence(probe.last_resolved_digest, true, "local");
      }));
    }
    target.append(previous);
  }
  return status;
}

function renderICMPHealth(result, target, current) {
  const probe = result.probe;
  return renderProbeControls(result, target, current, {
    route: "icmp-health", label: "ICMP", addressLabel: "Target IP", addressLength: 61,
    target: ({ address, requests }) => `Target ${address} · ${requests} requests per check`,
    authorization: "I am authorized to probe this target",
    invalid: "Enter a literal unicast IP and select 3 to 5 requests.",
    render: renderICMPHealth,
    settings(field) {
      const requests = field("Requests per check", "requests", element("select"));
      requests.append(...[3, 4, 5].map(count => new Option(count, count)));
      requests.value = probe?.requests ?? 3;
      return () => ({ requests: Number(requests.value) });
    },
    describe() {
      if (result.results.length === 0) return "Waiting for a recorded ICMP sample.";
      const reading = result.results.map(row => row.metric === "icmp_latency" ?
        `${row.value.toFixed(2)} ms average round trip` : `${row.value.toFixed(1)}% packet loss`).join(" · ");
      return probeResultLabel(probe, result.results[0].ts, reading);
    },
    extra(target, actions, update) {
      const policy = element("form");
      policy.id = "icmp-availability";
      const batches = element("select");
      batches.name = "required";
      batches.append(...Array.from({ length: 9 }, (_, index) => new Option(index + 2, index + 2)));
      batches.value = result.monitor?.required ?? 2;
      const count = element("label", "Consecutive batches with no reply");
      count.append(batches);
      const priority = element("select");
      priority.name = "priority";
      priority.append(...["Informational", "Advisory", "Elevated", "High", "Critical"].map((severity, index) => new Option(severity, index)));
      priority.value = result.monitor?.priority ?? 2;
      const rank = element("label", "Alert severity");
      rank.append(priority);
      const save = element("button", "Save interruption alert");
      save.type = "submit";
      actions.push(save);
      policy.append(count, rank, save);
      policy.addEventListener("submit", event => {
        event.preventDefault();
        update({ series: probe.series, required: Number(batches.value), priority: Number(priority.value) },
          "Interruption alert saved.", "icmp-availability");
      });
      if (result.monitor) {
        const disable = button("Disable interruption alert", () => update({ series: probe.series, enabled: false },
          "Interruption alert disabled.", "icmp-availability"));
        actions.push(disable);
        policy.append(disable);
      }
      target.append(policy);
    },
  });
}

async function loadNetworkConfiguration() {
  clearNetworkConfiguration();
  if (!currentNetworkView()) {
    if (key && networkConfiguration.open && byId("topology-tools").open) {
      networkConfigurationStatus.textContent = "Available in the current workstation view.";
    }
    return;
  }
  const request = networkConfigurationRequest;
  networkConfigurationData.append(
    networkSnapshotPanel("network-routes", "Routing table", renderNetworkRoutes),
    networkSnapshotPanel("dns-configuration", "DNS resolvers", renderDNSResolvers),
    networkSnapshotPanel("dns-health", "DNS health", renderDNSHealth),
    networkSnapshotPanel("icmp-health", "Latency and packet loss", renderICMPHealth));
  networkConfigurationStatus.textContent = "Reading local configuration…";
  try {
    const data = await api("network-configuration");
    if (request !== networkConfigurationRequest || !currentNetworkView()) return;
    if (data.status !== "ready") {
      networkConfigurationStatus.textContent = "Local configuration unavailable.";
      return;
    }
    renderNetworkConfiguration(data);
    const notes = [];
    if (data.configuration === "unavailable") notes.push("Some gateway or DNS settings are unavailable.");
    if (data.truncated) notes.push("The configuration snapshot is incomplete.");
    networkConfigurationStatus.textContent = notes.join(" ");
  } catch (error) {
    if (request === networkConfigurationRequest && currentNetworkView()) networkConfigurationStatus.textContent = error.message;
  }
}

networkConfiguration.addEventListener("toggle", loadNetworkConfiguration);
byId("network-configuration-refresh").addEventListener("click", loadNetworkConfiguration);
byId("topology-tools").addEventListener("toggle", () => {
  loadRegistryTopology();
  if (!byId("topology-tools").open) {
    networkConfiguration.open = false;
    clearNetworkConfiguration();
  }
});
byId("topology-scope-form").addEventListener("submit", event => {
  event.preventDefault();
  loadRegistryTopology();
});

async function renderRouterSnapshot() {
  const request = ++routerRenderRequest;
  routerTopology.clear();
  const selected = byId("router-snapshot");
  if (!key || !byId("router-tools").open || !selected.value) return;
  const params = topologyQuery("router");
  params.set("router", byId("router-profile").value);
  params.set("snapshot", selected.value);
  const status = byId("router-status");
  status.textContent = "Loading snapshot…";
  try {
    const data = await api("topology?" + params);
    if (key && request === routerRenderRequest) {
      routerTopology.draw(data);
      status.textContent = data.neighbor_policy === "gateway-only" ? "Gateway-only snapshot. Neighbor collection was disabled." : "";
    }
  } catch (error) {
    if (key && request === routerRenderRequest) status.textContent = error.message;
  }
}

const routerPolicyForm = byId("router-neighbor-policy-form");

function editableRouterView() {
  return dashboardWritable && !query().has("until") && ["local", "router"].includes(byId("source").value);
}

async function loadRouterSnapshots() {
  const request = ++routerRequest;
  routerRenderRequest++;
  routerTopology.clear();
  routerPolicyForm.hidden = true;
  byId("router-policy-status").textContent = "";
  if (!key || !byId("router-tools").open) return;
  const select = byId("router-profile");
  const snapshots = byId("router-snapshot");
  const selected = select.value;
  const previousSnapshot = snapshots.value;
  const cutoff = query().get("until");
  snapshots.replaceChildren();
  const status = byId("router-status");
  status.textContent = "Loading snapshots…";
  try {
    const profiles = await api("routers");
    if (!key || routerRequest !== request) return;
    select.replaceChildren(...profiles.map(profile => {
      const option = element("option", cutoff ? profile.id : `${profile.id} · ${profile.status}`);
      option.value = profile.id;
      return option;
    }));
    if (profiles.some(profile => profile.id === selected)) select.value = selected;
    const profile = profiles.find(profile => profile.id === select.value);
    if (profile?.neighbor_policy && editableRouterView()) {
      routerPolicyForm.elements.policy.value = profile.neighbor_policy;
      routerPolicyForm.querySelector("button").disabled = false;
      routerPolicyForm.hidden = false;
    }
    const history = select.value ? await api("router-history?id=" + encodeURIComponent(select.value)) : [];
    if (!key || routerRequest !== request) return;
    const visible = cutoff ? history.filter(row => row.ts <= Number(cutoff)) : history;
    snapshots.replaceChildren(...visible.map(row => {
      const option = element("option", time(row.ts) + (row.verified ? "" : " · integrity check failed"));
      option.value = row.id;
      return option;
    }));
    if (visible.some(row => String(row.id) === previousSnapshot)) snapshots.value = previousSnapshot;
    status.textContent = profiles.length ? "No retained snapshots in this view." : "No configured routers.";
    if (snapshots.value) renderRouterSnapshot();
  } catch (error) {
    if (key && routerRequest === request) status.textContent = error.message;
  }
}

routerPolicyForm.addEventListener("submit", async event => {
  event.preventDefault();
  if (routerPolicyForm.hidden || !key || !editableRouterView()) return;
  const request = routerRequest;
  const submit = routerPolicyForm.querySelector("button");
  const status = byId("router-policy-status");
  submit.disabled = true;
  status.textContent = "";
  try {
    await api("router-neighbor-policy", { id: byId("router-profile").value, policy: routerPolicyForm.elements.policy.value });
    if (request === routerRequest) status.textContent = "Neighbor policy saved.";
  } catch (error) {
    if (request === routerRequest) status.textContent = error.message;
  } finally {
    if (request === routerRequest) submit.disabled = false;
  }
});

byId("router-tools").addEventListener("toggle", loadRouterSnapshots);
byId("router-profile").addEventListener("change", loadRouterSnapshots);
byId("router-refresh").addEventListener("click", loadRouterSnapshots);
byId("router-snapshot").addEventListener("change", renderRouterSnapshot);

let archiveRequest = 0;

async function loadArchive() {
  const requested = ++archiveRequest;
  if (!key || !byId("archive-tools").open) return;
  const params = query();
  params.set("module", byId("module").value);
  params.set("tier", byId("archive-tier").value);
  const status = byId("archive-status");
  const table = byId("archive-rows");
  table.replaceChildren();
  status.textContent = "Loading archived measurements…";
  try {
    const archive = await api("rollups?" + params);
    if (archiveRequest !== requested || !key) return;
    table.replaceChildren(...archive.map(row => {
      const tr = element("tr");
      for (const cell of [time(row.bucket), names[row.module], `${row.metric} (${row.unit})`, row.samples, row.low, row.high, row.mean == null ? "—" : row.mean.toFixed(2), row.finding_count]) {
        tr.append(element("td", cell));
      }
      return tr;
    }));
    status.textContent = archive.length ? "Current archive for the selected measurement range" : "No archived measurements in this range.";
  } catch (error) {
    if (archiveRequest === requested && key) status.textContent = error.message;
  }
}

byId("archive-tools").addEventListener("toggle", loadArchive);
byId("archive-tier").addEventListener("change", loadArchive);

let reportTypes = [];
let generatedReport;
let catalogRequest;
let workflowRequest = 0;
let reportRequest = 0;

function clearReport() {
  reportRequest++;
  generatedReport = undefined;
  byId("export-report").disabled = true;
  byId("report-preview").hidden = true;
  byId("report-preview").replaceChildren();
  byId("report-status").textContent = "";
}

async function viewWorkflowResult(name, id) {
  clearReport();
  const requested = reportRequest;
  const current = () => key && byId("report-tools").open && reportRequest === requested;
  const status = byId("report-status");
  status.textContent = "Loading workflow result…";
  const path = "job-result?id=" + encodeURIComponent(id);
  try {
    const result = await api(path);
    if (!current()) return;
    showReport(result, result.schema === "overwatch.report/v1" ? path : undefined);
    status.textContent = `Viewing run ${id} of ${name}.`;
    byId("report-preview").focus();
  } catch (error) {
    if (current()) status.textContent = error.message;
  }
}

function workflowDetails(job) {
  const item = element("li");
  const details = element("details");
  details.dataset.workflow = job.name;
  const summary = element("summary", `${job.name} · ${job.enabled ? (job.last_status ?? "No runs") : "Disabled"}`);
  const configuration = element("dl");
  const permissions = {
    "private-state-read-write": "Private workstation state read and write",
    "authorized-loopback-webhook": "Authorized local webhook",
    "authorized-local-neighbor-cache": "Authorized local neighbor cache",
  };
  const fields = [
    ["Workflow type", job.kind], ["Data source", job.source],
    ...(job.report_kind ? [["Report type", job.report_kind]] : []),
    ...(job.scan_scope ? [["Authorized IPv4 prefix", job.scan_scope]] : []),
    ["Trigger", `Every ${job.every_min} minutes`],
    ["Next run", job.enabled ? time(job.next_due) : "Disabled"],
    ["Permissions", permissions[job.permission] ?? job.permission],
    ["Execution lease", `${job.lease_seconds} s`], ["Stored result limit", `${job.result_limit_bytes / 1024} KiB`],
    ...(job.max_local_snapshots == null ? [] : [["Maximum local snapshots", job.max_local_snapshots]]),
  ];
  for (const [label, value] of fields) configuration.append(element("dt", label), element("dd", String(value)));
  const status = element("p", "", "note");
  status.setAttribute("role", "status");
  const history = element("ul");
  let request = 0;
  details.addEventListener("toggle", async () => {
    const requested = ++request;
    const current = () => key && details.isConnected && details.open && byId("report-tools").open && request === requested;
    if (!current()) return;
    status.textContent = "Loading run history…";
    try {
      const runs = await api("jobs?" + new URLSearchParams({ name: job.name }));
      if (!current()) return;
      history.replaceChildren(...runs.map(run => {
        const row = element("li");
        row.dataset.runStatus = run.status;
        row.append(element("strong", `Run ${run.id} · ${run.status}`),
          element("p", `Started ${time(run.started)}${run.finished == null ? "" : ` · Finished ${time(run.finished)}`}`));
        if (run.summary) row.append(element("p", run.summary));
        if (run.status === "completed") row.append(button(`View run ${run.id}`, () => viewWorkflowResult(job.name, run.id)));
        return row;
      }));
      status.textContent = runs.length ? "" : "No retained runs.";
    } catch {
      if (!current()) return;
      history.replaceChildren();
      status.textContent = "Run history is unavailable.";
    }
  });
  details.append(summary, element("p", job.description), configuration, element("h4", "Recent runs"), status, history);
  item.append(details);
  return item;
}

async function loadJobs() {
  const requested = ++workflowRequest;
  const current = () => key && byId("report-tools").open && workflowRequest === requested;
  const container = byId("job-list");
  const status = byId("workflow-status");
  if (!current()) return;
  status.textContent = "Loading workflows…";
  try {
    const jobs = await api("jobs");
    if (!current()) return;
    const open = new Set(Array.from(container.querySelectorAll("details[open]"), details => details.dataset.workflow));
    container.replaceChildren(...jobs.map(workflowDetails));
    for (const details of container.querySelectorAll("details")) details.open = open.has(details.dataset.workflow);
    status.textContent = jobs.length ? "" : "No scheduled workflows.";
  } catch {
    if (!current()) return;
    status.textContent = "Scheduled workflows are unavailable.";
  }
}

function radioNoiseComparison(comparison, unit) {
  if (!comparison) return document.createDocumentFragment();
  if (comparison.status === "insufficient-frames") {
    return element("p", "The noise-floor comparison needs eight reference frames and three recent frames.");
  }
  if (comparison.status === "sampling-gap") {
    return element("p", `A sampling gap longer than ${comparison.max_pair_gap_seconds}s prevents a noise-floor comparison.`);
  }
  if (comparison.status !== "evaluated") return element("p", "Noise-floor comparison unavailable.");
  const labels = { higher: "Sustained higher noise floor", lower: "Sustained lower noise floor",
    "no-sustained-shift": "No sustained noise-floor shift" };
  const details = element("details");
  details.append(element("summary", labels[comparison.direction]),
    element("p", `Reference median ${comparison.reference_median.toFixed(2)} ${unit} · Recent median ${comparison.recent_median.toFixed(2)} ${unit}`));
  for (const [label, samples] of [["Reference frames", comparison.reference_frames], ["Recent frames", comparison.recent_frames]]) {
    const list = element("ul");
    for (const frame of samples) {
      list.append(element("li", `${time(frame.ts)} · ${frame.noise_floor} ${unit} · ${frame.digest}`));
    }
    details.append(element("h5", label), list);
  }
  return details;
}

function radioReportActivity(records) {
  const labels = { "synthetic-spectrum": "Synthetic spectrum", "receiver-history": "Receiver history", "receiver-snapshot": "Receiver snapshot" };
  return records.filter(row => row.observed_activity).map(row => {
    const activity = row.observed_activity;
    const section = element("section");
    section.append(element("h4", labels[row.id] ?? row.id));
    if (activity.status === "insufficient-frames") {
      section.append(element("p", "At least two retained spectrum frames are needed to compare activity."));
      return section;
    }
    if (activity.status !== "evaluated") {
      section.append(element("p", "Spectrum activity comparisons are unavailable."));
      return section;
    }
    const appearances = activity.appearances === 1 ? "appearance" : "appearances";
    const disappearances = activity.disappearances === 1 ? "disappearance" : "disappearances";
    const pairs = activity.observed_pairs === 1 ? "pair" : "pairs";
    section.append(element("p", `${activity.appearances} bin ${appearances} and ${activity.disappearances} ${disappearances} across ${activity.observed_pairs} sampled ${pairs}. Threshold ${activity.threshold} ${row.unit}.`));
    if (activity.gap_count === 1) {
      section.append(element("p", `One gap exceeded ${activity.max_pair_gap_seconds}s and was excluded.`));
    } else if (activity.gap_count > 1) {
      section.append(element("p", `${activity.gap_count} gaps exceeded ${activity.max_pair_gap_seconds}s and were excluded.`));
    }
    if (activity.repeating_bin_count) {
      const details = element("details");
      const shown = activity.repeating_bins.length;
      const limit = shown < activity.repeating_bin_count ? ` · ${shown} shown` : "";
      details.append(element("summary", `Repeated appearances in ${activity.repeating_bin_count} ${activity.repeating_bin_count === 1 ? "bin" : "bins"}${limit}`));
      const bins = element("ul");
      for (const bin of activity.repeating_bins) {
        const item = element("li", `${(bin.frequency_hz / 1000000).toFixed(6)} MHz · ${bin.appearances} observed appearances`);
        const examples = element("ul");
        for (const pair of bin.examples) {
          const witness = element("li", `${time(pair.inactive_ts)} (${pair.inactive_power} ${row.unit}) → ${time(pair.active_ts)} (${pair.active_power} ${row.unit})`);
          witness.append(element("p", `Evidence SHA-256 ${pair.inactive_digest} → ${pair.active_digest}`, "note"));
          examples.append(witness);
        }
        item.append(examples);
        bins.append(item);
      }
      details.append(bins);
      section.append(details);
    }
    section.append(radioNoiseComparison(row.noise_floor_comparison, row.unit));
    return section;
  });
}

function showReport(report, path) {
  const preview = byId("report-preview");
  preview.hidden = false;
  if (report.schema === "overwatch.report/v1") {
    const findings = element("ul");
    for (const row of report.findings) {
      const item = element("li", `${row.title} · ${row.reproduction}`);
      item.append(element("p", row.evidence_digest));
      findings.append(item);
    }
    preview.replaceChildren(element("h3", report.title), element("p", `${report.source} · ${time(report.period.since)} to ${time(report.period.until_exclusive)}`),
      element("p", report.summary), findings, ...report.collection_limits.map(item => element("p", item)));
    if (report.kind === "radio") preview.append(...radioReportActivity(report.operational_records));
  } else {
    preview.replaceChildren(element("pre", JSON.stringify(report, null, 2)));
  }
  generatedReport = path;
  const format = byId("report-format");
  const observations = format.querySelector('option[value="bundle-observations"]');
  observations.disabled = !path?.startsWith("reports?") || report.kind !== "evidence";
  if (observations.disabled && format.value === observations.value) format.value = "bundle";
  byId("export-report").disabled = !path;
  byId("report-status").textContent = "";
}

async function reportQuery(kind) {
  const params = query();
  params.delete("latest");
  params.set("kind", kind.id);
  let until = Number(params.get("until"));
  if (params.has("until")) {
    until += 1;
  } else if (params.get("source") === "synthetic") {
    const fixtureRows = await api("observations?source=synthetic&latest=1");
    until = fixtureRows.length ? Math.max(...fixtureRows.map(row => row.ts)) + 1 : Math.floor(Date.now() / 1000);
  } else {
    until = Math.floor(Date.now() / 1000);
  }
  params.set("until", String(until));
  if (!params.has("since")) params.set("since", String(Math.max(0, until - kind.seconds)));
  return "reports?" + params;
}

byId("report-tools").addEventListener("toggle", async () => {
  if (!byId("report-tools").open || !key) return;
  const requested = generation;
  try {
    if (!reportTypes.length) {
      catalogRequest ??= api("report-types");
      const types = await catalogRequest;
      if (!key || generation !== requested) return;
      reportTypes = types;
      byId("report-type").replaceChildren(...types.map(kind => {
        const option = element("option", kind.title);
        option.value = kind.id;
        return option;
      }));
    }
    await loadJobs();
  } catch (error) {
    if (generation === requested) byId("report-status").textContent = error.message;
  } finally {
    catalogRequest = undefined;
  }
});
byId("reload-jobs").addEventListener("click", loadJobs);
byId("generate-report").addEventListener("submit", async event => {
  event.preventDefault();
  const kind = reportTypes.find(type => type.id === byId("report-type").value);
  if (!kind) return;
  clearReport();
  const requested = reportRequest;
  byId("report-status").textContent = "Generating report…";
  try {
    const path = await reportQuery(kind);
    const response = await apiResponse(path);
    const snapshot = response.headers.get("X-Overwatch-Report-Snapshot");
    if (!snapshot) throw new Error("Report snapshot is unavailable.");
    const report = await response.json();
    if (reportRequest === requested && key) showReport(report, path + "&snapshot=" + encodeURIComponent(snapshot));
  } catch (error) {
    if (reportRequest === requested && key) byId("report-status").textContent = error.message;
  }
});
byId("export-report").addEventListener("click", async () => {
  const selected = generatedReport;
  if (!selected) return;
  const requested = reportRequest;
  const current = () => key && reportRequest === requested && generatedReport === selected;
  const format = byId("report-format").value;
  const extension = {json:"json",csv:"csv",markdown:"md",html:"html",bundle:"json","bundle-observations":"json",packwrite:"json"};
  const requestedFormat = format === "bundle-observations" ? "bundle&observations=1" : format;
  try {
    const response = await fetch("/api/v1/" + selected + "&format=" + requestedFormat, { headers: { "X-Overwatch-Key":key }, signal:AbortSignal.timeout(8000) });
    if (!current()) return;
    if (response.status === 412) {
      generatedReport = undefined;
      byId("export-report").disabled = true;
      byId("report-status").textContent = "Report data changed. Generate the report again before downloading.";
      return;
    }
    if (!response.ok) throw new Error(`Export failed (${response.status})`);
    const contents = await response.blob();
    if (!current()) return;
    const url = URL.createObjectURL(contents);
    const link = document.createElement("a");
    link.href = url;
    link.download = `overwatch-${format}.${extension[format]}`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (error) {
    if (current()) byId("report-status").textContent = error.message;
  }
});

const moduleSettings = [
  { label: "Intelligence", field: "intelligence", route: "module-intelligence", parameter: "mode",
    values: [["Full analysis", "full"], ["Baseline deviations", "deviation"], ["Configured rules only", "rules"]] },
  { label: "Identity collection", field: "identity_policy", route: "module-identity-policy", parameter: "policy",
    values: [["Authorized devices", "authorized"], ["Aggregate only", "aggregate-only"]] },
  { label: "Configuration history", field: "configuration_history", route: "network-configuration-history", parameter: "mode",
    values: [["Off", "off"], ["Record change categories", "on"]] },
  { label: "Log level", field: "log_level", route: "module-log", parameter: "level",
    values: [["Workstation default", ""], ["Debug", "debug"], ["Info", "info"], ["Warning", "warn"], ["Error", "error"]] },
];

function renderModuleSetting(module, setting) {
  const field = element("label", setting.label);
  const select = element("select");
  select.id = setting.field.replace("_", "-") + "-" + module.id;
  select.append(...setting.values.map(([title, value]) => new Option(title, value)));
  select.value = module[setting.field] ?? "";
  field.append(select);
  const save = button("Set " + setting.label.toLowerCase(), async () => {
    save.disabled = true;
    pendingModuleSettings++;
    moduleSettingsRevision++;
    const value = select.value || null;
    try {
      await api(setting.route, { id: module.id, [setting.parameter]: value });
      module[setting.field] = value;
    } catch (error) {
      select.value = module[setting.field] ?? "";
      showError(error.message);
      return;
    } finally {
      pendingModuleSettings--;
      moduleSettingsRevision++;
      save.disabled = false;
    }
    refresh();
  });
  return [field, save];
}

function renderAdapterLimits(module) {
  const limits = module.adapter_poll_limits;
  const details = element("details", "", "adapter-limits");
  const form = element("form", "", "inline");
  form.id = "adapter-limits-" + module.id;
  details.open = Boolean(byId(form.id)?.closest("details")?.open);
  const fields = [
    ["Time limit (ms)", "timeout_ms", limits.min_timeout_ms, limits.max_timeout_ms, limits.default_timeout_ms ?? limits.max_timeout_ms, module.poll_timeout_ms],
    ["Output limit (bytes)", "output_bytes", limits.min_output_bytes, limits.max_output_bytes, limits.max_output_bytes, module.poll_output_bytes],
  ];
  for (const [title, name, min, max, defaultValue, value] of fields) {
    const label = element("label", title);
    const input = element("input");
    input.type = "number";
    input.name = name;
    input.min = min;
    input.max = max;
    input.placeholder = String(defaultValue);
    input.value = value ?? "";
    label.append(input);
    form.append(label);
  }
  const submit = element("button", "Save poll limits", "secondary");
  submit.type = "submit";
  form.append(submit);
  const status = element("p");
  status.setAttribute("role", "status");
  form.append(status);
  form.addEventListener("submit", async event => {
    event.preventDefault();
    const values = { id: module.id };
    for (const [, name] of fields) {
      const value = form.elements[name].value;
      values[name] = value === "" ? null : Number(value);
    }
    submit.disabled = true;
    status.textContent = "";
    try {
      await api("module-poll-limits", values);
      status.textContent = "Poll limits saved.";
    } catch (error) {
      status.textContent = error.message;
    } finally {
      submit.disabled = false;
    }
  });
  details.append(element("summary", "Adapter poll limits"), form);
  return details;
}

function renderInterfaceSelection(module) {
  const details = element("details", "", "adapter-limits");
  const form = element("form", "", "inline");
  form.id = "adapter-interface-" + module.id;
  const label = element("label", "Interface");
  const select = element("select");
  select.name = "interface";
  let configured = module.adapter_interface;
  select.append(new Option(module.id === "wifi" ? "Default Wi-Fi interface" : "All active interfaces", ""));
  if (configured) select.append(new Option(configured, configured));
  select.value = configured ?? "";
  label.append(select);
  const save = element("button", "Save interface", "secondary");
  save.type = "submit";
  const status = element("p");
  status.setAttribute("role", "status");
  form.append(label, save, status);
  details.append(element("summary", "Collection interface"), form);
  details.addEventListener("toggle", async () => {
    if (!details.open || !key) return;
    status.textContent = "Discovering interfaces…";
    save.disabled = true;
    try {
      const result = await api("module-interfaces?id=" + module.id);
      const value = select.value;
      const names = new Set(result.interfaces);
      if (configured) names.add(configured);
      select.replaceChildren(select.options[0], ...[...names].map(name => new Option(name, name)));
      select.value = names.has(value) ? value : "";
      status.textContent = result.status === "ready" ?
        (result.interfaces.length ? "" : "No interfaces were discovered.") : result.status;
    } catch (error) {
      status.textContent = error.message;
    } finally {
      save.disabled = false;
    }
  });
  form.addEventListener("submit", async event => {
    event.preventDefault();
    const selection = select.value || null;
    save.disabled = true;
    status.textContent = "";
    try {
      await api("module-interface", { id: module.id, interface: selection });
      configured = selection;
      status.textContent = "Interface saved.";
    } catch (error) {
      status.textContent = error.message;
    } finally {
      save.disabled = false;
    }
  });
  details.open = Boolean(byId(form.id)?.closest("details")?.open);
  return details;
}

function renderModule(module) {
  const container = element("div", "", "row");
  const label = element("div");
  const title = element("strong", names[module.id]);
  title.id = "module-title-" + module.id;
  container.setAttribute("role", "group");
  container.setAttribute("aria-labelledby", title.id);
  label.append(title, element("p", module.id === "radio" ? "Synthetic replay available" : module.health));
  container.append(label);
  if (!dashboardWritable) {
    if (module.id !== "radio") {
      const interfaceLabel = module.id === "network" ? ` · ${module.adapter_interface ?? "All active interfaces"}` : "";
      label.append(element("p", `${module.enabled ? "Enabled" : "Disabled"} · ${module.interval_s}s interval${interfaceLabel}`));
    }
    return container;
  }
  if (byId("source").value === "local" && !byId("until").value) {
    for (const setting of moduleSettings) {
      if (!Object.hasOwn(module, setting.field) || (setting.field !== "log_level" && module[setting.field] === null)) continue;
      container.append(...renderModuleSetting(module, setting));
    }
  }
  if (module.id === "radio") return container;
  const input = element("input");
  input.type = "number";
  input.min = "15";
  input.max = "3600";
  input.value = module.interval_s;
  input.id = "interval-" + module.id;
  const interval = element("label", "Interval (s)");
  interval.htmlFor = input.id;
  interval.append(input);
  const toggle = button(module.enabled ? "Disable" : "Enable", async () => {
    if (!input.reportValidity()) return;
    try {
      await api("modules", { id: module.id, enabled: Number(!module.enabled), interval_s: Number(input.value) });
      container.remove();
      refresh();
    } catch (error) { showError(error.message); }
  });
  const save = button("Set interval", async () => {
    if (!input.reportValidity()) return;
    try {
      await api("modules", { id: module.id, enabled: module.enabled, interval_s: Number(input.value) });
      container.remove();
      refresh();
    } catch (error) { showError(error.message); }
  });
  container.append(interval, save, toggle);
  if (module.adapter_poll_limits && byId("source").value === "local" && !byId("until").value) {
    container.append(renderAdapterLimits(module));
    if (["wifi", "network"].includes(module.id) && Object.hasOwn(module, "adapter_interface")) {
      container.append(renderInterfaceSelection(module));
    }
  }
  return container;
}

const observationPanel = byId("observation-settings");
const observationForm = byId("observation-policy-form");
const observationModule = byId("observation-policy-module");
const observationOptions = byId("observation-policy-options");
const observationStatus = byId("observation-policy-status");
let observationPolicies = [];
let observationPolicyRequest = 0;

function clearObservationPolicy() {
  observationPolicyRequest++;
  observationPolicies = [];
  observationStatus.textContent = "";
  observationForm.hidden = true;
  observationPanel.open = false;
  observationModule.replaceChildren();
  observationOptions.replaceChildren();
}

function fillObservationPolicy() {
  const policy = observationPolicies.find(item => item.id === observationModule.value);
  if (!policy) return;
  const selected = new Set(policy.metrics ?? policy.supported);
  observationOptions.replaceChildren(...policy.supported.map(metric => {
    const label = element("label");
    const toggle = element("input");
    toggle.type = "checkbox";
    toggle.value = metric;
    toggle.checked = selected.has(metric);
    toggle.disabled = !dashboardWritable;
    label.append(toggle, " ", metric);
    return label;
  }));
  observationStatus.textContent = policy.metrics === null ? "Using all supported types." : "Using a custom selection.";
  observationForm.hidden = false;
}

observationPanel.addEventListener("toggle", async () => {
  if (!observationPanel.open || observationPanel.hidden || !key) return;
  const request = ++observationPolicyRequest;
  observationForm.hidden = true;
  observationStatus.textContent = "Loading observation settings…";
  try {
    const policies = await api("module-observations");
    if (request !== observationPolicyRequest || !observationPanel.open) return;
    const previous = observationModule.value;
    observationPolicies = policies;
    observationModule.replaceChildren(...policies.map(row => new Option(names[row.id] || row.id, row.id)));
    if (policies.some(row => row.id === previous)) observationModule.value = previous;
    fillObservationPolicy();
  } catch (error) {
    if (request === observationPolicyRequest) observationStatus.textContent = error.message;
  }
});
observationModule.addEventListener("change", fillObservationPolicy);
observationForm.addEventListener("submit", async event => {
  event.preventDefault();
  if (!key || observationPanel.hidden || observationForm.hidden) return;
  const id = observationModule.value;
  const request = observationPolicyRequest;
  const metrics = event.submitter?.value === "all" ? null : Array.from(observationOptions.querySelectorAll("input:checked"), input => input.value);
  const controls = observationForm.querySelectorAll("button");
  controls.forEach(control => { control.disabled = true; });
  try {
    await api("module-observations", { id, metrics });
    if (request !== observationPolicyRequest) return;
    observationPolicies = observationPolicies.map(row => row.id === id ? { ...row, metrics } : row);
    if (observationModule.value === id) {
      fillObservationPolicy();
      observationStatus.textContent = "Observation settings saved.";
    }
  } catch (error) {
    if (request === observationPolicyRequest) observationStatus.textContent = error.message;
  } finally {
    controls.forEach(control => { control.disabled = false; });
  }
});

const retentionPanel = byId("retention-settings");
const retentionForm = byId("retention-form");
const retentionModule = byId("retention-module");
const retentionStatus = byId("retention-status");
const retentionEffective = byId("retention-effective");
const retentionFields = ["raw_days", "raw_rows", "hourly_days", "daily_days"];
let retentionPolicies = [];
let retentionWorkstation;
let retentionRequest = 0;

function clearRetentionSettings() {
  retentionRequest++;
  retentionPolicies = [];
  retentionWorkstation = undefined;
  retentionStatus.textContent = "";
  retentionEffective.textContent = "";
  retentionForm.hidden = true;
  retentionForm.reset();
  retentionModule.replaceChildren();
  retentionPanel.open = false;
}

function showEffectiveRetention() {
  const limits = retentionPolicies.find(row => row.id === retentionModule.value)?.effective;
  if (!limits || !retentionWorkstation) {
    retentionEffective.textContent = "Effective workstation limits are unavailable.";
    return;
  }
  const count = value => value.toLocaleString();
  const days = value => `${value} ${value === 1 ? "day" : "days"}`;
  const archive = value => value === 0 ? "off" : days(value);
  const moduleCap = limits.module_raw_rows === null ? "" : ` · Up to ${count(limits.module_raw_rows)} rows for this module`;
  retentionEffective.textContent = `Raw history · ${days(limits.raw_days)} from ingestion${moduleCap} · Workstation window of ${count(retentionWorkstation.raw_sequence_span)} sequences · Hourly archive ${archive(limits.hourly_days)} · Daily archive ${archive(limits.daily_days)}`;
}

function fillRetentionFields() {
  const policy = retentionPolicies.find(item => item.id === retentionModule.value);
  if (!policy) return;
  for (const field of retentionFields) {
    const input = retentionForm.elements[field];
    input.value = policy[field] ?? "";
    input.readOnly = !dashboardWritable;
  }
  showEffectiveRetention();
  retentionForm.hidden = false;
}

retentionPanel.addEventListener("toggle", async () => {
  if (!retentionPanel.open || retentionPanel.hidden || !key) return;
  const request = ++retentionRequest;
  retentionStatus.textContent = "Loading retention settings…";
  retentionEffective.textContent = "";
  retentionForm.hidden = true;
  try {
    const { workstation, modules: policies } = await api("module-retention?effective=1");
    if (request !== retentionRequest || !retentionPanel.open) return;
    const previous = retentionModule.value;
    retentionPolicies = policies;
    retentionWorkstation = workstation;
    retentionModule.replaceChildren(...policies.map(row => new Option(names[row.id] || row.id, row.id)));
    if (policies.some(row => row.id === previous)) retentionModule.value = previous;
    fillRetentionFields();
    retentionStatus.textContent = policies.length ? "" : "No modules available.";
  } catch (error) {
    if (request === retentionRequest) retentionStatus.textContent = error.message;
  }
});

retentionModule.addEventListener("change", () => {
  fillRetentionFields();
  retentionStatus.textContent = "";
});

retentionForm.addEventListener("submit", async event => {
  event.preventDefault();
  if (!key || retentionPanel.hidden || retentionForm.hidden) return;
  const request = retentionRequest;
  const policy = { id: retentionModule.value };
  for (const field of retentionFields) {
    const value = retentionForm.elements[field].value;
    policy[field] = value === "" ? null : Number(value);
  }
  const submit = event.submitter;
  let saved = false;
  try {
    if (submit) submit.disabled = true;
    await api("module-retention", policy);
    if (request !== retentionRequest) return;
    saved = true;
    retentionPolicies = retentionPolicies.map(row => row.id === policy.id ? policy : row);
    showEffectiveRetention();
    const refresh = await api("module-retention?effective=1");
    if (request !== retentionRequest) return;
    retentionPolicies = refresh.modules;
    retentionWorkstation = refresh.workstation;
    showEffectiveRetention();
    if (retentionModule.value === policy.id) retentionStatus.textContent = "Retention saved.";
  } catch (error) {
    if (request === retentionRequest && retentionModule.value === policy.id) {
      retentionStatus.textContent = saved ? "Retention saved. Reopen this panel to refresh the effective limits." : error.message;
    }
  } finally {
    if (submit) submit.disabled = false;
  }
});

const findingAssessments = {
  "threshold-rule-v1": {
    severity: "Set by the threshold rule's configured priority.",
    confidence: "The measurement crossed a configured bound. The detector establishes a crossing and leaves the cause open.",
  },
  "availability-v1": {
    severity: "Set by the availability rule's configured priority.",
    confidence: "The recorded observations met the availability rule. Independent evidence is needed to establish the cause.",
  },
  "rolling-sample-deviation-v1": {
    severity: "The baseline detector assigns advisory severity to a statistical deviation.",
    confidence: "The measurement departed from the retained baseline. The detector leaves the cause open.",
  },
};

function renderFindingAssessment(finding, evidence) {
  const description = findingAssessments[finding.method];
  const fields = [
    ["Recorded observation", `${names[finding.module]} · ${finding.metric} · ${time(finding.ts)}`],
    ["Source", `${sourceNames[finding.source]} · ${finding.sensor} / ${finding.subject}`],
  ];
  if (finding.measurement) {
    fields.push(["Measurement", `${finding.measurement.value} ${finding.measurement.unit} · ${finding.measurement.quality} quality`]);
  }
  fields.push(
    ["Operational severity", finding.severity, description?.severity],
    ["Analytical confidence", finding.confidence, finding.confidence === "limited" ? description?.confidence : undefined],
  );
  if (evidence?.verify) fields.push(["Suggested next check", evidence.verify]);
  const assessment = byId("review-assessment");
  assessment.replaceChildren();
  for (const [label, value, reason] of fields) {
    const detail = element("dd", value);
    if (reason) detail.append(element("p", reason));
    assessment.append(element("dt", label), detail);
  }
}

let findingReviewRequest = 0;

function renderFinding(finding, view) {
  const requestedView = generation;
  const params = new URLSearchParams(view);
  params.set("id", String(finding.id));
  async function loadFinding() {
    const [detail] = await api("findings?" + params);
    if (!detail || detail.digest !== finding.digest) throw new Error("Finding is no longer available in this view.");
    return { detail, evidence: JSON.parse(detail.evidence) };
  }

  const node = element("div", "", "row");
  const description = element("div");
  description.append(element("strong", finding.title),
    element("p", `${names[finding.module]} · ${finding.severity} severity · ${finding.state} · ${finding.confidence} confidence`));
  if (finding.method === "threshold-rule-v1") {
    description.append(element("p", "Configured threshold"));
  } else if (finding.method === "availability-v1" && Number.isInteger(finding.sample_count)) {
    description.append(element("p", `${finding.sample_count} availability sample${finding.sample_count === 1 ? "" : "s"}`));
  } else if (Number.isInteger(finding.sample_count) && Number.isInteger(finding.related_deviation_count)) {
    description.append(element("p", `${finding.sample_count} baseline readings · ${finding.related_deviation_count} related deviations`));
  }
  if (view.has("until") && finding.later_review) {
    description.append(element("p", "Review activity after the playback cutoff"));
  }
  const actions = element("div", "", "inline");
  const findingContext = `${finding.title}, ${finding.subject}, ${time(finding.ts)}`;
  const observation = button("Observation", () => viewEvidence(finding.digest));
  observation.setAttribute("aria-label", `Observation for ${findingContext}`);
  actions.append(observation);
  const details = element("details");
  const status = element("p", "", "note");
  const summary = element("summary", "Analysis");
  summary.setAttribute("aria-label", `Analysis for ${findingContext}`);
  status.setAttribute("role", "status");
  details.append(summary, status);
  let analysisPending = false;
  details.addEventListener("toggle", async () => {
    if (!details.open || analysisPending || !status.isConnected || generation !== requestedView) return;
    analysisPending = true;
    status.textContent = "Loading analysis…";
    try {
      const { evidence } = await loadFinding();
      if (!details.isConnected || generation !== requestedView) return;
      status.replaceWith(element("pre", JSON.stringify(evidence, null, 2)));
      if (finding.method === "availability-v1") {
        const samples = element("div", "", "inline");
        for (const [index, digest] of evidence.evidence_digests.entries()) {
          samples.append(button(`Inspect sample ${index + 1}`, () => viewEvidence(digest)));
        }
        details.append(samples);
      }
    } catch (error) {
      if (details.isConnected && generation === requestedView) status.textContent = error.message;
    } finally {
      analysisPending = false;
    }
  });
  description.append(details);
  const review = button("Review", async event => {
    if (generation !== requestedView) return;
    const request = ++findingReviewRequest;
    const action = event.currentTarget;
    action.disabled = true;
    try {
      const { detail, evidence } = await loadFinding();
      if (generation === requestedView && request === findingReviewRequest) await openReview(detail, evidence);
    } catch (error) {
      if (generation === requestedView && request === findingReviewRequest) showError(error.message);
    } finally {
      action.disabled = false;
    }
  });
  review.setAttribute("aria-label", `Review ${findingContext}`);
  actions.append(review);
  node.append(description, actions);
  return node;
}

async function reviewHistory(context) {
  const entries = await api("finding-reviews?" + context.params);
  if (activeReview !== context) return;
  list(byId("review-entries"), entries, entry => {
    const item = element("li", `${time(entry.recorded_at)} · ${entry.action} · ${entry.value}`);
    if (entry.action === "link" && entry.evidence_available) {
      item.append(" ", button("Inspect", () => viewEvidence(entry.value)));
    } else if (entry.action === "link") {
      item.append(" · Observation unavailable at this time");
    }
    return item;
  }, "No review activity in this view.");
}

function reviewFields() {
  const action = byId("review-action").value;
  const value = byId("review-value");
  const label = byId("review-value-label");
  byId("review-state").hidden = action !== "state";
  document.querySelector('label[for="review-state"]').hidden = action !== "state";
  value.hidden = action === "state";
  value.required = action !== "state";
  label.hidden = action === "state";
  label.textContent = action === "link" ? "Observation SHA-256 digest" : "Analyst note";
  value.maxLength = action === "link" ? 64 : 500;
  value.value = "";
}

let editableHypothesis;
const findingVisuals = createFindingVisuals({ time, inspect: viewEvidence });

function clearHypotheses() {
  findingVisuals.clearCorrelation();
  byId("finding-registry-relationships").hidden = true;
  editableHypothesis = undefined;
  byId("finding-hypotheses").open = false;
  for (const id of ["hypothesis-list", "hypothesis-status", "registry-relationships-list", "registry-relationships-status"]) byId(id).replaceChildren();
  byId("new-hypothesis").hidden = true;
  byId("hypothesis-form").reset();
  byId("hypothesis-form").hidden = true;
}

function editHypothesis(revision) {
  editableHypothesis = revision?.id ?? 0;
  const form = byId("hypothesis-form");
  form.reset();
  byId("hypothesis-name").readOnly = !!revision;
  if (revision) {
    for (const key of ["name", "statement", "missing", "validation", "resolution"]) {
      byId("hypothesis-" + key).value = revision[key];
    }
    for (const key of ["supporting", "contradicting"]) {
      byId("hypothesis-" + key).value = revision[key].filter(ref => ref.available).map(ref => ref.digest).join("\n");
    }
  }
  form.hidden = false;
  byId(revision ? "hypothesis-statement" : "hypothesis-name").focus();
}

function describeHypothesis(revision) {
  const panel = element("div");
  panel.append(element("p", revision.statement));
  panel.append(element("p", `${revision.origin} · ${revision.resolution} · ${revision.confidence} · ${time(revision.recorded_at)}`));
  for (const [label, key] of [["Supporting evidence", "supporting"], ["Contradictory evidence", "contradicting"]]) {
    const evidence = element("div", "", "inline");
    evidence.append(element("span", label));
    for (const reference of revision[key]) {
      evidence.append(reference.available ?
        button(`Inspect ${reference.digest.slice(0, 8)}`, () => viewEvidence(reference.digest, true)) : element("span", `${reference.digest.slice(0, 8)} unavailable`));
    }
    if (!revision[key].length) evidence.append(element("span", "None"));
    panel.append(evidence);
  }
  panel.append(element("p", `Missing information — ${revision.missing}`),
    element("p", `Validation — ${revision.validation}`));
  return panel;
}

async function reviewHypotheses(context) {
  const result = await api("hypotheses?" + context.params);
  if (activeReview !== context) return;
  const historical = context.params.has("until");
  const correlation = result.correlation;
  const links = correlation?.links ?? [];
  const counterevidence = correlation?.contradictions ?? [];
  const registry = result.registry_relationships;
  byId("finding-registry-relationships").hidden = !registry;
  if (registry) {
    const limited = registry.more_candidates ? " · Additional candidates were omitted" : "";
    byId("registry-relationships-status").textContent = `${registry.label} · ${registry.window_seconds}s lookback · Registry as of ${time(registry.as_of)}${limited}`;
    list(byId("registry-relationships-list"), registry.matches, match => {
      const relationship = match.relationship === "same-asset" ? "Same asset" :
        match.relationship === "direct-dependency" ? "Direct upstream dependency" : `Shared upstream · ${match.upstream}`;
      const result = element("li", `${match.label} · ${relationship} · ${names[match.module]} ${match.metric} · ${match.lag_seconds}s earlier `);
      const inspect = button("Inspect evidence", () => viewEvidence(match.digest, true, context.params.get("source")));
      inspect.setAttribute("aria-label", `Inspect ${match.label} ${match.metric} at ${time(match.ts)}`);
      result.append(inspect);
      return result;
    }, "No retained findings match the authorized registry relationships in this window.");
  }
  findingVisuals.setCorrelation(correlation, historical);
  byId("hypothesis-status").textContent = links.length || counterevidence.length ?
    `Related events within ${correlation.window_seconds}s. Shared timing can support several explanations.` : "No relationships were recorded by the detector.";
  list(byId("hypothesis-list"), result.hypotheses, hypothesis => {
    const block = element("section", "", "row");
    const contents = element("div");
    contents.append(element("h3", hypothesis.name), describeHypothesis(hypothesis.current));
    if (hypothesis.revisions.length > 1) {
      const history = element("details");
      history.append(element("summary", "Earlier revisions"), ...hypothesis.revisions.slice(0, -1).map(describeHypothesis));
      contents.append(history);
    }
    block.append(contents);
    if (dashboardWritable && !historical) block.append(button("Revise", () => editHypothesis(hypothesis.current)));
    return block;
  }, "No hypotheses for this finding.");
  byId("new-hypothesis").hidden = historical || !dashboardWritable;
}

byId("finding-hypotheses").addEventListener("toggle", async () => {
  const context = activeReview;
  if (!context || !byId("finding-hypotheses").open) return;
  try {
    await reviewHypotheses(context);
  } catch (error) {
    if (activeReview === context) byId("hypothesis-status").textContent = error.message;
  }
});

byId("new-hypothesis").addEventListener("click", () => editHypothesis());
byId("hypothesis-form").addEventListener("submit", async event => {
  event.preventDefault();
  const context = activeReview;
  if (!context || context.params.has("until") || editableHypothesis === undefined) return;
  const data = { revision: editableHypothesis };
  for (const key of ["name", "statement", "missing", "validation", "resolution"]) {
    data[key] = byId("hypothesis-" + key).value.trim();
  }
  for (const key of ["supporting", "contradicting"]) {
    data[key] = byId("hypothesis-" + key).value.trim().split(/\s+/).filter(Boolean);
  }
  const submit = event.submitter;
  if (submit) submit.disabled = true;
  try {
    await api("hypotheses?" + context.params, data);
    if (activeReview !== context) return;
    editableHypothesis = undefined;
    byId("hypothesis-form").hidden = true;
    await reviewHypotheses(context);
    byId("hypothesis-status").textContent = "Hypothesis revision saved.";
  } catch (error) {
    if (activeReview === context) byId("hypothesis-status").textContent = error.message;
  } finally {
    if (submit) submit.disabled = false;
  }
});

async function openReview(finding, evidence) {
  const params = query();
  params.set("id", String(finding.id));
  const context = { id: finding.id, params };
  activeReview = context;
  clearHypotheses();
  byId("review-title").textContent = finding.title;
  renderFindingAssessment(finding, evidence);
  const inspect = byId("review-observation");
  inspect.onclick = () => viewEvidence(finding.digest, false, finding.source);
  byId("review-status").textContent = `Disposition: ${finding.state}`;
  byId("review-entries").replaceChildren();
  byId("replay-output").hidden = true;
  byId("replay-output").replaceChildren();
  byId("replay-status").replaceChildren();
  findingVisuals.clearBaseline();
  byId("add-review").hidden = params.has("until");
  byId("add-review").reset();
  byId("review-state").value = finding.state;
  reviewFields();
  byId("review").showModal();
  try {
    await reviewHistory(context);
  } catch (error) {
    if (activeReview === context) byId("review-status").textContent = error.message;
  }
}

byId("review-action").addEventListener("change", reviewFields);
byId("review").addEventListener("close", () => {
  if (byId("review").open) return;
  activeReview = undefined;
  findingVisuals.clearBaseline();
  findingVisuals.clearCorrelation();
});
byId("add-review").addEventListener("submit", async event => {
  event.preventDefault();
  const context = activeReview;
  if (!context || context.params.has("until")) return;
  const action = byId("review-action").value;
  const value = action === "state" ? byId("review-state").value : byId("review-value").value.trim();
  const submit = event.submitter;
  try {
    if (submit) submit.disabled = true;
    await api("finding-reviews?" + context.params, { id: context.id, action, value });
    if (activeReview !== context) return;
    byId("review-status").textContent = action === "state" ? `Disposition: ${value}` : "Review entry saved";
    byId("review-value").value = "";
    await reviewHistory(context);
    refresh();
  } catch (error) {
    if (activeReview === context) byId("review-status").textContent = error.message;
  } finally {
    if (submit) submit.disabled = false;
  }
});
byId("replay-finding").addEventListener("click", async () => {
  const context = activeReview;
  if (!context) return;
  const target = byId("replay-output");
  const status = byId("replay-status");
  try {
    status.textContent = "Reproducing analysis…";
    target.hidden = true;
    findingVisuals.clearBaseline();
    const params = new URLSearchParams(context.params);
    params.set("samples", "1");
    const { samples, ...summary } = await api("finding-replay?" + params);
    if (activeReview === context) {
      const outcome = {
        reproduced: "Analysis reproduced",
        "analysis-mismatch": "Recomputed analysis differs",
        "baseline-unavailable": "Baseline measurements unavailable",
        "evidence-unavailable": "Supporting evidence unavailable",
        "evidence-mismatch": "Evidence failed verification",
        "unsupported-method": "Replay method unsupported",
      }[summary.status] ?? "Reproduction unavailable";
      status.textContent = `${outcome} · Evidence completeness: ${summary.evidence_completeness ?? "unverified"} · Measurement quality: ${summary.measurement_quality ?? "unverified"}`;
      target.textContent = JSON.stringify(summary, null, 2);
      target.hidden = false;
      findingVisuals.setBaseline(samples, summary.recomputed, params.has("until"));
    }
  } catch (error) {
    if (activeReview === context) status.textContent = error.message;
  }
});

const alertPriorities = ["Informational", "Advisory", "Elevated", "High", "Critical"];

function renderAlert(alert) {
  const node = element("div", "", "row");
  const description = element("div");
  description.append(element("strong", `${names[alert.module]} · ${alert.metric}`),
    element("p", `${alert.subject} · ${alertPriorities[alert.priority]} · ${alert.state} · ${alert.count} deviation${alert.count === 1 ? "" : "s"}`));
  const actions = element("div", "", "inline");
  actions.append(button("Observation", () => viewEvidence(alert.digest)));
  if (dashboardWritable && alert.state !== "resolved") {
    for (const state of ["acknowledged", "resolved"].filter(item => item !== alert.state)) {
      actions.append(button(state === "resolved" ? "Resolve" : "Acknowledge", async () => {
        try {
          await api("alerts?" + new URLSearchParams({ source: byId("source").value }), { id: alert.id, state });
          node.remove();
          refresh();
        } catch (error) { showError(error.message); }
      }));
    }
  }
  node.append(description, actions);
  return node;
}

function renderAlertHistory(event) {
  const node = element("div", "", "row");
  const status = event.reason ? event.reason.replaceAll("-", " ") : "available in app";
  node.append(element("strong", `${names[event.module]} · ${event.event}`),
    element("span", `${time(event.recorded_at)} · ${alertPriorities[event.priority]} · ${status}`));
  if (event.webhook_status) {
    const attempts = event.webhook_attempts;
    const count = attempts ? ` · ${attempts} ${attempts === 1 ? "attempt" : "attempts"}` : "";
    node.append(element("span", `Webhook ${event.webhook_status}${count}`));
  }
  if (event.finding_id != null) node.append(element("span", `Finding ${event.finding_id}`));
  return node;
}

const alertFilters = byId("alert-filters");
const alertHistoryFilters = byId("alert-history-filters");
for (const form of [alertFilters, alertHistoryFilters]) {
  form.addEventListener("change", refresh);
  form.addEventListener("submit", event => event.preventDefault());
}

function alertQuery(view, module, filters) {
  const params = new URLSearchParams(view);
  if (module) params.set("module", module);
  for (const [field, value] of new FormData(filters)) {
    if (value && value !== "0") params.set(field, value);
  }
  return params;
}

function alertFilterStatus(id, filtered, count) {
  const status = byId(id);
  status.hidden = !filtered;
  const message = filtered ? (count === 250 ? "Showing the 250 most recent matches." :
    `${count} matching ${count === 1 ? "entry" : "entries"}.`) : "";
  if (status.textContent !== message) status.textContent = message;
}

byId("alert-history").addEventListener("toggle", () => {
  if (byId("alert-history").open) {
    refresh();
  } else {
    byId("alert-history-list").replaceChildren();
    alertFilterStatus("alert-history-filter-status", false, 0);
  }
});

const webhookPanel = byId("alert-webhook-settings");
const webhookForm = byId("alert-webhook-form");
const webhookStatus = byId("alert-webhook-status");
const webhookEnable = webhookForm.querySelector('button[value="enable"]');
const webhookDisable = webhookForm.querySelector('button[value="disable"]');
let webhookRequest = 0;

function currentWebhookView() {
  const view = query();
  return !!key && dashboardWritable && view.get("source") === "local" && !view.has("since") && !view.has("until");
}

function clearWebhookSettings() {
  webhookRequest++;
  webhookPanel.open = false;
  webhookStatus.textContent = "";
  webhookForm.reset();
  webhookForm.hidden = true;
  webhookEnable.disabled = false;
  webhookDisable.disabled = true;
}

function showWebhookSettings(settings) {
  webhookForm.reset();
  if (settings.enabled) {
    for (const name of ["port", "path", "source", "min_rank"]) webhookForm.elements[name].value = settings[name];
  }
  webhookEnable.textContent = settings.enabled ? "Save webhook" : "Enable webhook";
  webhookEnable.disabled = false;
  webhookDisable.disabled = !settings.enabled;
  webhookStatus.textContent = settings.enabled ? "Webhook enabled." : "Webhook disabled.";
  webhookForm.hidden = false;
}

webhookPanel.addEventListener("toggle", async () => {
  if (!webhookPanel.open) {
    clearWebhookSettings();
    return;
  }
  if (!currentWebhookView()) return;
  const request = ++webhookRequest;
  webhookStatus.textContent = "Loading webhook settings…";
  try {
    const settings = await api("alert-webhook");
    if (request === webhookRequest && webhookPanel.open && currentWebhookView()) showWebhookSettings(settings);
  } catch (error) {
    if (request === webhookRequest) webhookStatus.textContent = error.message;
  }
});

webhookForm.addEventListener("submit", async event => {
  event.preventDefault();
  if (!currentWebhookView() || !webhookPanel.open || webhookForm.hidden || webhookEnable.disabled) return;
  const enabled = event.submitter?.value !== "disable";
  const request = ++webhookRequest;
  const fields = webhookForm.elements;
  const payload = enabled ? { enabled, port: fields.port.valueAsNumber,
    path: fields.path.value, source: fields.source.value, min_rank: Number(fields.min_rank.value) } : { enabled };
  const couldDisable = !webhookDisable.disabled;
  webhookEnable.disabled = webhookDisable.disabled = true;
  try {
    await api("alert-webhook", payload);
    if (request === webhookRequest && webhookPanel.open && currentWebhookView()) showWebhookSettings(payload);
  } catch (error) {
    if (request === webhookRequest) {
      webhookStatus.textContent = error.message;
      webhookEnable.disabled = false;
      webhookDisable.disabled = !couldDisable;
    }
  }
});

function seriesKey(row) {
  return `${names[row.module]} · ${row.sensor} · ${row.subject} · ${row.metric} (${row.unit})`;
}

let baselineRequest = 0;
let baselineContext;

async function loadBaseline() {
  if (!key || !byId("baseline-tools").open) return;
  const request = ++baselineRequest;
  baselineContext = undefined;
  byId("baseline-form").hidden = true;
  byId("baseline-comparison").replaceChildren();
  const state = byId("baseline-status");
  const readings = rows.filter(row => seriesKey(row) === byId("series").value);
  const row = readings[0];
  if (!row || historyCategoricalMetrics.has(row.metric)) {
    state.textContent = "Select a numeric measurement series with retained readings.";
    return;
  }
  const params = new URLSearchParams({ source: row.source, module: row.module, sensor: row.sensor, subject: row.subject, metric: row.metric });
  const lookup = new URLSearchParams(params);
  const cutoff = query().get("until");
  if (cutoff) lookup.set("until", cutoff);
  if (row.source === "synthetic") {
    const latest = Math.max(...readings.map(reading => reading.ts)) + 1;
    lookup.set("at", String(Math.min(latest, Number(cutoff || Infinity))));
  }
  state.textContent = "Loading baseline…";
  try {
    const result = await api("baseline?" + lookup);
    if (request !== baselineRequest) return;
    const summarize = (label, policy) => {
      const name = policy.id ? `Version ${policy.id} · ${policy.action}` : "Default rolling policy";
      const samples = `${policy.sample_count} samples · minimum ${policy.minimum} · ${policy.window_hours}h · ${policy.calendar}`;
      const stats = policy.statistics;
      const estimate = stats?.status === "mixed-units" ? "Statistics unavailable for mixed units" :
        policy.mean === null ? "Insufficient data" : `Mean ${policy.mean.toFixed(2)} ${stats?.unit ?? row.unit}`;
      const item = element("li", `${label} · ${name} · ${estimate} · ${samples}`);
      if (stats?.status === "ready") {
        const details = element("details");
        details.append(element("summary", `${label} baseline statistics`));
        const fields = element("dl");
        const format = value => `${value.toFixed(2)} ${stats.unit}`;
        const trend = stats.trend_per_hour === null ? "Requires three distinct sample times" : `${format(stats.trend_per_hour)}/h`;
        for (const [title, value] of [
          ["Median", format(stats.median)], ["10th to 90th percentile", `${stats.p10.toFixed(2)} to ${format(stats.p90)}`],
          ["Median absolute deviation", format(stats.mad)], ["Sample standard deviation", format(stats.standard_deviation)],
          ["Median trend", trend], ["Sample times", `${time(stats.first_ts)} to ${time(stats.last_ts)}`],
        ]) fields.append(element("dt", title), element("dd", value));
        const inspect = button("Inspect latest baseline sample", () => viewEvidence(stats.sample_digests[0], true, row.source));
        details.append(fields, inspect);
        item.append(details);
      }
      return item;
    };
    byId("baseline-comparison").append(summarize("Current", result.current));
    if (result.previous) byId("baseline-comparison").append(summarize("Previous", result.previous));
    state.textContent = `${seriesKey(row)} · comparison at ${time(result.at)}`;
    if (!cutoff) {
      baselineContext = { params, version: result.current.id };
      byId("baseline-hours").value = result.current.window_hours;
      byId("baseline-minimum").value = result.current.minimum;
      byId("baseline-calendar").value = result.current.calendar;
      byId("baseline-form").hidden = false;
    }
  } catch (error) {
    if (request === baselineRequest) state.textContent = error.message;
  }
}

byId("baseline-tools").addEventListener("toggle", loadBaseline);
byId("baseline-refresh").addEventListener("click", loadBaseline);
byId("baseline-form").addEventListener("submit", async event => {
  event.preventDefault();
  const context = baselineContext;
  if (!context) return;
  const data = { action: event.submitter.value, version: context.version };
  if (data.action === "approve") {
    data.hours = byId("baseline-hours").valueAsNumber;
    data.minimum = byId("baseline-minimum").valueAsNumber;
    data.calendar = byId("baseline-calendar").value;
  }
  baselineContext = undefined;
  try {
    await api("baseline?" + context.params, data);
    if (key) {
      loadBaseline();
      refresh();
    }
  } catch (error) {
    if (!baselineContext && key) {
      byId("baseline-status").textContent = error.message;
      byId("baseline-form").hidden = true;
    }
  }
});

const historyChart = createMeasurementHistory({ seriesKey, time, inspect: viewEvidence });

const activityView = createActivityView({ names, time, inspect: viewEvidence, inspectAsset });
const availabilityMatrix = createAvailabilityMatrix({ api, time, inspect: viewEvidence });
byId("availability-matrix").addEventListener("toggle", () => {
  if (key && byId("availability-matrix").open) availabilityMatrix.load(query(), byId("module").value);
  else availabilityMatrix.clear();
});

const diagnosticsPanel = createDiagnosticsPanel(api);
const eventFeed = createEventFeed(refresh, diagnosticsPanel.connection);
byId("operational-diagnostics").addEventListener("toggle", () => {
  if (byId("operational-diagnostics").open) diagnosticsPanel.load(query(), byId("module").value, true);
});

const dashboardLayout = createDashboardLayout({ api, isUnlocked: () => Boolean(key), onChange: refresh });

byId("skip-to-filters").addEventListener("click", event => {
  event.preventDefault();
  byId("view-filters").focus();
});

byId("dashboard-navigation").addEventListener("submit", event => {
  event.preventDefault();
  const destination = byId("dashboard-destination").value;
  dashboardLayout.jump(destination);
  const source = byId("source");
  const module = byId("module");
  const before = [source.value, module.value];
  if (destination === "radio-replay") {
    source.value = "synthetic";
    module.value = "radio";
  } else if (destination === "bluetooth-tools") {
    source.value = "local";
    module.value = "bluetooth";
  } else if (destination === "wifi-tools") {
    if (source.value === "router") source.value = "local";
    module.value = "wifi";
  } else if (destination === "topology-tools") {
    source.value = "local";
    module.value = "network";
  } else if (destination === "asset-panel") {
    source.value = "local";
  } else if (destination === "sensor-panel") {
    source.value = "sensor";
  }
  if (before[0] !== source.value || before[1] !== module.value || activeRefresh) {
    if (before[0] !== source.value || before[1] !== module.value) redraw();
    else refreshRequested = true;
  } else {
    dashboardLayout.completeJump();
  }
});

function followLiveEvents() {
  const context = query();
  if (!key || document.hidden || context.has("until")) {
    eventFeed.stop();
  } else if (!initialView) {
    eventFeed.follow(key, context.get("source"));
  }
}

const receiverDiscovery = byId("radio-receiver-discovery");
const receiverCheck = byId("radio-check-receivers");
const receiverResult = byId("radio-receiver-result");
const stopRadioMonitor = byId("radio-stop-monitor");
const stopRadioResult = byId("radio-stop-result");
const clearRadioHistory = byId("radio-clear-history");
const radioClearDialog = byId("radio-clear-dialog");
const radioClearResult = byId("radio-clear-result");
const receiverPreviewControls = byId("radio-preview-controls");
const receiverPreviewForm = byId("radio-preview-form");
const receiverPreviewSubmit = receiverPreviewForm.querySelector('button[type="submit"]');
const receiverPreviewClear = byId("radio-preview-clear");
const receiverPreviewStatus = byId("radio-preview-status");
const receiverRecordControls = byId("radio-record-controls");
const receiverRecordForm = byId("radio-record-form");
const receiverRecordSubmit = receiverRecordForm.querySelector('button[type="submit"]');
const receiverRecordResult = byId("radio-record-result");
let receiverPreviewEnabled;
let receiverRecordingEnabled;
let recordStartPending = false;
let receiverPreview;
let radioHistorySelection;
let confirmedRadioHistory;

clearRadioHistory.addEventListener("click", () => {
  if (!radioHistorySelection || clearRadioHistory.disabled) return;
  confirmedRadioHistory = radioHistorySelection;
  const count = confirmedRadioHistory.retained_frames;
  byId("radio-clear-description").textContent =
    `Permanently delete ${count} retained ${count === 1 ? "frame" : "frames"} from this workstation’s recording history?`;
  radioClearDialog.showModal();
});

radioClearDialog.querySelector("form").addEventListener("submit", async event => {
  if (event.submitter?.value !== "delete") return;
  event.preventDefault();
  const selection = confirmedRadioHistory;
  confirmedRadioHistory = undefined;
  radioClearDialog.close();
  if (!selection) return;
  const requestedView = generation;
  if (document.activeElement === clearRadioHistory) byId("radio-monitor-status").focus();
  clearRadioHistory.disabled = true;
  radioClearResult.hidden = false;
  radioClearResult.textContent = "Deleting retained spectrum history…";
  try {
    await api("radio/history/clear?" + query(), selection);
    if (requestedView !== generation) return;
    radioHistorySelection = undefined;
    clearRadioHistory.hidden = true;
    radioClearResult.textContent = "Retained spectrum history deleted.";
  } catch (error) {
    if (requestedView !== generation) return;
    const messages = {
      "receiver-recording-active": "Stop the spectrum recording before deleting its history.",
      "receiver-history-changed": "The retained frames changed. Review the latest history and confirm again.",
      "receiver-history-unavailable": "Receiver history is unavailable.",
    };
    radioClearResult.textContent = messages[error.message] ?? error.message;
  } finally {
    if (requestedView === generation) {
      clearRadioHistory.disabled = false;
      refresh();
    }
  }
});

function receiverSelection() {
  const { elements } = receiverPreviewForm;
  return {
    device: elements.device.valueAsNumber,
    low_hz: elements.low_hz.valueAsNumber,
    high_hz: elements.high_hz.valueAsNumber,
    max_bin_hz: elements.max_bin_hz.valueAsNumber,
    gain: elements.gain.value,
  };
}

receiverRecordForm.addEventListener("submit", async event => {
  event.preventDefault();
  if (receiverRecordControls.hidden || receiverRecordSubmit.disabled || !receiverPreviewForm.reportValidity()) return;
  const selection = receiverSelection();
  if (selection.gain === "auto") {
    receiverRecordResult.textContent = "Enter a fixed tuner gain to start a recording.";
    receiverPreviewForm.elements.gain.focus();
    return;
  }
  const requestedView = generation;
  recordStartPending = receiverRecordSubmit.disabled = true;
  receiverRecordResult.textContent = "Starting spectrum recording…";
  try {
    await api("radio/monitor/start?" + query(), {
      ...selection,
      interval_seconds: receiverRecordForm.elements.interval_seconds.valueAsNumber,
      frames: receiverRecordForm.elements.frames.valueAsNumber,
    });
    if (requestedView !== generation) return;
    receiverRecordResult.textContent = "Spectrum recording started.";
  } catch (error) {
    if (requestedView !== generation) return;
    const messages = {
      "receiver-recording-active": "A spectrum recording is already active.",
      "receiver-recording-disabled": "Dashboard recording is disabled on this workstation.",
      "invalid-radio-recording": "Choose an interval of 10–120 seconds and record 2–60 frames.",
      "invalid-receiver-selection": "Check the receiver index, frequency range and maximum bin width.",
      "invalid-receiver-gain": "Enter a fixed tuner gain from 0 to 49.6 dB.",
      "receiver-history-unavailable": "Receiver history is unavailable.",
      "receiver-recording-unavailable": "The recording worker could not start.",
    };
    receiverRecordResult.textContent = messages[error.message] ?? error.message;
  } finally {
    if (requestedView === generation) {
      recordStartPending = false;
      refresh();
    }
  }
});

receiverPreviewForm.addEventListener("submit", async event => {
  event.preventDefault();
  if (receiverPreviewControls.hidden || receiverPreviewSubmit.disabled) return;
  const requestedView = generation;
  receiverPreviewSubmit.disabled = receiverPreviewClear.disabled = true;
  receiverPreviewStatus.textContent = "Measuring receiver power…";
  try {
    const filters = query();
    const { ticket } = await api("radio/preview?" + filters, receiverSelection());
    filters.set("ticket", ticket);
    const deadline = performance.now() + 15000;
    let capture;
    while (requestedView === generation && performance.now() < deadline) {
      const response = await apiResponse("radio/preview?" + filters);
      if (response.status !== 202) {
        capture = await response.json();
        break;
      }
      await new Promise(resolve => setTimeout(resolve, 250));
    }
    if (requestedView !== generation) return;
    if (!capture) throw new Error("receiver-preview-expired");
    receiverPreview = capture;
    receiverPreviewClear.hidden = false;
    receiverPreviewStatus.textContent = "Temporary spectrum ready.";
    refresh();
  } catch (error) {
    if (requestedView !== generation) return;
    const messages = {
      "receiver-busy": "Another receiver capture or monitor is active.",
      "receiver-preview-disabled": "Receiver preview is disabled on this workstation.",
      "receiver-preview-expired": "The receiver preview expired. Measure again to get a new frame.",
      "invalid-receiver-selection": "Choose a span of 100 kHz to 2.8 MHz with a maximum bin width that yields 2 to 256 bins.",
      "invalid-receiver-gain": "Choose auto gain or enter 0 to 49.6 dB.",
      "receiver-capture-failed": "Capture failed. Check the configured driver, receiver index, and permissions.",
      "invalid-receiver-output": "The receiver returned an invalid power frame.",
    };
    receiverPreviewStatus.textContent = messages[error.message] ?? error.message;
  } finally {
    if (requestedView === generation) receiverPreviewSubmit.disabled = receiverPreviewClear.disabled = false;
  }
});

receiverPreviewClear.addEventListener("click", () => {
  receiverPreview = undefined;
  receiverPreviewStatus.textContent = "Preview discarded.";
  receiverPreviewSubmit.focus();
  receiverPreviewClear.hidden = true;
  refresh();
});


stopRadioMonitor.addEventListener("click", async () => {
  const requestedView = generation;
  if (document.activeElement === stopRadioMonitor) byId("radio-monitor-status").focus();
  stopRadioMonitor.disabled = true;
  stopRadioResult.hidden = false;
  stopRadioResult.textContent = "Requesting stop…";
  try {
    const { status } = await api("radio/monitor?" + query(), { action: "stop" });
    if (requestedView !== generation) return;
    stopRadioResult.textContent = status === "stopping" ? "Stop requested." : "Monitor already stopped.";
    stopRadioMonitor.hidden = true;
    stopRadioMonitor.disabled = false;
    refresh();
  } catch (error) {
    if (requestedView !== generation) return;
    stopRadioResult.textContent = error.message;
    stopRadioMonitor.disabled = false;
  }
});

receiverCheck.addEventListener("click", async () => {
  const requestedView = generation;
  receiverCheck.disabled = true;
  receiverResult.textContent = "Checking USB receivers…";
  try {
    const data = await api("radio/receivers?" + query());
    if (requestedView !== generation) return;
    if (["adapter-unavailable", "usb-query-unavailable"].includes(data.status)) {
      receiverResult.textContent = "USB receiver discovery is unavailable on this workstation.";
    } else if (data.rtl_candidates || data.airspy_candidates) {
      receiverResult.textContent = `USB candidates · RTL-SDR: ${data.rtl_candidates} · Airspy: ${data.airspy_candidates}. ` +
        "Supported ranges and calibration require receiver qualification.";
    } else {
      receiverResult.textContent = "No supported receiver USB identifiers were found.";
    }
  } catch (error) {
    if (requestedView === generation) receiverResult.textContent = error.message;
  } finally {
    if (requestedView === generation) receiverCheck.disabled = false;
  }
});

const timelineFilterForm = byId("timeline-filter-form");
const timelineFilterStatus = byId("timeline-filter-status");
let timelineFilters = new URLSearchParams();
let activeTimelineRead;
let timelineRequestKey;

timelineFilterForm.addEventListener("submit", event => {
  event.preventDefault();
  timelineFilters = new URLSearchParams();
  for (const [field, value] of new FormData(timelineFilterForm)) {
    if (value) timelineFilters.set(field, field === "digest" ? value.toLowerCase() : value);
  }
  invalidateTimeline();
  refresh();
});

timelineFilterForm.addEventListener("reset", () => {
  timelineFilters = new URLSearchParams();
  invalidateTimeline();
  refresh();
});

function invalidateTimeline() {
  activeTimelineRead?.abort();
  timelineRequestKey = undefined;
  timelineFilterStatus.hidden = true;
  timelineFilterStatus.textContent = "";
  byId("timeline").replaceChildren();
}

function renderTimeline(events, source, emptyMessage) {
  const container = byId("timeline");
  if (container.contains(document.activeElement)) return;
  list(container, events, event => {
    const node = element("div", "", "row");
    const prefix = "network-configuration-change:";
    const label = event.detail.startsWith(prefix)
      ? "Network configuration changed · " + event.detail.slice(prefix.length).replaceAll("primary-dns", "primary DNS").replaceAll("-", " ").replaceAll(",", ", ")
      : `${event.subject} · ${event.kind} · ${event.detail}`;
    const recordedAt = time(event.ts);
    node.append(element("span", recordedAt), element("span", label));
    if (event.digest) {
      const inspect = button("Inspect evidence", () => viewEvidence(event.digest, true, source));
      inspect.setAttribute("aria-label", `Inspect evidence for ${event.kind} on ${event.subject} at ${recordedAt}`);
      node.append(inspect);
    }
    return node;
  }, emptyMessage);
}

async function loadTimeline(events, filters, module) {
  activeTimelineRead?.abort();
  const source = filters.get("source");
  if (!timelineFilters.size) {
    timelineFilterStatus.hidden = true;
    renderTimeline(events, source, "No recorded events in this range.");
    return;
  }
  const request = new URLSearchParams(filters);
  request.set("module", module);
  for (const [field, value] of timelineFilters) request.set(field, value);
  const controller = new AbortController();
  activeTimelineRead = controller;
  timelineFilterStatus.hidden = false;
  const requestKey = request.toString();
  if (timelineRequestKey !== requestKey) timelineFilterStatus.textContent = "Loading filtered events…";
  timelineRequestKey = requestKey;
  try {
    const matches = await api("timeline?" + requestKey, undefined, controller.signal);
    if (controller.signal.aborted) return;
    const message = matches.length === 250 ? "Showing the latest 250 matching events." :
      `${matches.length} matching ${matches.length === 1 ? "event" : "events"}.`;
    if (timelineFilterStatus.textContent !== message) timelineFilterStatus.textContent = message;
    renderTimeline(matches, source, "No events match these filters.");
  } catch (error) {
    if (controller.signal.aborted) return;
    timelineFilterStatus.textContent = error.message;
  } finally {
    if (activeTimelineRead === controller) activeTimelineRead = undefined;
  }
}

async function refresh() {
  if (!key) return;
  if (activeRefresh) {
    refreshRequested = true;
    return;
  }
  const controller = new AbortController();
  activeRefresh = controller;
  const read = path => api(path, undefined, controller.signal);
  const requestGeneration = generation;
  const moduleReadRevision = moduleSettingsRevision;
  try {
    const params = query();
    const module = byId("module").value;
    const source = params.get("source");
    const historical = params.has("until");
    refreshSensors(source === "sensor" && !historical);
    availabilityMatrix.load(params, module);
    const findingView = new URLSearchParams(params);
    findingView.set("module", module);
    const currentAlerts = alertQuery(params, module, alertFilters);
    const alertHistory = alertQuery(params, module, alertHistoryFilters);
    const readAlertHistory = byId("alert-history").open;
    const [readings, findings, modules, assets, alerts, events, alertEvents] = await Promise.all([
      read("observations?" + params + "&module=" + module),
      read("findings?" + findingView + "&summary=1"),
      read("modules"),
      params.get("source") === "local" ? read("assets?" + params) : [],
      historical ? [] : read("alerts?" + currentAlerts),
      read("timeline?" + params + "&module=" + module),
      readAlertHistory ? read("alert-history?" + alertHistory) : [],
    ]);
    if (generation !== requestGeneration) return;
    rows = readings;
    activityView.update(params, module, readings, events, assets);
    bluetoothHealth = modules.find(module => module.id === "bluetooth");
    bluetoothPanel.load(params, bluetoothHealth, readings);
    wifiPanel.load(rows, params, events);
    for (const id of ["alert-summary","alert-panel","module-panel"]) byId(id).hidden = historical;
    webhookPanel.hidden = !currentWebhookView();
    retentionPanel.hidden = observationPanel.hidden = historical || source !== "local";
    byId("asset-panel").hidden = source !== "local";
    byId("asset-register").hidden = historical;
    let receiverStatus = "";
    let receiverRecording = false;
    let clearableHistory;
    receiverDiscovery.hidden = source !== "local" || module !== "radio" || historical || params.has("since");
    receiverPreviewControls.hidden = receiverDiscovery.hidden || !receiverPreviewEnabled || !dashboardWritable;
    receiverRecordControls.hidden = receiverPreviewControls.hidden || !receiverRecordingEnabled;
    if (source === "synthetic" && module === "radio") {
      const scenario = radioScenario || await read("radio/replay");
      if (generation !== requestGeneration) return;
      radioScenario = scenario;
      radioReplay.show(scenario, Number(params.get("since") || 0), Number(params.get("until") || Infinity));
    } else if (source === "local" && module === "radio") {
      const optionalRadio = path => read(path).catch(error => {
        if (["receiver-capture-unavailable", "Request failed (404)"].includes(error.message)) return null;
        throw error;
      });
      const current = !historical && !params.has("since");
      const [history, shot, monitor, previewCapability, recordingCapability] = await Promise.all([
        optionalRadio("radio/history?" + params),
        current ? optionalRadio("radio/capture") : null,
        current ? read("radio/status").catch(error => {
          if (["receiver-history-unavailable", "Request failed (404)"].includes(error.message)) return null;
          throw error;
        }) : null,
        current && dashboardWritable && receiverPreviewEnabled === undefined
          ? read("radio/preview?" + params).catch(() => null) : null,
        current && dashboardWritable && receiverRecordingEnabled === undefined
          ? read("radio/monitor?" + params).catch(() => null) : null,
      ]);
      if (generation !== requestGeneration) return;
      if (previewCapability) receiverPreviewEnabled = previewCapability.enabled === true;
      if (recordingCapability) receiverRecordingEnabled = recordingCapability.enabled === true;
      receiverPreviewControls.hidden = !current || !dashboardWritable || !receiverPreviewEnabled;
      receiverRecordControls.hidden = receiverPreviewControls.hidden || !receiverRecordingEnabled;
      receiverRecordSubmit.disabled = recordStartPending || !["idle", "expired"].includes(monitor?.status);
      if (current) {
        receiverRecording = monitor?.status === "recording";
        const labels = { idle: "Monitor idle", recording: "Recording spectrum", stopping: "Monitor stopping",
          expired: "Monitor lease expired" };
        receiverStatus = monitor ? `${labels[monitor.status]} · ${monitor.retained_frames} retained frames` :
          "Monitor status unavailable";
        if (monitor?.latest_frame_at !== null && monitor?.latest_frame_at !== undefined) {
          receiverStatus += ` · Latest frame ${time(monitor.latest_frame_at)}`;
        }
        if (monitor?.last_exit) {
          const outcomes = { stopped: "Stopped cleanly", completed: "Requested frames recorded", "receiver-capture-failed": "Capture failed",
            "receiver-busy": "Another receiver capture is active",
            "invalid-receiver-output": "Invalid receiver output", "invalid-receiver-selection": "Invalid receiver selection",
            "invalid-receiver-gain": "Invalid tuner gain", "receiver-clock-or-grid-changed": "Receiver clock or frequency grid changed",
            "storage-error": "Storage error" };
          receiverStatus += ` · Last session: ${outcomes[monitor.last_exit.code] ?? "Unknown receiver error"} at ${time(monitor.last_exit.finished_at)}`;
        }
      }
      const snapshots = history?.captures ?? [];
      const latest = snapshots.at(-1);
      if (current && dashboardWritable && latest && ["idle", "expired"].includes(monitor?.status) &&
          snapshots.length === monitor.retained_frames) {
        clearableHistory = { latest_digest: latest.sha256, retained_frames: snapshots.length };
      }
      const preview = current ? receiverPreview : undefined;
      const single = preview ?? (shot && (!latest || JSON.parse(shot.capture_json).captured_at > JSON.parse(latest.capture_json).captured_at) ? shot : null);
      const captures = single ? [single] : snapshots;
      const digest = single?.sha256 ?? history?.sha256;
      const temporary = !!preview;
      if (captures.length) {
        if (receiverScenario?.capture_sha256 !== digest || receiverScenario.temporary !== temporary) {
          const samples = captures.map(capture => JSON.parse(capture.capture_json));
          receiverScenario = { source: "local", recorded: !single, temporary, capture_sha256: digest,
            start_mhz: samples[0].frame.start_hz / 1e6, step_mhz: samples[0].frame.step_hz / 1e6,
            frames: samples.map(sample => ({
              ts: sample.captured_at, bins: sample.frame.bins,
              request: {
                lowHz: sample.requested_low_hz, highHz: sample.requested_high_hz,
                maxBinHz: sample.requested_max_bin_hz, gain: sample.requested_gain,
                actualBinHz: sample.frame.step_hz,
              },
            })) };
        }
        radioReplay.show(receiverScenario, 0, Infinity);
      } else {
        radioReplay.hide();
      }
    } else {
      radioReplay.hide();
    }
    radioReplay.monitorStatus(receiverStatus);
    stopRadioMonitor.hidden = !dashboardWritable || !receiverRecording;
    radioHistorySelection = clearableHistory;
    clearRadioHistory.hidden = !clearableHistory;
    const moveFocus = byId("workspace").hidden &&
      (document.activeElement === document.body || byId("unlock").contains(document.activeElement));
    byId("workspace").hidden = false;
    byId("unlock").hidden = true;
    byId("lock").hidden = false;
    if (byId("connection").textContent !== "Connected") byId("connection").textContent = "Connected";
    if (moveFocus) byId("dashboard-destination").focus();
    byId("source-status").textContent = source === "synthetic" ? "Synthetic replay" : params.has("until") ? "Historical playback" : source === "sensor" ? "Enrolled sensors" : source === "router" ? "Router telemetry" : "Local measurements";
    byId("observation-count").textContent = readings.length;
    diagnosticsPanel.load(params, module);
    if (currentAlerts.toString() === alertQuery(params, module, alertFilters).toString()) {
      byId("alert-count").textContent = alerts.filter(alert => alert.state !== "resolved").length;
      if (!byId("alerts").contains(document.activeElement) || initialView) {
        list(byId("alerts"), alerts, renderAlert, "No alerts in this view.");
      }
      alertFilterStatus("alert-filter-status", currentAlerts.has("min_priority") || currentAlerts.has("state"), alerts.length);
    }
    if (readAlertHistory && byId("alert-history").open && alertHistory.toString() === alertQuery(params, module, alertHistoryFilters).toString()) {
      list(byId("alert-history-list"), alertEvents, renderAlertHistory, "No alert events in this view.");
      alertFilterStatus("alert-history-filter-status", alertHistory.has("min_priority") || alertHistory.has("event"), alertEvents.length);
    }
    byId("freshness").textContent = readings.length ? time(Math.max(...readings.map(row => row.ts))) : "No observations";
    if (pendingModuleSettings === 0 && moduleReadRevision === moduleSettingsRevision &&
        (!byId("modules").contains(document.activeElement) || initialView)) {
      list(byId("modules"), modules, renderModule, "No modules");
    }
    if (!byId("findings").contains(document.activeElement) || initialView) {
      list(byId("findings"), findings.toReversed(), finding => renderFinding(finding, findingView), "No findings in this view.");
    }
    if (!byId("assets").contains(document.activeElement) || initialView) {
      list(byId("assets"), assets, renderAsset, "No registered assets in this view.");
    }
    loadTimeline(events, params, module);
    const observed = byId("observations");
    if (!observed.contains(document.activeElement) || initialView) {
      observed.replaceChildren(...readings.toReversed().slice(0, 250).map(row => {
        const tr = element("tr");
        const recordedAt = time(row.ts);
        tr.append(...[recordedAt, names[row.module], row.subject, row.metric, `${row.value} ${row.unit}`, row.quality].map(text => element("td", text)));
        const cell = element("td");
        const action = button("Inspect", () => viewEvidence(row.digest));
        action.setAttribute("aria-label", `Inspect ${row.metric} for ${row.subject}, ${recordedAt}`);
        cell.append(action);
        tr.append(cell);
        return tr;
      }));
    }
    const series = byId("series");
    const previous = series.value;
    series.replaceChildren(...Array.from(new Set(rows.map(seriesKey))).map(label => element("option", label)));
    if (Array.from(series.options).some(option => option.value === previous)) series.value = previous;
    historyChart.update(rows, series.value, params);
    if (initialView || previous !== series.value) loadBaseline();
    showError();
    initialView = false;
    dashboardLayout.completeJump();
    followLiveEvents();
  } catch (error) {
    if (generation === requestGeneration) {
      if (byId("workspace").hidden) {
        key = "";
        if (document.activeElement === document.body || byId("unlock").contains(document.activeElement)) byId("key").focus();
      }
      showError(error.message);
      activityView.clear("Observation activity is unavailable.");
      historyChart.clear("Measurement history is unavailable.");
      byId("connection").textContent = "Connection unavailable";
    }
  } finally {
    controller.abort();
    activeRefresh = undefined;
    if (refreshRequested) {
      refreshRequested = false;
      refresh();
    }
  }
}

function invalidateView() {
  generation++;
  invalidateTimeline();
  receiverDiscovery.hidden = true;
  receiverResult.textContent = "";
  receiverCheck.disabled = false;
  receiverPreview = receiverPreviewEnabled = undefined;
  receiverRecordingEnabled = undefined;
  recordStartPending = false;
  receiverRecordControls.hidden = receiverRecordSubmit.disabled = true;
  receiverRecordForm.reset();
  receiverRecordResult.textContent = "";
  receiverPreviewControls.open = false;
  receiverPreviewControls.hidden = receiverPreviewClear.hidden = true;
  receiverPreviewSubmit.disabled = receiverPreviewClear.disabled = false;
  receiverPreviewForm.reset();
  receiverPreviewStatus.textContent = "";
  if (receiverScenario?.temporary) {
    receiverScenario = undefined;
    radioReplay.hide(true);
  }
  stopRadioMonitor.hidden = stopRadioResult.hidden = true;
  stopRadioMonitor.disabled = false;
  stopRadioResult.textContent = "";
  radioHistorySelection = confirmedRadioHistory = undefined;
  if (radioClearDialog.open) radioClearDialog.close();
  clearRadioHistory.hidden = radioClearResult.hidden = true;
  clearRadioHistory.disabled = false;
  radioClearResult.textContent = "";
  activeRefresh?.abort();
  activeSensorRefresh?.abort();
  activeSensorRefresh = undefined;
}

byId("unlock").addEventListener("submit", event => {
  event.preventDefault();
  invalidateView();
  key = byId("key").value.trim();
  byId("key").value = "";
  initialView = true;
  dashboardLayout.load();
  refresh();
});
byId("lock").addEventListener("click", () => {
  key = "";
  timelineFilterForm.reset();
  alertFilters.reset();
  alertHistoryFilters.reset();
  byId("alert-history").open = false;
  byId("alert-history-list").replaceChildren();
  alertFilterStatus("alert-filter-status", false, 0);
  alertFilterStatus("alert-history-filter-status", false, 0);
  byId("timeline-filters").open = false;
  dashboardLayout.reset();
  diagnosticsPanel.reset();
  clearRetentionSettings();
  clearObservationPolicy();
  clearWebhookSettings();
  activityView.clear();
  byId("activity-view").open = false;
  availabilityMatrix.clear();
  byId("availability-matrix").open = false;
  byId("operational-diagnostics").open = false;
  eventFeed.stop();
  invalidateView();
  refreshSensors(false);
  rows = [];
  wifiPanel.clear();
  byId("wifi-tools").open = false;
  bluetoothPanel.clear();
  byId("bluetooth-tools").open = false;
  clearReport();
  workflowRequest++;
  byId("workflow-status").textContent = "";
  byId("job-list").replaceChildren();
  byId("report-tools").open = false;
  byId("archive-tools").open = false;
  baselineRequest++;
  baselineContext = undefined;
  byId("baseline-tools").open = false;
  byId("baseline-comparison").replaceChildren();
  byId("baseline-status").textContent = "";
  byId("baseline-form").hidden = true;
  archiveRequest++;
  registryRequest++;
  routerRequest++;
  routerRenderRequest++;
  registryTopology.clear();
  routerTopology.clear();
  byId("topology-tools").open = false;
  networkConfiguration.open = false;
  clearNetworkConfiguration();
  byId("topology-scope-form").reset();
  byId("router-tools").open = false;
  routerPolicyForm.hidden = true;
  byId("router-policy-status").textContent = "";
  for (const id of ["router-profile","router-snapshot","router-snapshot-view","router-status"]) byId(id).replaceChildren();
  byId("archive-rows").replaceChildren();
  byId("archive-status").textContent = "";
  receiverScenario = undefined;
  radioReplay.hide(true);
  byId("workspace").hidden = true;
  byId("unlock").hidden = false;
  byId("lock").hidden = true;
  byId("connection").textContent = "Locked";
  byId("evidence").close();
  byId("review").close();
  clearAsset();
  activeReview = undefined;
  clearHypotheses();
  findingVisuals.clearBaseline();
  byId("review-assessment").replaceChildren();
  byId("review-observation").onclick = null;
  byId("review-entries").replaceChildren();
  byId("replay-output").replaceChildren();
  byId("replay-status").replaceChildren();
  byId("evidence-integrity").replaceChildren();
  byId("evidence-summary").replaceChildren();
  byId("evidence-json").open = false;
  byId("evidence-body").replaceChildren();
  byId("evidence-asset").replaceChildren();
  byId("evidence-asset").hidden = true;
  for (const id of ["assets", "observations", "findings", "series", "modules", "alerts", "timeline"]) byId(id).replaceChildren();
  historyChart.clear();
  showError();
  byId("key").focus();
});
function redraw() {
  invalidateView();
  if (!currentWebhookView()) clearWebhookSettings();
  clearRetentionSettings();
  clearObservationPolicy();
  activityView.clear("Loading observation activity…");
  historyChart.clear("Loading measurement history…");
  availabilityMatrix.clear();
  clearAsset();
  eventFeed.stopIfSourceChanged(byId("until").value ? undefined : byId("source").value);
  wifiPanel.clear();
  bluetoothPanel.clear();
  baselineRequest++;
  baselineContext = undefined;
  byId("baseline-form").hidden = true;
  networkConfiguration.open = false;
  clearNetworkConfiguration();
  loadRouterSnapshots();
  loadArchive();
  clearReport();
  initialView = true;
  refresh();
}
for (const id of ["source", "module", "since", "until"]) byId(id).addEventListener("change", redraw);
byId("until").addEventListener("change", loadRegistryTopology);
byId("series").addEventListener("change", () => { historyChart.update(rows, byId("series").value, query()); loadBaseline(); });
byId("return-live").addEventListener("click", () => { byId("until").value = ""; byId("since").value = ""; redraw(); loadRegistryTopology(); });
document.addEventListener("visibilitychange", followLiveEvents);
// Recheck health deadlines and retain a fallback when event delivery is unavailable.
setInterval(() => { if (!document.hidden && !query().has("until")) refresh(); }, 30000);
