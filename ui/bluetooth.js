"use strict";

const bluetoothStatus = new Map([
  ["ready", "Adapter ready"],
  ["bluetooth-unavailable-or-permission-required", "Bluetooth unavailable or permission required"],
  ["adapter-unavailable", "Bluetooth adapter unavailable"],
  ["stale", "Collection overdue"],
]);

const bluetoothConnectionLabels = {
  "peripheral-not-known": "CoreBluetooth does not recognize this registered identifier.",
  connected: "CoreBluetooth reports connected.",
  connecting: "CoreBluetooth reports connecting.",
  disconnected: "CoreBluetooth reports disconnected.",
  disconnecting: "CoreBluetooth reports disconnecting.",
  unknown: "CoreBluetooth connection state is unknown.",
  "identity-paused": "Registered equipment checks are paused by the Bluetooth identity policy.",
  "bluetooth-powered-off": "Bluetooth is powered off.",
  "bluetooth-permission-required": "Bluetooth permission is required.",
  "bluetooth-unsupported": "Connection checks are unavailable on this platform.",
  "bluetooth-controller-resetting": "The Bluetooth controller is resetting.",
  "bluetooth-initialization-timeout": "Bluetooth did not become ready before the deadline.",
};

const bluetoothSignalLabels = {
  "collection-disabled": "Bluetooth collection is disabled.",
  "signal-disabled": "Bluetooth signal measurements are disabled by the observation policy.",
  "not-detected": "No matching advertisement during this scan. Equipment may be asleep or out of range.",
  "signal-unavailable": "The equipment advertised without a usable signal reading.",
  "bluetooth-unsupported": "One-shot signal measurements are unavailable on this platform.",
};

function bluetoothSignalChange(latest, previous) {
  const change = latest - previous;
  return change === 0 ? "No change" : `${Math.abs(change)} dB ${change > 0 ? "stronger" : "weaker"}`;
}

function bluetoothDetectionHistory(history, truncated) {
  const section = element("section");
  section.id = "bluetooth-detection-history";
  section.append(element("h4", "Detection history"));
  const { detected, not_detected: notDetected, latest, changes } = history;
  const retained = truncated ? " · recent retained readings" : "";
  const limit = changes.length > 20 ? " · showing 20 latest changes" : "";
  section.append(element("p", `${detected} detected · ${notDetected} without a match${retained}${limit}`));
  section.append(button(`Inspect latest scan at ${time(latest.ts)}`, () => viewEvidence(latest.digest, true, "local")));
  if (changes.length) {
    const list = element("ul");
    for (const change of changes.slice(0, 20)) {
      const outcome = change.detected ? "Advertisement detected" : "No matching advertisement";
      const item = element("li", `${time(change.previous_ts)} to ${time(change.ts)} · ${outcome}`);
      item.append(button(`Inspect previous scan at ${time(change.previous_ts)}`, () => viewEvidence(change.previous_digest, true, "local")),
        button(`Inspect changed scan at ${time(change.ts)}`, () => viewEvidence(change.digest, true, "local")));
      list.append(item);
    }
    section.append(list);
  }
  return section;
}

