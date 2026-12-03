"use strict";

const radioReplay = (() => {
  const get = id => document.getElementById(id);
  const panel = get("radio-replay");
  const plot = get("radio-plot");
  const monitor = get("radio-monitor-status");
  const slider = get("radio-frame");
  const preset = get("radio-band");
  const play = get("radio-play");
  const evidenceExport = get("radio-evidence-export");
  const evidenceStatus = get("radio-evidence-status");
  const summary = get("radio-summary");
  const frameRequest = get("radio-frame-request");
  const feedback = get("radio-feedback");
  const legend = get("radio-legend");
  const waterfall = get("waterfall");
  const frequency = get("waterfall-frequency");
  const waterfallReading = get("waterfall-reading");
  const canvases = ["spectrum", "waterfall", "radio-occupancy", "radio-noise"].map(get);
  const darkInput = get("radio-dark");
  const brightInput = get("radio-bright");
  const replayOnly = panel.querySelectorAll("[data-replay-only]");
  const thresholdInput = get("radio-threshold");
  const binValues = get("radio-bin-values");
  const binTable = get("radio-bin-table");
  const binReference = get("radio-bin-reference");
  const crossingsOnly = get("radio-crossings-only");
  const crossingWindow = get("radio-crossing-window");
  let data;
  let frames = [];
  let rawRange = [];
  let displayScale = [-95, -45];
  let activeThreshold = -65;
  let timer;
  let frameStart;
  let frameEnd;
  let binTableState;
  let waterfallGrid;
  let selectedCell;

  const receiverMode = () => data?.source === "local";
  const hasTimeline = () => !receiverMode() || !!data.recorded;
  const powerUnit = () => receiverMode() ? "relative dB" : "dBFS";
  const clamp = (value, low, high) => Math.max(low, Math.min(high, value));
  const mhz = bin => data.start_mhz + data.step_mhz * bin;
  const displayMHz = bin => mhz(bin).toFixed(6).replace(/(\.\d*?)0+$/, "$1").replace(/\.$/, ".0");
  const frameTime = timestamp => new Date(timestamp * 1000).toISOString().replace(".000Z", "Z");

  function canvasSize(canvas) {
    const scale = Math.min(window.devicePixelRatio || 1, 2);
    const width = canvas.clientWidth;
    const height = canvas.clientHeight;
    canvas.width = Math.round(width * scale);
    canvas.height = Math.round(height * scale);
    const context = canvas.getContext("2d");
    context.scale(scale, scale);
    context.font = "11px ui-monospace, monospace";
    return { width, height, context };
  }

  function selectedRange() {
    const width = frames[0].bins.length;
    const middle = Math.max(1, Math.floor(width / 2));
    if (preset.value === "custom") return rawRange;
    if (width > 3 && preset.value === "high") return [middle, width - 1];
    if (width > 3 && preset.value === "low") return [0, middle - 1];
    return [0, width - 1];
  }

  function setRange(from, until) {
    rawRange = [from, until];
    preset.value = "custom";
    get("radio-low").value = displayMHz(from);
    get("radio-high").value = displayMHz(until);
    feedback.textContent = "";
    draw();
  }

  function estimateNoise(values) {
    const sorted = [...values].sort((a, b) => a - b);
    return sorted[Math.ceil(sorted.length / 4) - 1];
  }

  function activeFraction(values) {
    return values.filter(value => value >= activeThreshold).length / values.length;
  }

  function strongestPeaks(values) {
    return values
      .map((power, index) => ({ power, index }))
      .filter(({ power, index }) => power >= activeThreshold &&
        (index === 0 || power > values[index - 1]) &&
        (index === values.length - 1 || power >= values[index + 1]))
      .sort((a, b) => b.power - a.power || a.index - b.index)
      .slice(0, 3);
  }

  function boundaries(canvas, marginLeft = 48) {
    const view = canvasSize(canvas);
    return { ...view, left: marginLeft, right: Math.max(marginLeft + 1, view.width - 12),
      top: 23, bottom: Math.max(24, view.height - 24) };
  }

  function drawGrid(view, labels, y) {
    const { context, left, right } = view;
    for (const power of labels) {
      context.strokeStyle = "#35403a";
      context.beginPath();
      context.moveTo(left, y(power));
      context.lineTo(right, y(power));
      context.stroke();
      context.fillStyle = "#adb9b1";
      context.fillText(Number(power.toFixed(1)), 4, y(power) + 4);
    }
  }

  function bandAxis(view, from, until) {
    const { context, left, right, height } = view;
    context.fillStyle = "#adb9b1";
    context.fillText(displayMHz(from), left, height - 6);
    context.textAlign = "right";
    context.fillText(displayMHz(until) + " MHz", right, height - 6);
    context.textAlign = "left";
  }

  function line(context, values, x, y, color, dashed = false) {
    context.strokeStyle = color;
    context.setLineDash(dashed ? [5, 4] : []);
    context.beginPath();
    values.forEach((value, index) => {
      if (index === 0) context.moveTo(x(index), y(value));
      else context.lineTo(x(index), y(value));
    });
    if (values.length === 1) context.lineTo(x(0) + 1, y(values[0]));
    context.stroke();
    context.setLineDash([]);
  }

  function drawSpectrum(values, compare, from, until) {
    const view = boundaries(canvases[0]);
    const { context, left, right, top, bottom } = view;
    const [dark, bright] = displayScale;
    const x = index => left + index * (right - left) / (values.length - 1);
    const y = power => bottom - clamp((power - dark) / (bright - dark), 0, 1) * (bottom - top);
    drawGrid(view, [dark, (dark + bright) / 2, bright], y);
    if (compare) line(context, compare, x, y, "#9fb0da", true);
    line(context, values, x, y, "#bcef87");
    context.fillStyle = "#ffce77";
    for (const peak of strongestPeaks(values)) {
      context.beginPath();
      context.arc(x(peak.index), y(peak.power), 3, 0, Math.PI * 2);
      context.fill();
    }
    bandAxis(view, from, until);
  }

  function drawWaterfall(selection, index, from, until) {
    const view = boundaries(waterfall, 64);
    const { context, left, right, top, bottom } = view;
    const [dark, bright] = displayScale;
    const grayscale = get("radio-palette").value === "gray";
    const visible = selection.slice(-60).reverse();
    const cellWidth = (right - left) / (until - from + 1);
    const cellHeight = (bottom - top) / visible.length;
    visible.forEach((row, y) => row.forEach((power, x) => {
      const level = clamp((power - dark) / (bright - dark), 0, 1);
      context.fillStyle = grayscale ? `hsl(0 0% ${8 + level * 86}%)` :
        `hsl(${220 - 180 * level} 74% ${10 + 61 * level}%)`;
      context.fillRect(left + x * cellWidth, top + y * cellHeight, cellWidth + 0.5, cellHeight + 0.5);
    }));
    const newest = frames[index].ts;
    const oldest = frames[index - visible.length + 1].ts;
    context.fillStyle = "#adb9b1";
    context.fillText("UTC", 4, top - 8);
    context.fillText(frameTime(newest).slice(11, 19), 4, top + 10);
    if (visible.length > 1) context.fillText(frameTime(oldest).slice(11, 19), 4, bottom);
    bandAxis(view, from, until);
    waterfallGrid = { left, right, top, bottom, cellWidth, cellHeight, index, from };
    return { oldest, count: visible.length };
  }

  function drawOccupancy(occupancy, from, until) {
    const view = boundaries(canvases[2]);
    const { context, left, right, top, bottom } = view;
    const y = percent => bottom - percent * (bottom - top) / 100;
    drawGrid(view, [0, 50, 100], y);
    const width = (right - left) / occupancy.length;
    context.fillStyle = "#bcef87";
    for (const [index, percent] of occupancy.entries()) {
      const top = y(percent);
      context.fillRect(left + index * width, top, Math.max(1, width - 1), bottom - top);
    }
    context.fillStyle = "#adb9b1";
    context.fillText("Occupancy % by bin", left, 13);
    bandAxis(view, from, until);
  }

  function drawNoise(selected, index) {
    const view = boundaries(canvases[3]);
    const { context, left, right, top, bottom, height } = view;
    const values = selected.map(estimateNoise);
    const lo = Math.min(...values) - 1;
    const hi = Math.max(...values) + 1;
    const x = j => left + j * (right - left) / Math.max(1, values.length - 1);
    const y = power => bottom - (power - lo) / (hi - lo) * (bottom - top);
    drawGrid(view, [lo, hi], y);
    line(context, values, x, y, "#9fb0da");
    context.fillStyle = "#adb9b1";
    context.fillText(`Noise floor estimate (${powerUnit()})`, left, 13);
    context.fillText(frameTime(frames[0].ts).slice(11), left, height - 6);
    context.textAlign = "right";
    context.fillText(frameTime(frames[index].ts).slice(11), right, height - 6);
    return values.at(-1);
  }

  function updateBinTable({ from, timestamp, values, compare, referenceTimestamp, occupancy, sampleCount, prior, crossings }) {
    if (!binValues.open) return;
    const filter = hasTimeline() && crossingsOnly.checked;
    const view = [data, from, timestamp, values.length, referenceTimestamp, activeThreshold, sampleCount, prior?.timestamp, filter];
    if (binTableState?.every((value, i) => value === view[i])) return;
    binTableState = view;
    const unit = powerUnit();
    const source = receiverMode() ? "Uncalibrated RTL-SDR receiver power" : "Synthetic spectrum";
    const threshold = occupancy ? ` · Occupancy at or above ${activeThreshold} ${unit} across ${sampleCount} ${sampleCount === 1 ? "frame" : "frames"}` : "";
    binTable.caption.textContent = `${source} · ${timestamp}${threshold}`;
    get("radio-bin-power").textContent = `Power (${unit})`;
    binReference.hidden = !compare;
    binReference.textContent = compare ? `Reference (${unit}) · ${referenceTimestamp}` : "";
    get("radio-bin-occupancy").hidden = !occupancy;
    get("radio-bin-crossing").hidden = !prior;
    const rows = [];
    for (const [index, power] of values.entries()) {
      const crossing = crossings[index];
      if (filter && !crossing) continue;
      const row = document.createElement("tr");
      const frequency = document.createElement("th");
      frequency.scope = "row";
      frequency.textContent = displayMHz(from + index);
      row.append(frequency);
      row.insertCell().textContent = power;
      if (compare) row.insertCell().textContent = compare[index];
      if (occupancy) row.insertCell().textContent = occupancy[index].toFixed(1);
      if (prior) {
        const direction = crossing > 0 ? "Reached or exceeded threshold" : "Fell below threshold";
        row.insertCell().textContent = crossing ? `${direction} · ${prior.values[index]} → ${power} ${unit}` : "—";
      }
      rows.push(row);
    }
    crossingWindow.textContent = prior ?
      `Previous frame ${prior.timestamp}.${filter && !rows.length ? " No threshold crossings in this band." : ""}` :
      "No earlier frame in the selected time range.";
    binTable.tBodies[0].replaceChildren(...rows);
  }

  function draw() {
    if (!data || !frames.length || panel.hidden) return;
    const index = slider.valueAsNumber - 1;
    const [from, until] = selectedRange();
    const selection = frames.slice(0, index + 1).map(frame => frame.bins.slice(from, until + 1));
    const values = selection.at(-1);
    const compareMode = get("radio-compare").value;
    const otherIndex = compareMode === "first" ? 0 : index - 1;
    const compare = compareMode !== "off" && otherIndex >= 0 && otherIndex !== index ? selection[otherIndex] : null;
    const peak = Math.max(...values);
    const peaks = strongestPeaks(values);
    const occupied = activeFraction(values) * 100;
    const receiver = receiverMode();
    const unit = powerUnit();
    const timeline = hasTimeline();
    const occupancy = timeline ? values.map((_, bin) => 100 * selection.reduce(
      (count, row) => count + (row[bin] >= activeThreshold ? 1 : 0), 0) / selection.length) : null;
    const floor = timeline ? drawNoise(selection, index) : estimateNoise(values);
    drawSpectrum(values, compare, from, until);
    let waterfallLabel = "";
    if (timeline) {
      const { oldest, count } = drawWaterfall(selection, index, from, until);
      const kind = receiver ? "RTL-SDR receiver" : "Synthetic";
      const order = receiver ? "retained" : "sequential";
      const power = receiver ? "Uncalibrated power" : "Power";
      waterfallLabel = `${kind} waterfall. ${displayMHz(from)} to ${displayMHz(until)} MHz. ${count} ${order} frames from ${frameTime(oldest)} to ${frameTime(frames[index].ts)}, newest first. ${power} ${displayScale[0]} to ${displayScale[1]} ${unit}.`;
      const bin = clamp(frequency.valueAsNumber, from, until);
      frequency.min = from;
      frequency.max = until;
      frequency.value = bin;
      frequency.setAttribute("aria-valuetext", `${displayMHz(bin)} MHz, ${frames[index].bins[bin]} ${unit}`);
      drawOccupancy(occupancy, from, until);
    }
    if (selectedCell && (!timeline || selectedCell.frame !== frames[index] || selectedCell.bin < from || selectedCell.bin > until)) {
      selectedCell = undefined;
    }
    const reading = selectedCell ?
      `${frameTime(selectedCell.frame.ts)} · ${displayMHz(selectedCell.bin)} MHz · ${selectedCell.frame.bins[selectedCell.bin]} ${unit}` : "";
    if (waterfallReading.textContent !== reading) waterfallReading.textContent = reading;
    waterfall.setAttribute("aria-label", waterfallLabel);

    const bounds = `${displayMHz(from)}–${displayMHz(until)} MHz`;
    const timestamp = frameTime(frames[index].ts);
    const prior = index > 0 ? { timestamp: frameTime(frames[index - 1].ts), values: selection[index - 1] } : null;
    const crossings = prior ? values.map((power, bin) =>
      Number(power >= activeThreshold) - Number(prior.values[bin] >= activeThreshold)) : [];
    slider.setAttribute("aria-valuetext", `Frame ${index + 1} of ${frames.length}, ${timestamp}`);
    let label = `${timestamp} · ${bounds} · Peak ${peak} ${unit} at ${displayMHz(from + values.indexOf(peak))} MHz · Occupancy ${occupied.toFixed(1)}% · Noise floor ${floor} ${unit}`;
    if (prior) {
      const appeared = crossings.filter(change => change > 0).length;
      const cleared = crossings.filter(change => change < 0).length;
      label += ` · Threshold crossings since previous frame ${appeared} above, ${cleared} below`;
    }
    const referenceTimestamp = compare ? frameTime(frames[otherIndex].ts) : "";
    if (compare) label += ` · Compared with ${referenceTimestamp} (dashed) · Occupancy change ${(occupied - activeFraction(compare) * 100).toFixed(1)} percentage points · Noise change ${(floor - estimateNoise(compare)).toFixed(1)} dB`;
    summary.textContent = timeline ? `Frame ${index + 1} of ${frames.length} · ${label}` : label;
    const request = receiver ? frames[index].request : null;
    frameRequest.hidden = !request;
    frameRequest.textContent = request ?
      `Requested ${request.lowHz / 1e6}–${request.highHz / 1e6} MHz · Maximum bin width ${request.maxBinHz} Hz · ` +
      `Requested gain ${request.gain === "auto" ? "Auto" : request.gain + " dB"} · Reported bin width ${request.actualBinHz} Hz` : "";
    updateBinTable({ from, timestamp, values, compare, referenceTimestamp, occupancy, sampleCount: selection.length, prior, crossings });
    if (receiver) {
      legend.textContent = `Uncalibrated receiver power · Scale ${displayScale[0]} to ${displayScale[1]} relative dB · Threshold ${activeThreshold} relative dB`;
      if (timeline) legend.textContent += " · One row per retained frame, newest first";
      canvases[0].setAttribute("aria-label", `RTL-SDR receiver spectrum. ${label}. ${peaks.length} marked local peaks.`);
      if (timeline) {
        canvases[2].setAttribute("aria-label", `RTL-SDR frequency occupancy across ${selection.length} frames in ${bounds}.`);
        canvases[3].setAttribute("aria-label", `RTL-SDR estimated noise floor. Latest ${floor} relative dB.`);
      }
      return;
    }
    legend.textContent = `Waterfall scale ${displayScale[0]} to ${displayScale[1]} dBFS · One row per frame, newest first · Active bin threshold ${activeThreshold} dBFS`;
    canvases[0].setAttribute("aria-label", `Synthetic spectrum. ${label}. ${peaks.length} marked local peaks.`);
    canvases[2].setAttribute("aria-label", `Synthetic frequency occupancy for ${selection.length} visible frames in ${bounds}. Current frame ${occupied.toFixed(1)} percent occupied.`);
    canvases[3].setAttribute("aria-label", `Synthetic noise-floor estimates over ${selection.length} frames. Latest ${floor} dBFS.`);
  }

  function pause() {
    clearInterval(timer);
    timer = undefined;
    play.textContent = "Play";
  }

  function inspectWaterfallCell(frame, bin) {
    pause();
    slider.value = frame + 1;
    frequency.value = bin;
    selectedCell = { frame: frames[frame], bin };
    draw();
  }

  waterfall.addEventListener("click", event => {
    if (!waterfallGrid || panel.hidden || waterfall.hidden) return;
    const bounds = waterfall.getBoundingClientRect();
    const x = event.clientX - bounds.left - waterfall.clientLeft;
    const y = event.clientY - bounds.top - waterfall.clientTop;
    const { left, right, top, bottom, cellWidth, cellHeight, index, from } = waterfallGrid;
    if (x < left || x >= right || y < top || y >= bottom) return;
    const frame = index - Math.floor((y - top) / cellHeight);
    const bin = from + Math.floor((x - left) / cellWidth);
    inspectWaterfallCell(frame, bin);
  });

  frequency.addEventListener("input", () => {
    if (!frames.length || panel.hidden || !hasTimeline()) return;
    inspectWaterfallCell(slider.valueAsNumber - 1, frequency.valueAsNumber);
  });

  play.addEventListener("click", () => {
    if (timer) {
      pause();
      return;
    }
    selectedCell = undefined;
    const lastTimestamp = frames.at(-1).ts;
    if (slider.valueAsNumber === frames.length) slider.value = 1;
    play.textContent = "Pause";
    timer = setInterval(() => {
      const next = frames[slider.valueAsNumber];
      if (!next || next.ts > lastTimestamp || panel.hidden || document.hidden) {
        pause();
        return;
      }
      slider.value = slider.valueAsNumber + 1;
      draw();
    }, 550);
    draw();
  });

  get("radio-range").addEventListener("submit", event => {
    event.preventDefault();
    if (!frames.length) return;
    const from = get("radio-low").valueAsNumber;
    const until = get("radio-high").valueAsNumber;
    const bins = frames[0].bins.length;
    const low = clamp(Math.ceil((from - data.start_mhz) / data.step_mhz - 1e-7), 0, bins - 1);
    const high = clamp(Math.floor((until - data.start_mhz) / data.step_mhz + 1e-7), 0, bins - 1);
    if (!Number.isFinite(from) || !Number.isFinite(until) || until < mhz(0) || from > mhz(bins - 1) || high <= low) {
      feedback.textContent = "Select a range containing at least two spectrum bins.";
      return;
    }
    setRange(low, high);
  });

  for (const [button, sign] of [["radio-pan-left", -1], ["radio-pan-right", 1]]) {
    get(button).addEventListener("click", () => {
      const [from, until] = selectedRange();
      const width = until - from;
      const next = clamp(from + sign * Math.max(1, Math.round(width / 4)), 0, frames[0].bins.length - width - 1);
      setRange(next, next + width);
    });
  }

  get("radio-colors").addEventListener("submit", event => {
    event.preventDefault();
    if (!(darkInput.valueAsNumber < brightInput.valueAsNumber)) {
      feedback.textContent = "Set the bright level above the dark level.";
      return;
    }
    displayScale = [darkInput.valueAsNumber, brightInput.valueAsNumber];
    feedback.textContent = "";
    draw();
  });

  thresholdInput.addEventListener("change", () => {
    if (!thresholdInput.reportValidity() || !Number.isFinite(thresholdInput.valueAsNumber)) return;
    activeThreshold = thresholdInput.valueAsNumber;
    draw();
  });

  function downloadRadioFile(blob, filename) {
    const href = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = href;
    link.download = filename;
    link.click();
    setTimeout(() => URL.revokeObjectURL(href), 1000);
  }

  evidenceExport.addEventListener("click", async () => {
    if (!key || panel.hidden || !data || data.temporary || evidenceExport.disabled) return;
    const filters = query();
    filters.delete("latest");
    const selection = filters.toString();
    const source = filters.get("source");
    const sessionKey = key;
    const current = () => {
      const view = query();
      return sessionKey === key && !panel.hidden && !data?.temporary && ["source", "since", "until"].every(field => view.get(field) === filters.get(field));
    };
    evidenceExport.disabled = true;
    evidenceStatus.textContent = "Preparing radio evidence…";
    try {
      const response = await apiResponse(`radio/evidence?${selection}`);
      const blob = await response.blob();
      if (!current()) return;
      downloadRadioFile(blob, `overwatch-${source}-radio-evidence.json`);
      evidenceStatus.textContent = "Radio evidence download started.";
    } catch (error) {
      if (current()) evidenceStatus.textContent = error.message === "radio-evidence-unavailable" ?
        "No radio evidence is available in this time range." : error.message;
    } finally {
      evidenceExport.disabled = false;
      if (!current()) evidenceStatus.textContent = "";
    }
  });

  get("radio-export").addEventListener("click", () => {
    pause();
    draw();
    if (!data || !frames.length || !canvases[0].width) return;
    const snapshot = document.createElement("canvas");
    const scale = Math.min(window.devicePixelRatio || 1, 2);
    const header = Math.round(90 * scale);
    const receiver = receiverMode();
    const charts = hasTimeline() ? canvases : canvases.slice(0, 1);
    snapshot.width = canvases[0].width;
    snapshot.height = header + charts.reduce((height, canvas) => height + canvas.height, 0);
    const context = snapshot.getContext("2d");
    context.fillStyle = "#101413";
    context.fillRect(0, 0, snapshot.width, snapshot.height);
    context.fillStyle = "#eee";
    context.font = `${15 * scale}px system-ui`;
    const heading = receiver ? `OVERWATCH · RTL-SDR RECEIVER ${data.temporary ? "PREVIEW" : "CAPTURE"} · UNCALIBRATED` :
      "OVERWATCH · SYNTHETIC SPECTRUM REPLAY";
    context.fillText(heading, 12 * scale, 25 * scale, snapshot.width - 24 * scale);
    context.font = `${11 * scale}px ui-monospace`;
    context.fillText(summary.textContent, 12 * scale, 46 * scale, snapshot.width - 24 * scale);
    context.fillText(legend.textContent, 12 * scale, 63 * scale, snapshot.width - 24 * scale);
    context.fillText(receiver ? `${data.recorded ? "History" : "Capture"} SHA-256 ${data.capture_sha256}` : `Fixture SHA-256 ${data.fixture_sha256}`, 12 * scale, 79 * scale, snapshot.width - 24 * scale);
    let top = header;
    for (const canvas of charts) {
      context.drawImage(canvas, 0, top);
      top += canvas.height;
    }
    const timestamp = frames[slider.valueAsNumber - 1].ts;
    snapshot.toBlob(blob => {
      if (!blob || panel.hidden) return;
      downloadRadioFile(blob, `overwatch-${receiver ? "receiver" : "synthetic"}-spectrum-${timestamp}.png`);
    }, "image/png");
  });

  function clearBinTable() {
    binTableState = undefined;
    binTable.caption.textContent = "";
    binReference.textContent = "";
    crossingWindow.textContent = "";
    binTable.tBodies[0].replaceChildren();
  }

  binValues.addEventListener("toggle", () => {
    if (binValues.open) draw();
    else clearBinTable();
  });
  slider.addEventListener("input", () => {
    if (selectedCell) inspectWaterfallCell(slider.valueAsNumber - 1, selectedCell.bin);
    else draw();
  });
  crossingsOnly.addEventListener("change", draw);
  for (const id of ["radio-band", "radio-compare", "radio-palette"]) get(id).addEventListener("change", draw);
  new ResizeObserver(draw).observe(panel);
  return {
    show(scenario, since, until) {
      const start = scenario.frames.findIndex(frame => frame.ts >= since);
      const end = scenario.frames.findLastIndex(frame => frame.ts <= until);
      if (start < 0 || start > end) {
        this.hide();
        return;
      }
      const changed = data !== scenario;
      const sameGrid = data?.source === scenario.source && data.start_mhz === scenario.start_mhz &&
        data.step_mhz === scenario.step_mhz && data.frames[0].bins.length === scenario.frames[0].bins.length;
      const sameRecording = sameGrid && data.recorded && scenario.recorded && scenario.source === "local";
      const selected = frames[slider.valueAsNumber - 1]?.ts;
      const followLatest = !timer && !selectedCell && slider.valueAsNumber === frames.length;
      if (changed) {
        const sourceChanged = data?.source !== scenario.source;
        data = scenario;
        const receiver = receiverMode();
        for (const control of replayOnly) control.hidden = !hasTimeline();
        thresholdInput.setAttribute("aria-label", `Occupancy threshold in ${powerUnit()}`);
        if (sourceChanged) {
          crossingsOnly.checked = false;
          for (const field of [darkInput, brightInput, thresholdInput]) {
            field.min = receiver ? -240 : -160;
            field.max = receiver ? 120 : 0;
          }
          const bins = scenario.frames[0].bins;
          displayScale = receiver ? [Math.max(-240, Math.floor(Math.min(...bins)) - 5),
            Math.min(120, Math.ceil(Math.max(...bins)) + 5)] : [-95, -45];
          activeThreshold = receiver ? Math.round((displayScale[0] + displayScale[1]) / 2) : -65;
          darkInput.value = displayScale[0];
          brightInput.value = displayScale[1];
          thresholdInput.value = activeThreshold;
        }
        if (!sameGrid) {
          preset.value = "all";
          rawRange = [0, scenario.frames[0].bins.length - 1];
          frequency.min = rawRange[0];
          frequency.max = rawRange[1];
          frequency.value = rawRange[0];
          get("radio-low").value = displayMHz(rawRange[0]);
          get("radio-high").value = displayMHz(rawRange[1]);
        }
      }
      if (changed || frameStart !== start || frameEnd !== end || !frames.length) {
        frames = scenario.frames.slice(start, end + 1);
        const retainedIndex = sameRecording && !followLatest ? frames.findIndex(frame => frame.ts === selected) : -1;
        if (retainedIndex >= 0 && selectedCell?.frame.ts === selected) {
          selectedCell.frame = frames[retainedIndex];
        }
        if (!changed || retainedIndex < 0 || frames.length < 2) pause();
        frameStart = start;
        frameEnd = end;
        slider.max = frames.length;
        slider.value = retainedIndex < 0 ? frames.length : retainedIndex + 1;
        play.disabled = frames.length < 2;
      }
      get("radio-title").textContent = data.temporary ? "RTL-SDR receiver preview" :
        receiverMode() ? (data.recorded ? "RTL-SDR receiver history" : "RTL-SDR receiver capture") : "Synthetic spectrum replay";
      panel.hidden = false;
      plot.hidden = false;
      get("radio-export").hidden = false;
      evidenceExport.hidden = !!data.temporary;
      play.hidden = !hasTimeline();
      draw();
    },
    monitorStatus(message) {
      if (monitor.textContent !== message) monitor.textContent = message;
      monitor.hidden = !message;
      if (message && panel.hidden) {
        get("radio-title").textContent = "RTL-SDR receiver";
        plot.hidden = true;
        get("radio-export").hidden = true;
        evidenceExport.hidden = true;
        play.hidden = true;
        panel.hidden = false;
      }
    },
    hide(clear = false) {
      panel.hidden = true;
      evidenceStatus.textContent = "";
      waterfallGrid = selectedCell = undefined;
      waterfallReading.textContent = "";
      binValues.open = false;
      clearBinTable();
      pause();
      frameRequest.hidden = true;
      frameRequest.textContent = "";
      if (clear) {
        crossingsOnly.checked = false;
        data = undefined;
        frames = [];
        summary.textContent = legend.textContent = feedback.textContent = "";
        monitor.textContent = "";
        monitor.hidden = true;
        for (const canvas of canvases) {
          canvas.width = 0;
          canvas.removeAttribute("aria-label");
        }
      }
    },
  };
})();
