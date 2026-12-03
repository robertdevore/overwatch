"use strict";

function createFindingVisuals({ time, inspect }) {
  const get = id => document.getElementById(id);
  const green = "#bcef87";
  const amber = "#ffcb82";
  const grey = "#adb9b1";
  const sourceNames = { local: "Live workstation", synthetic: "Synthetic replay", sensor: "Enrolled sensors", router: "Router telemetry" };
  const format = new Intl.NumberFormat(undefined, { maximumSignificantDigits: 5 });
  const number = value => format.format(value);
  const sourceLabel = (source, historical) => `${sourceNames[source]}${historical ? " playback" : ""}`;

  function chart(id, draw) {
    const container = get(`finding-${id}`);
    const canvas = get(`finding-${id}-chart`);
    const legend = get(`finding-${id}-legend`);
    const tooltip = get(`finding-${id}-tooltip`);
    let state;
    let points = [];

    function paint() {
      if (!state || canvas.clientWidth < 150) return;
      const width = canvas.clientWidth, height = canvas.clientHeight;
      const ratio = Math.min(2, window.devicePixelRatio || 1);
      canvas.width = Math.round(width * ratio);
      canvas.height = Math.round(height * ratio);
      const ctx = canvas.getContext("2d");
      if (!ctx) return;
      ctx.scale(ratio, ratio);
      ctx.font = "11px ui-monospace, monospace";
      points = draw(ctx, state, { left: 66, right: width - 13, top: 21, bottom: height - 31 });
    }

    function hit(event) {
      const rect = canvas.getBoundingClientRect();
      return points.findLast(point => Math.hypot(point.x - event.clientX + rect.left, point.y - event.clientY + rect.top) <= 8);
    }

    canvas.addEventListener("pointermove", event => {
      tooltip.textContent = hit(event)?.caption || "";
    });
    canvas.addEventListener("pointerleave", () => { tooltip.textContent = ""; });
    canvas.addEventListener("click", event => {
      const point = hit(event);
      if (point?.available) inspect(point.digest, true, state.source);
    });
    new ResizeObserver(paint).observe(canvas);

    return {
      show(data, caption) {
        state = data;
        tooltip.textContent = "";
        legend.textContent = caption;
        canvas.setAttribute("aria-label", caption);
        container.hidden = tooltip.hidden = false;
        paint();
      },
      clear() {
        state = undefined;
        points = [];
        container.hidden = tooltip.hidden = true;
        tooltip.textContent = legend.textContent = "";
        canvas.removeAttribute("aria-label");
        canvas.width = 0;
      },
    };
  }

  function horizontal(ctx, left, right, y, color, dashed = false) {
    ctx.strokeStyle = color;
    ctx.setLineDash(dashed ? [4, 4] : []);
    ctx.beginPath();
    ctx.moveTo(left, y);
    ctx.lineTo(right, y);
    ctx.stroke();
    ctx.setLineDash([]);
  }

  function marker(ctx, x, y, color, available, diamond = false) {
    ctx.beginPath();
    if (diamond) {
      ctx.moveTo(x, y - 6);
      ctx.lineTo(x + 6, y);
      ctx.lineTo(x, y + 6);
      ctx.lineTo(x - 6, y);
      ctx.closePath();
    } else {
      ctx.arc(x, y, 4, 0, 2 * Math.PI);
    }
    ctx.fillStyle = ctx.strokeStyle = color;
    if (available) ctx.fill(); else ctx.stroke();
  }

  function drawBaseline(ctx, { rows, mean, threshold, unit }, { left, right, top, bottom }) {
    const first = rows[0].ts, last = rows.at(-1).ts;
    const deltas = rows.map(row => row.value - mean);
    const magnitude = Math.max(threshold, ...deltas.map(Math.abs)) * 1.1;
    const mapY = value => bottom - (value + magnitude) * (bottom - top) / (2 * magnitude);
    for (const level of [-threshold, 0, threshold]) {
      const py = mapY(level);
      horizontal(ctx, left, right, py, level === 0 ? grey : amber, level !== 0);
      ctx.fillStyle = grey;
      ctx.fillText(number(level), 4, py + 4, left - 8);
    }
    ctx.fillStyle = grey;
    ctx.fillText(`Deviation (${unit})`, left, top - 9, right - left);
    ctx.textAlign = "center";
    ctx.fillText("Measurement time", (left + right) / 2, bottom + 24, right - left);
    if (right - left >= 155) {
      const shortTime = stamp => new Date(stamp * 1000).toLocaleTimeString();
      ctx.textAlign = "left";
      ctx.fillText(shortTime(first), left, bottom + 10, (right - left) / 2 - 4);
      ctx.textAlign = "right";
      ctx.fillText(shortTime(last), right, bottom + 10, (right - left) / 2 - 4);
    }
    return rows.map((row, i) => {
      const x = left + (row.ts - first) * (right - left) / Math.max(1, last - first);
      const y = mapY(deltas[i]);
      marker(ctx, x, y, row.target ? amber : green, true, row.target);
      return { ...row, x, y, available: true };
    });
  }

  function drawCorrelation(ctx, state, { left, right, top, bottom }) {
    const y = { related: top + 19, counter: (top + bottom) / 2, finding: bottom - 15 };
    for (const [lane, label] of [["related", "Related"], ["counter", "Counter"], ["finding", "Finding"]]) {
      horizontal(ctx, left, right, y[lane], "#35403a");
      ctx.fillStyle = grey;
      ctx.fillText(label, 4, y[lane] + 4, left - 9);
    }
    ctx.fillStyle = grey;
    ctx.fillText(`−${state.seconds}s`, left, bottom + 19);
    ctx.textAlign = "right";
    ctx.fillText("0s", right, bottom + 19);
    return state.rows.map(row => {
      const x = right - row.lag * (right - left) / state.seconds;
      marker(ctx, x, y[row.lane], row.lane === "related" ? green : amber, row.available, row.lane === "counter");
      return { ...row, x, y: y[row.lane] };
    });
  }

  const baseline = chart("baseline", drawBaseline);
  const correlation = chart("correlation", drawCorrelation);
  const table = get("finding-baseline-rows");
  const graphAnchor = get("correlation-anchor-label");
  const graphLinks = get("correlation-links");
  let anchorObservation;
  get("finding-correlation-anchor").addEventListener("click", () => {
    if (anchorObservation) inspect(anchorObservation.digest, true, anchorObservation.source);
  });

  function clearBaseline() {
    baseline.clear();
    table.replaceChildren();
  }

  function setBaseline(samples, score, historical) {
    if (!samples || !score) {
      clearBaseline();
      return;
    }
    const { mean, threshold } = score;
    const rows = [...samples.baseline, { ...samples.target, target: true }].sort((a, b) => a.ts - b.ts).map(row => ({
      ...row, caption: `${row.target ? "Finding" : "Baseline"} · ${time(row.ts)} · ${number(row.value)} ${samples.unit} · deviation ${number(row.value - mean)} ${samples.unit} · ${row.quality}`,
    }));
    const legend = `${sourceLabel(samples.source, historical)} · ${samples.sensor} / ${samples.subject} · ${samples.metric} · ${time(rows[0].ts)} – ${time(samples.target.ts)}. Deviation from the reproduced mean of ${number(mean)} ${samples.unit}. Dashed bounds ±${number(threshold)} ${samples.unit}. Circles are baseline readings. The diamond marks the finding.`;
    baseline.show({ source: samples.source, rows, mean, threshold, unit: samples.unit }, legend);
    table.replaceChildren(...rows.map((row, index) => {
      const tr = document.createElement("tr");
      const cell = document.createElement("td");
      const read = document.createElement("button");
      read.type = "button";
      read.className = "secondary";
      read.textContent = row.target ? "Finding observation" : `Baseline reading ${index + 1}`;
      read.addEventListener("click", () => inspect(row.digest, true, samples.source));
      cell.append(read);
      tr.append(cell);
      for (const text of [time(row.ts), `${number(row.value)} ${samples.unit}`, `${number(row.value - mean)} ${samples.unit}`, row.quality]) {
        const td = document.createElement("td");
        td.textContent = text;
        tr.append(td);
      }
      return tr;
    }));
  }

  function clearCorrelation() {
    anchorObservation = undefined;
    correlation.clear();
    graphAnchor.textContent = "";
    graphLinks.replaceChildren();
  }

  function drawRelationships(anchor, rows) {
    graphAnchor.textContent = `Finding · ${anchor.subject} · ${anchor.metric} · ${time(anchor.ts)}`;
    graphLinks.replaceChildren(...rows.map((row, index) => {
      const node = document.createElement("li");
      node.className = "correlation-node";
      node.dataset.relationship = row.lane;
      const label = document.createElement("p");
      label.id = `correlation-node-label-${index}`;
      label.textContent = `${row.lane === "counter" ? "Counterevidence" : "Related finding"} · ${row.caption}`;
      node.append(label);
      if (row.available) {
        const open = document.createElement("button");
        open.type = "button";
        open.className = "secondary";
        open.textContent = "Inspect observation";
        open.setAttribute("aria-describedby", label.id);
        open.addEventListener("click", () => inspect(row.digest, true, anchor.source));
        node.append(open);
      }
      return node;
    }));
  }

  function setCorrelation(result, historical) {
    if (!result || (!result.links.length && !result.contradictions.length)) {
      clearCorrelation();
      return;
    }
    const anchor = result.observation;
    anchorObservation = anchor;
    const rows = [
      ...result.links.map(link => ({ lane: "related", lag: link.lag_seconds, available: link.available, digest: link.digest,
        caption: `${link.subject} · ${link.metric} · ${link.relationship} · ${link.lag_seconds}s earlier · weight ${link.weight}` })),
      ...result.contradictions.map(link => ({ lane: "counter", lag: anchor.ts - link.ts, available: link.available, digest: link.digest,
        caption: `${link.subject} · ${link.reason} · ${time(link.ts)}` })),
    ];
    for (const row of rows) {
      if (!row.available) row.caption += " · Observation unavailable";
    }
    drawRelationships(anchor, rows);
    rows.push({ lane: "finding", lag: 0, available: true, digest: anchor.digest, caption: graphAnchor.textContent });
    const legend = `${sourceLabel(anchor.source, historical)} · ${anchor.sensor} / ${anchor.subject} · ${anchor.metric} · ${time(anchor.ts)}. ${result.links.length} related findings and ${result.contradictions.length} counterevidence readings in the recorded ${result.window_seconds}s lookback. Positions show timing. Hollow marks indicate unavailable observations.`;
    correlation.show({ rows, source: anchor.source, seconds: result.window_seconds }, legend);
  }

  return { setBaseline, clearBaseline, setCorrelation, clearCorrelation };
}
