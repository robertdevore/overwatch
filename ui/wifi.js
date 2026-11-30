"use strict";

const wifiBand = band => band === 2 ? "2.4 GHz" : band == null ? "Unknown band" : `${band} GHz`;
const wifiPhy = ["", "802.11a", "802.11b", "802.11g", "802.11n", "802.11ac", "802.11ax"];
const wifiSecurity = [
  "Open", "WEP", "WPA Personal", "Mixed WPA Personal", "WPA2 Personal", "Personal",
  "Dynamic WEP", "WPA Enterprise", "Mixed WPA Enterprise", "WPA2 Enterprise",
  "Enterprise", "WPA3 Personal", "WPA3 Enterprise", "WPA3 Transition", "OWE", "OWE Transition",
];

function wifiValue(field, value) {
  if (value == null) return "Unavailable";
  if (field === "band") return wifiBand(value);
  if (field === "width") return `${value} MHz`;
  if (field === "phy") return wifiPhy[value] || "Unknown";
  if (field === "security") return wifiSecurity[value] || "Unknown";
  return String(value);
}

function wifiDistribution(buckets) {
  const section = element("section");
  section.append(element("h3", "Observed channel distribution"));
  const values = [...buckets].sort((a, b) => (a.band ?? 99) - (b.band ?? 99) || a.channel - b.channel);
  if (!values.length) {
    section.append(element("p", "Channel metadata is unavailable for these readings."));
    return section;
  }
  const chart = element("ul", "", "wifi-bars");
  const maximum = Math.max(...values.map(bucket => bucket.samples));
  for (const bucket of values) {
    const row = element("li");
    const label = element("span", `${wifiBand(bucket.band)} · channel ${bucket.channel}`);
    const bar = document.createElement("meter");
    bar.max = maximum;
    bar.value = bucket.samples;
    bar.setAttribute("aria-label", label.textContent + " observations");
    row.append(label, bar, element("span", String(bucket.samples)));
    chart.append(row);
  }
  section.append(chart);
  const pairs = values.flatMap((first, index) => values.slice(index + 1)
    .filter(second => second.band === first.band && first.frequency_mhz != null &&
      second.frequency_mhz != null && Math.abs(first.frequency_mhz - second.frequency_mhz) < 20)
    .map(second => `${wifiBand(first.band)} channels ${first.channel} and ${second.channel}`));
  if (pairs.length) section.append(element("p", `20 MHz primary channel overlap · ${pairs.slice(0, 12).join(", ")}`));
  section.append(element("p", "Counts describe retained observations. Overlap uses primary center spacing and does not measure airtime or interference."));
  return section;
}

function wifiObservations(samples) {
  const section = element("section");
  section.append(element("h3", "Link observations"));
  const table = document.createElement("table");
  const header = table.createTHead().insertRow();
  for (const label of ["Time", "Signal", "Noise", "SNR", "Channel", "Primary frequency", "Width", "PHY", "Security", "Link rate", "Evidence"]) {
    header.append(element("th", label));
  }
  const numeric = (value, unit) => value == null ? "Unavailable" : `${value} ${unit}`;
  const body = table.createTBody();
  for (const sample of [...samples].reverse()) {
    const row = body.insertRow();
    for (const value of [
      time(sample.ts), numeric(sample.signal, "dBm"), numeric(sample.noise, "dBm"), numeric(sample.snr_db, "dB"),
      sample.channel == null ? "Unavailable" : `${wifiBand(sample.band)} · ${sample.channel}`,
      numeric(sample.frequency_mhz, "MHz"), wifiValue("width", sample.width), wifiValue("phy", sample.phy),
      wifiValue("security", sample.security), numeric(sample.link_rate, "Mbps"),
    ]) row.append(element("td", value));
    row.insertCell().append(button("Inspect signal", () => viewEvidence(sample.signal_digest, true)));
  }
  const scroll = element("div", "", "scroll");
  scroll.append(table);
  section.append(scroll);
  return section;
}

