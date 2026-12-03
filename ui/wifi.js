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

function wifiChannelOverlap(values) {
  const bands = new Map();
  for (const bucket of values) {
    if (!Number.isFinite(bucket.frequency_mhz) || bucket.band == null) continue;
    if (!bands.has(bucket.band)) bands.set(bucket.band, []);
    bands.get(bucket.band).push(bucket);
  }
  if (!bands.size) return null;
  const section = element("section");
  section.append(element("h4", "Primary channel overlap"));
  for (const [band, buckets] of bands) {
    const low = Math.min(...buckets.map(bucket => bucket.frequency_mhz)) - 10;
    const high = Math.max(...buckets.map(bucket => bucket.frequency_mhz)) + 10;
    const chart = element("figure", "", "wifi-overlap");
    chart.append(element("figcaption", wifiBand(band)));
    const rows = element("ul", "", "wifi-overlap-rows");
    for (const { channel, frequency_mhz: center } of buckets) {
      const row = element("li");
      row.append(element("span", `Ch ${channel} · ${center} MHz`));
      const track = element("span", "", "wifi-overlap-track");
      track.setAttribute("aria-hidden", "true");
      const interval = element("span", "", "wifi-overlap-interval");
      interval.style.left = `${100 * (center - 10 - low) / (high - low)}%`;
      interval.style.width = `${100 * 20 / (high - low)}%`;
      track.append(interval);
      row.append(track);
      rows.append(row);
    }
    const axis = element("div", "", "wifi-overlap-axis");
    axis.append(element("span", `${low} MHz`), element("span", `${high} MHz`));
    chart.append(rows, axis);
    section.append(chart);
  }
  return section;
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
  const overlap = wifiChannelOverlap(values);
  if (overlap) section.append(overlap);
  if (pairs.length) section.append(element("p", `20 MHz primary channel overlap · ${pairs.slice(0, 12).join(", ")}`));
  section.append(element("p", "Counts describe retained observations. Each interval spans 20 MHz around the reported primary center. Airtime and interference are unmeasured."));
  return section;
}

function wifiObservations(samples) {
  const section = element("section");
  const title = element("h3", "Link observations");
  title.id = "wifi-observations-heading";
  section.append(title);
  const table = document.createElement("table");
  table.setAttribute("aria-labelledby", title.id);
  const header = table.createTHead().insertRow();
  for (const label of ["Time", "Signal", "Noise", "SNR", "Channel", "Primary frequency", "Width", "PHY", "Security", "Link rate", "Evidence"]) {
    const column = element("th", label);
    column.scope = "col";
    header.append(column);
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
    const inspect = button("Inspect signal", () => viewEvidence(sample.signal_digest, true));
    inspect.setAttribute("aria-label", `Inspect signal ${sample.signal} dBm at ${time(sample.ts)}`);
    row.insertCell().append(inspect);
  }
  const scroll = element("div", "", "scroll");
  scroll.append(table);
  section.append(scroll);
  return section;
}