function createBluetoothPanel() {
  const panel = byId("bluetooth-tools");
  const select = byId("bluetooth-equipment");
  const status = byId("bluetooth-status");
  const detail = byId("bluetooth-detail");
  const connection = byId("bluetooth-connection-check");
  const connectionButton = byId("bluetooth-check-connection");
  const connectionResult = byId("bluetooth-connection-result");
  const signalButton = byId("bluetooth-check-signal");
  const signalResult = byId("bluetooth-signal-result");
  let generation = 0;
  let lastQuery = "";
  let latestObservation;
  let connectionTarget;
  let connectionGeneration = 0;
  let previousSignal;

  function setConnectionTarget(id) {
    if (id === connectionTarget) return;
    connectionTarget = id;
    connectionGeneration++;
    connection.hidden = !id;
    connectionButton.disabled = false;
    connectionResult.textContent = "";
    signalButton.hidden = !dashboardWritable;
    signalButton.disabled = false;
    signalResult.textContent = "";
    previousSignal = undefined;
  }

  connectionButton.addEventListener("click", async () => {
    if (!connectionTarget) return;
    const ticket = connectionGeneration;
    const query = new URLSearchParams({ id: connectionTarget });
    connectionButton.disabled = true;
    connectionResult.textContent = "Checking Bluetooth connection state…";
    try {
      const result = await api("bluetooth-connection?" + query);
      if (ticket !== connectionGeneration) return;
      const key = result.status === "ready" ? result.connection : result.status;
      connectionResult.textContent = bluetoothConnectionLabels[key] ?? "Bluetooth connection state is unavailable.";
    } catch (error) {
      if (ticket === connectionGeneration) connectionResult.textContent = error.message;
    } finally {
      if (ticket === connectionGeneration) connectionButton.disabled = false;
    }
  });

  signalButton.addEventListener("click", async () => {
    if (!connectionTarget || signalButton.disabled) return;
    const ticket = connectionGeneration;
    signalButton.disabled = true;
    signalResult.textContent = "Listening for a registered advertisement…";
    try {
      const result = await api("bluetooth-signal", { id: connectionTarget }, undefined, 12000);
      if (ticket !== connectionGeneration) return;
      if (result.status !== "ready") {
        signalResult.textContent = bluetoothSignalLabels[result.status] ?? bluetoothConnectionLabels[result.status] ??
          `Bluetooth signal unavailable (${result.status}).`;
        return;
      }
      const latest = result.sample;
      const comparison = previousSignal ?
        ` ${bluetoothSignalChange(latest.rssi_dbm, previousSignal.rssi_dbm)} compared with the check at ${time(previousSignal.ts)}.` :
        " Measure again to compare readings.";
      signalResult.textContent = `Signal ${latest.rssi_dbm} dBm at ${time(latest.ts)}.${comparison} Orientation and surroundings affect signal strength.`;
      previousSignal = latest;
    } catch (error) {
      if (ticket === connectionGeneration) signalResult.textContent = error.message;
    } finally {
      if (ticket === connectionGeneration) signalButton.disabled = false;
    }
  });

  function clear() {
    generation++;
    lastQuery = "";
    latestObservation = undefined;
    setConnectionTarget(undefined);
    status.textContent = "";
    detail.replaceChildren();
    select.replaceChildren();
  }

  function render(equipment, history) {
    const head = element("h3", equipment.label);
    const last = equipment.last_detected == null ? "No retained detection" : `Last detected ${time(equipment.last_detected)}`;
    const note = equipment.revoked_at ? ` · registration revoked ${time(equipment.revoked_at)}` : "";
    detail.replaceChildren(head, element("p", `${equipment.category} · ${last}${note}`));
    if (history.detection_history?.latest) {
      detail.append(bluetoothDetectionHistory(history.detection_history, history.truncated));
    }

    const signals = history.observations.filter(row => row.metric === "ble_rssi");
    const assist = button("Compare recent signal", () => {
      const [latest, previous] = signals;
      const text = bluetoothSignalChange(latest.value, previous.value);
      guidance.textContent = `${text} between ${time(previous.ts)} and ${time(latest.ts)}. Signal varies with position, orientation and conditions.`;
    });
    const guidance = element("p");
    guidance.setAttribute("role", "status");
    if (signals.length >= 2) detail.append(assist, guidance);
    if (signals.length) {
      const graph = element("ul", "", "wifi-bars");
      graph.setAttribute("aria-label", "Recent Bluetooth signal samples");
      for (const reading of [...signals.slice(0, 12)].reverse()) {
        const row = element("li");
        const meter = document.createElement("meter");
        meter.min = -127;
        meter.max = 0;
        meter.value = reading.value;
        meter.setAttribute("aria-label", `Signal at ${time(reading.ts)}`);
        row.append(element("span", time(reading.ts)), meter, element("span", `${reading.value} dBm`));
        graph.append(row);
      }
      detail.append(graph);
    }

    const labels = {
      ble_seen: value => value ? "Advertisement detected" : "No matching advertisement during scan",
      ble_rssi: value => `Signal ${value} dBm`,
      ble_connectable: value => value ? "Advertised as connectable" : "Advertised as nonconnectable",
    };
    const events = element("ul");
    for (const row of history.observations.slice(0, 60)) {
      if (!labels[row.metric]) continue;
      const item = element("li", `${time(row.ts)} · ${labels[row.metric](row.value)} `);
      item.append(button("Inspect", () => viewEvidence(row.digest, true)));
      events.append(item);
    }
    detail.append(events.children.length ? events : element("p", "No retained readings in this view."));
  }

  async function load(filters, health, readings, force = false) {
    if (readings) latestObservation = readings.findLast(row => row.module === "bluetooth")?.seq;
    panel.hidden = filters.get("source") !== "local";
    if (panel.hidden || !panel.open) {
      clear();
      return;
    }

    const request = new URLSearchParams();
    for (const field of ["since", "until"]) {
      if (filters.has(field)) request.set(field, filters.get(field));
    }
    const current = !request.has("since") && !request.has("until");
    if (!current || connectionTarget !== select.value) setConnectionTarget(undefined);
    const live = request.has("until") ? "Historical readings" :
      health?.enabled ? bluetoothStatus.get(health.health) ?? health.health : "Collection disabled";
    status.textContent = live;
    const fingerprint = request.toString() + "|" + select.value + "|" + (latestObservation ?? "");
    if (!force && lastQuery === fingerprint) return;
    const ticket = ++generation;
    lastQuery = fingerprint;
    try {
      const equipment = await api("bluetooth-equipment?" + request);
      if (ticket !== generation) return;
      const selected = equipment.find(device => device.id === select.value) ?? equipment[0];
      select.replaceChildren(...equipment.map(device => {
        const option = element("option", device.label);
        option.value = device.id;
        return option;
      }));
      if (!selected) {
        setConnectionTarget(undefined);
        detail.replaceChildren(element("p", "No registered Bluetooth equipment in this view."));
        return;
      }
      select.value = selected.id;
      setConnectionTarget(current && selected.revoked_at == null ? selected.id : undefined);
      lastQuery = request.toString() + "|" + select.value + "|" + (latestObservation ?? "");
      request.set("id", selected.id);
      const history = await api("bluetooth-equipment?" + request);
      if (ticket === generation) render(selected, history);
    } catch (error) {
      if (ticket === generation) status.textContent = error.message;
    }
  }
  return { load, clear };
}