function createWifiPanel() {
  let generation = 0;
  let lastQuery = "";

  function clear() {
    generation++;
    lastQuery = "";
    byId("wifi-status").textContent = "";
    byId("wifi-diagnostics").replaceChildren();
  }

  function draw(result) {
    const { samples, channels, changes } = result;
    const content = byId("wifi-diagnostics");
    content.replaceChildren();
    const period = `${time(result.since)} to ${time(result.until)}`;
    const cap = result.truncated ? " · latest 200 samples per window" : "";
    byId("wifi-status").textContent = `${samples.length} associated-link observations · ${period}${cap}`;
    if (!samples.length) return;

    const latest = samples.at(-1);
    const summary = element("section", "", "wifi-summary");
    const gauge = element("div", `${latest.signal} dBm`, "wifi-radial");
    const fill = Math.round(Math.max(0, Math.min(1, (latest.signal + 90) / 50)) * 360);
    gauge.style.setProperty("--signal-arc", `${fill}deg`);
    gauge.setAttribute("aria-label", `Latest observed signal ${latest.signal} dBm`);
    gauge.setAttribute("role", "img");
    const comparison = element("div");
    comparison.append(element("h3", "Latest signal and comparison"));
    comparison.append(element("p", `Mean ${result.mean_signal.toFixed(1)} dBm · ${result.previous_samples} preceding-window observations`));
    if (result.previous_mean_signal != null) {
      const difference = result.mean_signal - result.previous_mean_signal;
      comparison.append(element("p", `Previous mean ${result.previous_mean_signal.toFixed(1)} dBm · change ${difference.toFixed(1)} dB`));
    }
    comparison.append(element("p", "The signal arc spans −90 to −40 dBm."));
    summary.append(gauge, comparison);
    content.append(summary, wifiDistribution(channels), wifiObservations(samples));

    const timeline = element("section");
    timeline.append(element("h3", "Observed configuration changes"));
    const list = element("ul");
    for (const change of [...changes].reverse().slice(0, 20)) {
      const item = element("li", `${time(change.before_ts)}–${time(change.after_ts)} · ${change.field} · ${wifiValue(change.field, change.before)} → ${wifiValue(change.field, change.after)}`);
      item.append(button("Inspect earlier", () => viewEvidence(change.before_digest, true)),
        button("Inspect later", () => viewEvidence(change.after_digest, true)));
      list.append(item);
    }
    timeline.append(list.children.length ? list : element("p", "No comparable changes in this view."));
    content.append(timeline);
  }

  async function load(readings, filters) {
    if (!byId("wifi-tools").open) {
      clear();
      return;
    }
    const links = byId("wifi-link");
    const selected = links.value;
    const series = new Map();
    for (const row of readings) {
      if (row.module === "wifi" && row.metric === "signal" && row.source === filters.get("source")) {
        series.set(JSON.stringify([row.sensor, row.subject]), row);
      }
    }
    if (JSON.stringify([...series.keys()]) !== JSON.stringify([...links.options].map(option => option.value))) {
      links.replaceChildren(...[...series].map(([key, reading]) => {
        const option = element("option", `${reading.sensor} · ${reading.subject}`);
        option.value = key;
        return option;
      }));
      if (series.has(selected)) links.value = selected;
    }
    const chosen = series.get(links.value);
    const request = new URLSearchParams();
    for (const field of ["source", "since", "until"]) {
      if (filters.has(field)) request.set(field, filters.get(field));
    }
    if (chosen) {
      request.set("sensor", chosen.sensor);
      request.set("subject", chosen.subject);
    }
    request.set("band", byId("wifi-band").value);
    const fingerprint = request.toString() + (chosen?.seq ?? "");
    if (lastQuery === fingerprint) return;
    lastQuery = fingerprint;
    const ticket = ++generation;
    byId("wifi-diagnostics").replaceChildren();
    if (!chosen) {
      byId("wifi-status").textContent = "No associated-link observations for this source.";
      return;
    }
    byId("wifi-status").textContent = "Loading Wi-Fi diagnostics…";
    try {
      const result = await api("wifi?" + request);
      if (ticket === generation) draw(result);
    } catch (error) {
      if (ticket === generation) byId("wifi-status").textContent = error.message;
    }
  }

  return { load, clear };
}