function wifiSignalHistory(samples) {
  const section = element("section");
  section.append(element("h3", "Access point signal history"));
  const figure = element("figure", "", "wifi-signal-figure");
  const chart = element("canvas");
  chart.width = 840;
  chart.height = 176;
  chart.className = "wifi-signal-history";
  chart.setAttribute("role", "img");
  chart.setAttribute("aria-label", `Signal history with ${samples.length} plotted readings. Use Recorded reading to inspect a point.`);
  const context = chart.getContext("2d");
  const left = 65;
  const right = 815;
  const bottom = 150;
  const signalY = value => bottom - ((value + 127) / 127) * 130;
  const first = samples[0].ts;
  const last = samples.at(-1).ts;
  const xAt = sample => first === last ? (left + right) / 2 :
    left + ((sample.ts - first) / (last - first)) * (right - left);
  const selection = element("select");
  const label = element("label", "Recorded reading ");
  label.append(selection);
  for (const [index, sample] of samples.entries()) {
    const option = element("option", `${time(sample.ts)} · ${sample.signal} dBm`);
    option.value = String(index);
    selection.append(option);
  }
  selection.selectedIndex = samples.length - 1;
  const inspect = button("Inspect selected reading", () =>
    viewEvidence(samples[selection.selectedIndex].signal_digest, true));

  function draw() {
    context.clearRect(0, 0, chart.width, chart.height);
    context.font = "13px monospace";
    context.lineWidth = 1;
    for (const signal of [-120, -90, -60, -30, 0]) {
      const y = signalY(signal);
      context.fillStyle = "#b4c0ba";
      context.fillText(`${signal} dBm`, 0, y);
      context.strokeStyle = "#33423d";
      context.beginPath();
      context.moveTo(left, y);
      context.lineTo(right, y);
      context.stroke();
    }
    for (const [index, sample] of samples.entries()) {
      context.beginPath();
      const selected = index === selection.selectedIndex;
      context.fillStyle = selected ? "#fff" : "#84d5a6";
      context.arc(xAt(sample), signalY(sample.signal), selected ? 5 : 3, 0, Math.PI * 2);
      context.fill();
    }
  }
  selection.addEventListener("change", draw);
  chart.addEventListener("click", event => {
    const bounds = chart.getBoundingClientRect();
    const x = (event.clientX - bounds.left) * chart.width / bounds.width;
    const y = (event.clientY - bounds.top) * chart.height / bounds.height;
    let closest = 12;
    let selected = selection.selectedIndex;
    for (const [index, sample] of samples.entries()) {
      const distance = Math.hypot(xAt(sample) - x, signalY(sample.signal) - y);
      if (distance < closest) {
        closest = distance;
        selected = index;
      }
    }
    selection.selectedIndex = selected;
    draw();
  });
  const period = first === last ? time(first) : `${time(first)} to ${time(last)}`;
  figure.append(chart, element("figcaption", `${period} · Local associated Wi-Fi · ${samples.length} good signal readings in dBm`));
  const controls = element("div", "", "wifi-signal-controls");
  controls.append(label, inspect);
  section.append(figure, controls);
  draw();
  return section;
}

function wifiQuality(result, compared, comparisonLabel) {
  const section = element("section");
  section.append(element("h3", "Observed link quality"));
  const { quality, previous_quality: prior } = result;
  const coverage = `${quality.paired_samples} of ${quality.sample_count} readings included signal and noise`;
  if (quality.score == null) {
    section.append(element("p", `Score unavailable · ${coverage} · ${quality.minimum_paired_samples} pairs required`));
  } else {
    section.append(element("strong", `${quality.score}/100`), element("p", coverage));
    if (prior.score != null) section.append(element("p", `Preceding window · ${prior.score}/100 from ${prior.paired_samples} pairs`));
  }
  if (compared?.quality.score != null) {
    section.append(element("p", `${comparisonLabel} · ${compared.quality.score}/100 from ${compared.quality.paired_samples} pairs`));
  }
  if (quality.paired_samples) {
    section.append(element("p", `${quality.low_snr_samples} paired readings below ${quality.low_snr_threshold_db} dB SNR`));
  }
  const method = element("details");
  method.append(element("summary", "Scoring method"),
    element("p", `Each paired reading contributes ${quality.signal.weight_percent}% signal (from ${quality.signal.low_dbm} to ${quality.signal.high_dbm} dBm) and ${quality.snr.weight_percent}% SNR (from ${quality.snr.low_db} to ${quality.snr.high_db} dB). Each component scales to 0–100 within its range; values outside it are clipped. Overwatch averages the paired readings and rounds to an integer.`),
    element("p", "This score describes received signal and noise. Airtime utilization is unavailable from these observations."));
  section.append(method);
  return section;
}

function wifiChannelReview(review) {
  const section = element("section");
  section.append(element("h3", "Channel advice"));
  const messages = {
    "owned-binding-required": "Channel advice requires an active access point marked Owned in the asset registry at this cutoff.",
    "insufficient-evidence": "Use automatic channel selection if supported. The window has insufficient evidence to compare prior channels.",
    "no-advantage-observed": "Use automatic channel selection if supported. No prior channel meets the observed improvement threshold.",
    "automatic-channel-selection": "Use automatic channel selection if supported. The comparison method uses 20 MHz readings.",
    "review-20-mhz": "Review using 20 MHz width on 2.4 GHz and automatic channel selection if supported.",
  };
  if (review.status === "validation-candidate") {
    const { channel, score, paired_samples: count } = review.candidate;
    section.append(element("p", `Validate channel ${channel} on ${wifiBand(review.band)} if the router offers it. Earlier readings scored ${score}/100 from ${count} pairs. Latest observed channel ${review.channel} scored ${review.current_score}/100 from ${review.current_paired_samples} pairs.`));
    section.append(element("p", "The observations were collected at different times. Compare again before deciding whether to keep a channel change."));
  } else {
    section.append(element("p", messages[review.status] ?? "Channel advice unavailable."));
  }
  if (review.evaluated_channels?.length) {
    const details = element("details");
    details.append(element("summary", "Evaluated channels"));
    const list = element("ul");
    for (const channel of review.evaluated_channels) {
      list.append(element("li", `Channel ${channel.channel} · ${channel.score}/100 · ${channel.paired_samples} pairs`));
    }
    details.append(list);
    section.append(details);
  }
  return section;
}

