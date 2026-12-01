"use strict";

const historyCategoricalMetrics = new Set([
  "channel", "channel_band", "channel_width", "phy_mode", "security_mode",
  "ble_seen", "ble_connectable", "gateway_health", "interface_state", "dns_resolution", "sensor_contact_age",
]);

function createMeasurementHistory({ seriesKey, time, inspect }) {
  const get = id => document.getElementById(id);
  const canvas = get("chart");
  const status = get("no-series");
  const legend = get("history-legend");
  const tooltip = get("history-tooltip");
  const controls = get("history-evidence");
  const mode = get("history-chart-type");
  const zoom = get("history-zoom");
  const quality = get("history-quality");
  const peer = get("history-peer");
  const reading = get("history-reading");
  const inspectPeer = get("history-inspect-peer");
  const sourceNames = {
    local: "Live workstation", synthetic: "Synthetic replay", sensor: "Enrolled sensors", router: "Router telemetry",
  };
  const accent = "#bcef87";
  const warning = "#ffcb82";
  const muted = "#adb9b1";
  const numberFormat = new Intl.NumberFormat(undefined, { maximumSignificantDigits: 5 });
  const number = value => numberFormat.format(value);
  const shortTime = stamp => new Date(stamp * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
  let snapshot;
  let plot;
  let hits = [];
  let entries = new Map();

  function clear(message = "No measurements in this view.") {
    snapshot = undefined;
    peer.replaceChildren();
    get("history-peer-field").hidden = true;
    showEmpty(message);
  }

  function showEmpty(message) {
    canvas.hidden = controls.hidden = tooltip.hidden = legend.hidden = true;
    canvas.width = 0;
    canvas.removeAttribute("aria-label");
    status.hidden = false;
    status.textContent = message;
    legend.textContent = tooltip.textContent = "";
    plot = undefined;
    hits = [];
    entries.clear();
    reading.replaceChildren();
  }

  function update(rows, selected, params) {
    snapshot = { rows, selected, source: params.get("source"), cutoff: params.get("until") };
    if (!controls.contains(document.activeElement)) render();
  }

  function chronological(a, b) {
    return a.ts - b.ts || a.seq - b.seq;
  }

  function matchesQuality(row) {
    return !quality.value || quality.value === row.quality;
  }

  function populatePeers(primary) {
    const previous = peer.value;
    const choices = new Set();
    for (const row of snapshot.rows) {
      if (row.source === primary.source && row.sensor === primary.sensor && row.subject === primary.subject &&
          !historyCategoricalMetrics.has(row.metric) && seriesKey(row) !== snapshot.selected) {
        choices.add(seriesKey(row));
      }
    }
    peer.replaceChildren(...[...choices].map(label => new Option(label, label)));
    if (choices.has(previous)) peer.value = previous;
    return choices.size;
  }

  function render() {
    if (!snapshot) return;
    const { rows, selected, source, cutoff } = snapshot;
    const series = rows.filter(row => row.source === source && seriesKey(row) === selected).sort(chronological);
    const newest = series.at(-1);
    if (!newest) {
      get("history-peer-field").hidden = true;
      showEmpty("No measurements in this view.");
      return;
    }

    const categorical = historyCategoricalMetrics.has(newest.metric);
    for (const option of mode.options) {
      option.disabled = categorical && ["area", "scatter", "heatmap"].includes(option.value);
    }
    if (mode.selectedOptions[0]?.disabled) mode.value = "distribution";
    const kind = mode.value;
    get("history-peer-field").hidden = kind !== "scatter";
    const end = cutoff === null ? newest.ts : Number(cutoff);
    const zoomSeconds = Number(zoom.value);
    const points = series.filter(row => row.ts <= end && (!zoomSeconds || row.ts >= end - zoomSeconds) && matchesQuality(row));
    const peerCount = kind === "scatter" ? populatePeers(newest) : 0;
    if (!points.length) {
      showEmpty("No readings match the selected time and quality filters.");
      return;
    }

    let data = points.map(row => ({ row }));
    if (kind === "scatter") {
      if (!peerCount) {
        showEmpty("No second numeric series for this subject and sensor.");
        return;
      }
      const byStamp = new Map();
      for (const row of rows.filter(row => row.source === source && seriesKey(row) === peer.value && matchesQuality(row)).sort(chronological)) {
        byStamp.set(row.ts, row);
      }
      const primaryByStamp = new Map(points.map(row => [row.ts, row]));
      data = [...primaryByStamp.values()].filter(row => byStamp.has(row.ts)).map(row => ({ row, peer: byStamp.get(row.ts) }));
      if (!data.length) {
        showEmpty("No readings from these series share a timestamp in this view.");
        return;
      }
    }

    const start = data[0].row.ts;
    const finish = data.at(-1).row.ts;
    const visual = {
      line: categorical ? "Time series of recorded codes" : "Time series",
      area: "Area, filled to the lower chart bound",
      distribution: categorical ? "Frequency by recorded code" : "Histogram",
      scatter: "Paired scatter, matched by timestamp",
      heatmap: "Heatmap, cells show reading count by time and value",
    }[kind];
    const limited = data.filter(entry => entry.row.quality === "limited" || entry.peer?.quality === "limited").length;
    const count = kind === "scatter" ? `${data.length} pairs` : `${data.length} readings`;
    const capped = rows.length >= 250 ? " · Latest 250 observations across all series in this view" : "";
    const qualityNote = `${data.length - limited} good, ${limited} limited`;
    legend.textContent = `${sourceNames[source]}${cutoff === null ? "" : " playback"} · ${visual} · ${count} (${qualityNote}) · ${time(start)} – ${time(finish)}${capped}`;
    if (["line", "area", "scatter"].includes(kind) && limited) legend.textContent += " · Outlined marks include limited readings.";
    canvas.setAttribute("aria-label", `${selected}. ${visual}. ${count} from ${time(start)} through ${time(finish)}. ${qualityNote}.`);
    canvas.hidden = controls.hidden = legend.hidden = tooltip.hidden = false;
    status.hidden = true;
    tooltip.textContent = "";
    plot = { kind, data, categorical };
    draw();

    const previous = reading.value;
    entries = new Map(data.map(item => [item.row.digest, item]));
    reading.replaceChildren(...data.map(({ row, peer: other }) => new Option(
      `${time(row.ts)} · ${row.value} ${row.unit} · ${row.quality}${other ? ` · paired with ${other.value} ${other.unit}` : ""}`, row.digest)));
    reading.value = entries.has(previous) ? previous : data.at(-1).row.digest;
    updateInspector();
  }

  function updateInspector() {
    const entry = entries.get(reading.value);
    inspectPeer.hidden = !entry?.peer;
  }

  function extent(values) {
    const low = Math.min(...values);
    const high = Math.max(...values);
    const pad = Math.max(Math.abs(low) * .02, .1);
    return low === high ? [low - pad, high + pad] : [low, high];
  }

  function bands(data, categorical) {
    const values = data.map(({ row }) => row.value);
    const low = Math.min(...values);
    const high = Math.max(...values);
    if (categorical || low === high) {
      const codes = [...new Set(values)].sort((a, b) => a - b);
      return { labels: codes.map(number), size: codes.length, index: value => codes.indexOf(value) };
    }
    const size = Math.min(8, Math.ceil(Math.sqrt(data.length)));
    const step = (high - low) / size;
    return {
      labels: Array.from({ length: size }, (_, i) => `${number(low + step * i)}–${number(low + step * (i + 1))}`),
      size, index: value => Math.min(size - 1, Math.floor((value - low) / step)),
    };
  }

  function draw() {
    if (!plot || canvas.hidden || canvas.clientWidth < 130) return;
    const { kind, data, categorical } = plot;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const width = canvas.clientWidth;
    const height = canvas.clientHeight;
    const scale = Math.min(2, window.devicePixelRatio || 1);
    canvas.width = Math.round(width * scale);
    canvas.height = Math.round(height * scale);
    ctx.scale(scale, scale);
    ctx.font = "11px ui-monospace, monospace";
    ctx.fillStyle = muted;
    hits = [];

    const left = Math.min(width * .3, kind === "heatmap" ? 108 : 73);
    const right = width - 12;
    const top = 26, bottom = height - 40;
    const x = (value, min, max) => min === max ? (left + right) / 2 : left + (value - min) * (right - left) / (max - min);
    const y = (value, min, max) => bottom - (value - min) * (bottom - top) / (max - min);
    const series = data[0].row;
    const valueLabel = `${series.metric} (${series.unit})`;

    function label(text, px, py, align = "left", maxWidth = width - px) {
      ctx.fillStyle = muted;
      ctx.textAlign = align;
      ctx.fillText(text, px, py, maxWidth);
    }
    function horizontalGrid([min, max], integer = false) {
      const ticks = integer ? Math.min(4, max) : 4;
      for (let i = 0; i <= ticks; i++) {
        const value = integer ? Math.round(max * i / ticks) : min + i * (max - min) / ticks;
        const py = y(value, min, max);
        ctx.strokeStyle = "#35403a";
        ctx.beginPath();
        ctx.moveTo(left, py);
        ctx.lineTo(right, py);
        ctx.stroke();
        label(number(value), 4, py + 4, "left", left - 8);
      }
    }
    function axis(title, first, last) {
      label(first, left, bottom + 16, "left", (right - left) / 2);
      if (first !== last) label(last, right, bottom + 16, "right", (right - left) / 2);
      label(title, (left + right) / 2, height - 5, "center", right - left);
    }

    if (kind === "distribution" || kind === "heatmap") {
      const grouping = bands(data, categorical);
      const first = series.ts, last = data.at(-1).row.ts;
      const columns = kind === "heatmap" ? Math.min(12, last - first + 1) : 1;
      const cells = Array.from({ length: grouping.size }, () => Array.from({ length: columns }, () => []));
      for (const entry of data) {
        const column = Math.min(columns - 1, Math.floor((entry.row.ts - first) * columns / (last - first + 1)));
        cells[grouping.index(entry.row.value)][column].push(entry);
      }
      const maximum = Math.max(...cells.flat().map(cell => cell.length));

      function hitCell(items, rect, heading) {
        const limited = items.filter(({ row }) => row.quality === "limited").length;
        const count = `${items.length} readings (${items.length - limited} good, ${limited} limited)`;
        hits.push({ ...rect, entry: items.at(-1), text: `${heading} · ${count}. Select to inspect the latest reading in this group.` });
      }

      if (kind === "distribution") {
        horizontalGrid([0, maximum], true);
        label("Readings (count)", 4, 13);
        const step = (right - left) / grouping.size;
        cells.forEach(([items], index) => {
          const fill = left + step * index + 1;
          const py = y(items.length, 0, maximum);
          ctx.fillStyle = accent;
          ctx.fillRect(fill, py, Math.max(1, step - 2), bottom - py);
          if (grouping.size <= 8) label(grouping.labels[index], fill + step / 2, bottom + 16, "center", step - 2);
          if (items.length) hitCell(items, { x: fill, y: py, w: step, h: bottom - py }, `${grouping.labels[index]} ${series.unit}`);
        });
        label(valueLabel, (left + right) / 2, height - 5, "center", right - left);
        return;
      }

      label(`${valueLabel} · readings per cell`, 4, 13);
      axis("Measurement time", shortTime(first), shortTime(last));
      const cellWidth = (right - left) / columns;
      const cellHeight = (bottom - top) / grouping.size;
      cells.forEach((bins, index) => {
        const py = bottom - (index + 1) * cellHeight;
        label(grouping.labels[index], 4, py + cellHeight / 2 + 4, "left", left - 8);
        bins.forEach((items, column) => {
          const px = left + column * cellWidth;
          ctx.fillStyle = items.length ? accent : "#26332c";
          ctx.globalAlpha = items.length ? .28 + .72 * items.length / maximum : 1;
          ctx.fillRect(px, py, Math.max(1, cellWidth - 1), Math.max(1, cellHeight - 1));
          ctx.globalAlpha = 1;
          if (!items.length) return;
          const bucketStart = first + Math.ceil(column * (last - first + 1) / columns);
          const bucketEnd = first + Math.ceil((column + 1) * (last - first + 1) / columns) - 1;
          hitCell(items, { x: px, y: py, w: cellWidth, h: cellHeight },
            `${shortTime(bucketStart)}–${shortTime(bucketEnd)} · ${grouping.labels[index]} ${series.unit}`);
        });
      });
      return;
    }

    const scatter = kind === "scatter";
    const [xMin, xMax] = scatter ? extent(data.map(entry => entry.peer.value)) : [series.ts, data.at(-1).row.ts];
    const [min, max] = extent(data.map(entry => entry.row.value));
    horizontalGrid([min, max]);
    label(valueLabel, 4, 13);
    axis(scatter ? `${data[0].peer.metric} (${data[0].peer.unit})` : "Measurement time",
      scatter ? number(xMin) : shortTime(xMin), scatter ? number(xMax) : shortTime(xMax));
    const marks = data.map(entry => ({ entry, px: x(scatter ? entry.peer.value : entry.row.ts, xMin, xMax), py: y(entry.row.value, min, max) }));
    if (!scatter && !categorical) {
      ctx.beginPath();
      marks.forEach(({ px, py }, i) => { if (i) ctx.lineTo(px, py); else ctx.moveTo(px, py); });
      ctx.strokeStyle = accent;
      ctx.stroke();
      if (kind === "area") {
        ctx.lineTo(marks.at(-1).px, bottom);
        ctx.lineTo(marks[0].px, bottom);
        ctx.closePath();
        ctx.fillStyle = "#bcef8744";
        ctx.fill();
      }
    }
    for (const { entry, px, py } of marks) {
      const limited = entry.row.quality === "limited" || entry.peer?.quality === "limited";
      ctx.beginPath();
      ctx.arc(px, py, limited ? 4 : 3, 0, 2 * Math.PI);
      ctx.fillStyle = accent;
      ctx.strokeStyle = warning;
      if (limited) ctx.stroke(); else ctx.fill();
      let text = `${time(entry.row.ts)} · ${entry.row.value} ${entry.row.unit} · ${entry.row.quality}`;
      if (entry.peer) text += ` · ${entry.peer.value} ${entry.peer.unit} · ${entry.peer.quality}`;
      hits.push({ x: px - 6, y: py - 6, w: 12, h: 12, entry, text });
    }
  }

  function hitFor(event) {
    const { left, top } = canvas.getBoundingClientRect();
    const x = event.clientX - left;
    const y = event.clientY - top;
    return hits.findLast(hit => x >= hit.x && x < hit.x + hit.w && y >= hit.y && y < hit.y + hit.h);
  }

  canvas.addEventListener("pointermove", event => { tooltip.textContent = hitFor(event)?.text || ""; });
  canvas.addEventListener("pointerleave", () => { tooltip.textContent = ""; });
  canvas.addEventListener("click", event => {
    const hit = hitFor(event);
    if (hit) {
      reading.value = hit.entry.row.digest;
      tooltip.textContent = hit.text;
      updateInspector();
    }
  });
  for (const input of [mode, quality, zoom, peer]) input.addEventListener("change", render);
  reading.addEventListener("change", updateInspector);
  get("history-inspect").addEventListener("click", () => {
    const item = entries.get(reading.value);
    if (item) inspect(item.row.digest);
  });
  inspectPeer.addEventListener("click", () => {
    const item = entries.get(reading.value);
    if (item?.peer) inspect(item.peer.digest);
  });
  new ResizeObserver(draw).observe(canvas);
  return { clear, update };
}
