"use strict";

function createActivityView({ names, time, inspect, inspectAsset }) {
  const get = id => document.getElementById(id);
  const panel = get("activity-view");
  const windowPicker = get("activity-window");
  const status = get("activity-status");
  const canvas = get("activity-chart");
  const table = get("activity-summary");
  const rows = get("activity-rows");
  const assetSection = get("activity-assets");
  const assetList = get("activity-asset-list");
  const motion = matchMedia("(prefers-reduced-motion: reduce)");
  const layers = [
    { id: "wifi", angle: -Math.PI * .75, color: "#bcef87" },
    { id: "bluetooth", angle: -Math.PI * .25, color: "#99d8ef" },
    { id: "network", angle: Math.PI * .25, color: "#ffcb82" },
    { id: "radio", angle: Math.PI * .75, color: "#dbbaf7" },
  ];
  const sources = { local: "Live workstation", synthetic: "Synthetic replay", sensor: "Enrolled sensors", router: "Router telemetry" };
  const binCount = 12;
  let snapshot;
  let marks = [];
  const shown = new Map();
  let frame;
  let message = "";

  function clear(text = "") {
    snapshot = undefined;
    message = text;
    shown.clear();
    canvas.width = 0;
    resetContent();
    status.textContent = message;
  }

  function update(params, module, readings, events, assets) {
    const source = params.get("source");
    snapshot = {
      source, module, readings, events, assets,
      since: Number(params.get("since") || 0),
      until: params.has("until") ? Number(params.get("until")) : null,
    };
    if (!table.contains(document.activeElement) && !assetList.contains(document.activeElement)) render();
  }

  function resetContent() {
    cancelAnimationFrame(frame);
    canvas.hidden = table.hidden = assetSection.hidden = true;
    rows.replaceChildren();
    assetList.replaceChildren();
    marks = [];
  }

  function render() {
    if (!panel.open) return;
    resetContent();
    if (!snapshot) {
      status.textContent = message;
      return;
    }

    const { source, module, readings, events, assets, since, until } = snapshot;
    const latestReplay = readings.length ? Math.max(...readings.map(row => row.ts)) : events[0]?.ts;
    const end = until ?? (source === "synthetic" && latestReplay ? latestReplay : Math.floor(Date.now() / 1000));
    const start = Math.min(end, Math.max(since, end - Number(windowPicker.value)));
    const inWindow = ts => ts >= start && ts <= end;
    status.textContent = `${sources[source]}${until === null ? "" : " playback"} · ${time(start)} – ${time(end)}`;

    const includedLayers = layers.filter(layer => !module || layer.id === module);
    let activity = false;
    for (const layer of includedLayers) {
      const samples = readings.filter(row => row.module === layer.id && inWindow(row.ts));
      const changes = events.filter(event => event.module === layer.id && inWindow(event.ts));
      const bins = Array.from({ length: binCount }, () => ({ count: 0, events: 0 }));
      const binAt = ts => Math.min(binCount - 1, Math.floor((end - ts) * binCount / Math.max(1, end - start)));
      for (const sample of samples) bins[binAt(sample.ts)].count++;
      for (const change of changes) bins[binAt(change.ts)].events++;
      const newest = samples.reduce((last, row) => !last || row.ts >= last.ts ? row : last, null);
      const change = changes[0];
      const latest = { sample: newest?.seq, change: change && `${change.kind}:${change.event_id}` };
      const prior = shown.get(layer.id);
      const pulseTime = Math.max(newest && prior?.sample !== latest.sample ? newest.ts : 0,
        change && prior?.change !== latest.change ? change.ts : 0);
      shown.set(layer.id, latest);
      marks.push({ ...layer, bins, pulseBin: pulseTime ? binAt(pulseTime) : -1 });
      const good = samples.filter(row => row.quality === "good").length;
      const tr = document.createElement("tr");
      for (const value of [names[layer.id], good, samples.length - good, changes.length]) {
        const td = document.createElement("td");
        td.textContent = value;
        tr.append(td);
      }
      const cell = document.createElement("td");
      if (newest) {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "secondary";
        button.textContent = `${newest.metric} · ${time(newest.ts)}`;
        button.addEventListener("click", () => inspect(newest.digest));
        cell.append(button);
      } else {
        cell.textContent = "Unavailable";
      }
      tr.append(cell);
      rows.append(tr);
      activity ||= samples.length > 0 || changes.length > 0;
    }

    for (const asset of assets.filter(asset => !module && asset.authorization !== "revoked" &&
      asset.last_verified_observation != null && inWindow(asset.last_verified_observation))) {
      const item = document.createElement("li");
      const button = document.createElement("button");
      button.type = "button";
      button.className = "secondary";
      button.textContent = `${asset.label} · ${time(asset.last_verified_observation)}`;
      button.addEventListener("click", () => inspectAsset(asset.id));
      item.append(button);
      assetList.append(item);
    }
    assetSection.hidden = !assetList.children.length;
    if (!activity) {
      status.textContent += " · No module activity in this window.";
      return;
    }
    if (readings.length >= 250 || events.length >= 250) status.textContent += " · Limited to the latest 250 observations and 250 events.";
    canvas.hidden = table.hidden = false;
    if (!marks.some(layer => layer.pulseBin >= 0) || document.hidden || motion.matches || document.documentElement.dataset.motion === "reduced") {
      draw();
    } else {
      const began = performance.now();
      function animate(now) {
        if (!panel.open || document.hidden || !canvas.getClientRects().length) return;
        const progress = Math.min(1, (now - began) / 850);
        draw(motion.matches || document.documentElement.dataset.motion === "reduced" ? 1 : progress);
        if (progress < 1 && !motion.matches && document.documentElement.dataset.motion !== "reduced") {
          frame = requestAnimationFrame(animate);
        }
      }
      frame = requestAnimationFrame(animate);
    }
  }

  function draw(progress = 1) {
    if (canvas.hidden || !panel.open) return;
    const width = canvas.clientWidth;
    const height = canvas.clientHeight;
    if (width <= 40 || height <= 40) return;
    const scale = Math.min(2, devicePixelRatio);
    const pixelsWide = Math.round(width * scale);
    const pixelsHigh = Math.round(height * scale);
    if (canvas.width !== pixelsWide) canvas.width = pixelsWide;
    if (canvas.height !== pixelsHigh) canvas.height = pixelsHigh;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.setTransform(scale, 0, 0, scale, width * scale / 2, height * scale / 2);
    ctx.clearRect(-width / 2, -height / 2, width, height);
    const edge = Math.min(width, height) / 2 - 20;

    function ring(x, y, radius) {
      ctx.beginPath();
      ctx.arc(x, y, radius, 0, 2 * Math.PI);
    }
    ctx.globalAlpha = 1;
    ctx.strokeStyle = "#46564e";
    for (const radius of [.25, .5, .75, 1]) {
      ring(0, 0, edge * radius);
      ctx.stroke();
    }
    ctx.font = "12px system-ui";
    ctx.textBaseline = "middle";
    ctx.textAlign = "center";
    for (const { id, angle, color, bins, pulseBin } of marks) {
      const x = Math.cos(angle);
      const y = Math.sin(angle);
      ctx.fillStyle = ctx.strokeStyle = color;
      ctx.globalAlpha = 1;
      ctx.fillText(names[id], x * (edge + 16), y * (edge + 16));
      bins.forEach(({ count, events }, index) => {
        if (!count && !events) return;
        const distance = edge * (.2 + .77 * index / (binCount - 1));
        const across = Math.min(7, 2 + Math.sqrt(count));
        ctx.globalAlpha = 1 - .48 * index / (binCount - 1);
        if (count) {
          ring(x * distance + 5 * y, y * distance - 5 * x, across);
          ctx.fill();
        }
        if (events) {
          ctx.save();
          ctx.translate(x * distance - 5 * y, y * distance + 5 * x);
          ctx.rotate(Math.PI / 4);
          ctx.lineWidth = 2;
          ctx.strokeRect(-3, -3, 6, 6);
          ctx.restore();
        }
        if (index === pulseBin && progress < 1) {
          ctx.globalAlpha = (1 - progress) * .7;
          ring(x * distance, y * distance, 5 + 22 * progress);
          ctx.stroke();
        }
      });
    }
    ctx.globalAlpha = 1;
  }

  panel.addEventListener("toggle", () => {
    if (panel.open) render();
    else cancelAnimationFrame(frame);
  });
  windowPicker.addEventListener("change", render);
  new ResizeObserver(() => draw()).observe(canvas);
  return { update, clear };
}