function wifiAssociation(association) {
  const section = element("section");
  section.append(element("h3", "Workstation association history"));
  const cap = association.truncated ? " · latest 200 collection status changes" : "";
  section.append(element("p", `${association.observed_interruptions} observed signal interruptions across all bands${cap}`));
  const repeated = association.repeated_interruptions;
  if (repeated?.events.length) {
    const details = element("details");
    details.id = "wifi-repeated-interruptions";
    const minutes = repeated.window_seconds / 60;
    details.append(element("summary", `${repeated.events.length} observed interruptions within ${minutes} minutes`));
    const list = element("ol");
    for (const event of repeated.events) list.append(element("li", time(event.ts)));
    details.append(list);
    section.append(details);
  }
  if (association.events.length) {
    const list = element("ul");
    for (const event of association.events) {
      list.append(element("li", `${time(event.ts)} · ${event.event === "signal-restored" ? "Associated signal restored" : "Associated signal unavailable"}`));
    }
    section.append(list);
  }
  return section;
}

function wifiSharedNetworkName(matches) {
  const first = matches[0];
  const section = element("section");
  section.id = "wifi-shared-network-name";
  section.append(element("h3", "Shared network name"),
    element("p", `${first.network_name} · Latest authorized observations across bands`));
  section.append(button(`Inspect selected access point at ${time(first.selected_ts)}`,
    () => viewEvidence(first.selected_signal_digest, true, "local")));
  const peers = element("ul");
  for (const match of matches) {
    const row = element("li", `${match.label} · ${time(match.ts)}`);
    row.append(button(`Inspect ${match.label} signal`, () => viewEvidence(match.signal_digest, true, "local")));
    peers.append(row);
  }
  section.append(peers);
  return section;
}

function createWifiSurvey() {
  const section = byId("wifi-survey");
  const read = byId("wifi-survey-read");
  const status = byId("wifi-survey-status");
  const results = byId("wifi-survey-results");
  let generation = 0;
  let survey;
  let renderedBand;

  function render() {
    results.replaceChildren();
    renderedBand = byId("wifi-band").value;
    if (!survey || survey.status !== "ready") return;
    const band = Number(renderedBand);
    const channels = survey.channels.filter(channel => !band || channel.band === band);
    if (!channels.length) {
      results.append(element("p", "No cached channel records for this band."));
      return;
    }
    const table = document.createElement("table");
    table.createCaption().textContent = "Cached records by primary channel";
    const header = table.createTHead().insertRow();
    for (const label of ["Band", "Channel", "Primary frequency", "CoreWLAN records"]) {
      const cell = element("th", label);
      cell.scope = "col";
      header.append(cell);
    }
    const body = table.createTBody();
    const max = Math.max(...channels.map(channel => channel.records));
    for (const channel of channels) {
      const row = body.insertRow();
      for (const value of [wifiBand(channel.band), channel.channel, `${channel.primary_mhz} MHz`]) {
        row.append(element("td", String(value)));
      }
      const meter = document.createElement("meter");
      meter.max = max;
      meter.value = channel.records;
      meter.setAttribute("aria-hidden", "true");
      row.insertCell().append(meter, ` ${channel.records}`);
    }
    const container = element("div", "", "scroll");
    container.append(table);
    results.append(container);
    const overlap = wifiChannelOverlap(channels.map(channel => ({ ...channel, frequency_mhz: channel.primary_mhz })));
    if (overlap) results.append(overlap);
    results.append(element("p", "The cache may contain earlier observations. Counts describe CoreWLAN records and do not measure airtime or interference."));
  }

  read.addEventListener("click", async () => {
    if (section.hidden || !key) return;
    const ticket = ++generation;
    read.disabled = true;
    survey = undefined;
    render();
    status.textContent = "Reading the CoreWLAN cache…";
    try {
      const received = await api("wifi-survey?source=local");
      if (ticket !== generation) return;
      survey = received;
      if (survey.status === "ready") {
        const skipped = survey.discarded_records ? ` · ${survey.discarded_records} records lacked usable channel metadata` : "";
        status.textContent = `${survey.interface} · cache read ${time(survey.read_at)}${skipped}`;
      } else if (survey.status === "empty") {
        status.textContent = "CoreWLAN returned no usable cached channels.";
      } else if (survey.status === "unsupported-platform") {
        status.textContent = "The Wi-Fi channel cache is available on macOS.";
      } else {
        status.textContent = `Cached channels unavailable (${survey.status}).`;
      }
      render();
    } catch (error) {
      if (ticket === generation) status.textContent = error.message;
    } finally {
      if (ticket === generation) read.disabled = false;
    }
  });

  return function show(visible) {
    const wasVisible = !section.hidden;
    section.hidden = !visible;
    if (visible && renderedBand !== byId("wifi-band").value) render();
    if (!visible && wasVisible) {
      generation++;
      survey = undefined;
      read.disabled = false;
      status.textContent = "";
      results.replaceChildren();
    }
  };
}

function createWifiPanel() {
  let generation = 0;
  let lastQuery = "";
  let associationRevision;
  const showSurvey = createWifiSurvey();

  function clear() {
    generation++;
    lastQuery = "";
    associationRevision = undefined;
    byId("wifi-status").textContent = "";
    byId("wifi-identity-status").hidden = true;
    byId("wifi-compare-label").hidden = true;
    byId("wifi-diagnostics").replaceChildren();
    showSurvey(false);
  }

  function draw(result, selected, comparisonResult, comparisonLabel) {
    const { samples, channels, changes } = result;
    const content = byId("wifi-diagnostics");
    content.replaceChildren();
    const period = `${time(result.since)} to ${time(result.until)}`;
    const cap = result.truncated ? " · latest 200 samples per window" : "";
    byId("wifi-status").textContent = `${samples.length} associated-link observations · ${period}${cap}`;
    if (selected) content.append(element("h3", selected.label));
    content.append(wifiQuality(result, comparisonResult, comparisonLabel));
    if (result.channel_review) content.append(wifiChannelReview(result.channel_review));
    if (result.association) content.append(wifiAssociation(result.association));
    if (result.shared_network_name?.length) content.append(wifiSharedNetworkName(result.shared_network_name));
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
    if (selected) {
      comparison.append(element("p", [latest.network_name, latest.interface].filter(Boolean).join(" · ") || "Network name and interface unavailable"));
    }
    if (comparisonResult) {
      const other = comparisonResult.samples.at(-1);
      const value = other ? `${comparisonResult.mean_signal.toFixed(1)} dBm mean · ${comparisonResult.samples.length} samples` : "No samples in this window";
      comparison.append(element("p", `${comparisonLabel} · ${value}`));
    }
    const sourceLabel = { local: "Workstation", synthetic: "Synthetic replay", sensor: "Enrolled sensor", router: "Router telemetry" }[result.source];
    const guide = element("p", `${sourceLabel} · Good-quality reading at ${time(latest.ts)}. Longer arcs indicate stronger received signal. The scale clips at −90 and −40 dBm and shows signal strength only.`);
    guide.id = "wifi-signal-arc-guide";
    gauge.setAttribute("aria-describedby", guide.id);
    comparison.append(guide);
    summary.append(gauge, comparison);
    content.append(summary);
    if (selected) content.append(wifiSignalHistory(samples));
    content.append(wifiDistribution(channels), wifiObservations(samples));

    const timeline = element("section");
    timeline.append(element("h3", "Observed configuration changes"));
    const list = element("ul");
    for (const change of [...changes].reverse().slice(0, 20)) {
      const item = element("li", `${time(change.before_ts)}–${time(change.after_ts)} · ${change.field === "network_name" ? "network name" : change.field} · ${wifiValue(change.field, change.before)} → ${wifiValue(change.field, change.after)}`);
      item.append(button("Inspect earlier", () => viewEvidence(change.before_digest, true)),
        button("Inspect later", () => viewEvidence(change.after_digest, true)));
      list.append(item);
    }
    timeline.append(list.children.length ? list : element("p", "No comparable changes in this view."));
    content.append(timeline);
  }

  async function load(readings, filters, events) {
    if (!byId("wifi-tools").open) {
      clear();
      return;
    }
    const ticket = ++generation;
    const source = filters.get("source");
    showSurvey(source === "local" && !filters.has("since") && !filters.has("until"));
    if (events) {
      associationRevision = events.find(event => event.module === "wifi" && event.kind === "operational" &&
        (event.detail === "module-interface" || event.detail.startsWith("module-health:") ||
         event.detail.startsWith("module:")))?.event_id;
    }
    const request = new URLSearchParams();
    for (const field of ["source", "since", "until"]) {
      if (filters.has(field)) request.set(field, filters.get(field));
    }
    const identityLabel = byId("wifi-identity-status");
    identityLabel.hidden = true;
    let accessPoints = [];
    try {
      if (source === "local") {
        const identity = await api("wifi-access-points?" + request);
        if (ticket !== generation) return;
        accessPoints = identity.access_points;
        if (identity.capture.status && identity.capture.status !== "no-active-bindings") {
          const state = {
            matched: "Authorized association matched",
            "aggregate-only": "Access point identity collection paused",
            "identifier-unavailable": "CoreWLAN association identifier unavailable",
            unregistered: "Association is outside the configured access point list",
            disabled: "Wi-Fi collection is disabled",
            stale: "Association status has expired or collection is unavailable",
            "awaiting-poll": "Waiting for the first authorized association poll",
          };
          identityLabel.textContent = state[identity.capture.status] ?? "";
          identityLabel.hidden = !identityLabel.textContent;
        }
      }
      const links = byId("wifi-link");
      const selected = links.value;
      const series = new Map();
      for (const row of readings) {
        if (row.module === "wifi" && row.metric === "signal" && row.source === source) {
          series.set(JSON.stringify([row.sensor, row.subject]), row);
        }
      }
      for (const point of accessPoints) series.set(`asset:${point.id}`, point);
      const choices = [...series].map(([key, item]) => [key, item.asset ?? item.label ?? (item.source === "local" && item.subject.startsWith("if-") ? `Interface ${item.subject.slice(3)}` : `${item.sensor} · ${item.subject}`)]);
      const shown = [...links.options].map(option => [option.value, option.text]);
      if (JSON.stringify(choices) !== JSON.stringify(shown)) {
        links.replaceChildren(...choices.map(([key, label]) => {
          const option = element("option", label);
          option.value = key;
          return option;
        }));
        if (series.has(selected)) links.value = selected;
      }
      const chosen = series.get(links.value);
      const point = links.value.startsWith("asset:") ? chosen : undefined;
      const compare = byId("wifi-compare");
      const previousComparison = compare.value;
      const peers = point ? accessPoints.filter(item => item.id !== point.id) : [];
      byId("wifi-compare-label").hidden = peers.length === 0;
      const comparisonChoices = [["", "None"], ...peers.map(peer => [peer.id, peer.label])];
      if (JSON.stringify(comparisonChoices) !== JSON.stringify([...compare.options].map(option => [option.value, option.text]))) {
        compare.replaceChildren(...comparisonChoices.map(([id, label]) => {
          const option = element("option", label);
          option.value = id;
          return option;
        }));
        if (peers.some(peer => peer.id === previousComparison)) compare.value = previousComparison;
      }
      const comparison = peers.find(peer => peer.id === compare.value);
      if (point) {
        request.set("asset", point.id);
      } else if (chosen) {
        request.set("sensor", chosen.sensor);
        request.set("subject", chosen.subject);
      }
      request.set("band", byId("wifi-band").value);
      const registryState = point ? accessPoints.map(({ id, label, authorization, created_at, revoked_at, last_sample }) =>
        [id, label, authorization, created_at, revoked_at, last_sample]) : [];
      const association = !point && source === "local" && chosen?.sensor === "local" &&
        chosen.subject === "workstation" ? associationRevision : null;
      const fingerprint = JSON.stringify([request.toString(), chosen?.seq, comparison?.id, registryState, association]);
      if (lastQuery === fingerprint) return;
      byId("wifi-diagnostics").replaceChildren();
      if (!chosen) {
        lastQuery = fingerprint;
        byId("wifi-status").textContent = "No associated-link observations for this source.";
        return;
      }
      byId("wifi-status").textContent = "Loading Wi-Fi diagnostics…";
      const result = await api("wifi?" + request);
      if (ticket !== generation) return;
      let compared = null;
      if (comparison) {
        const other = new URLSearchParams(request);
        other.set("asset", comparison.id);
        compared = await api("wifi?" + other);
      }
      if (ticket === generation) {
        draw(result, point, compared, comparison?.label);
        lastQuery = fingerprint;
      }
    } catch (error) {
      if (ticket === generation) {
        lastQuery = "";
        byId("wifi-status").textContent = error.message;
      }
    }
  }

  return { load, clear };
}
