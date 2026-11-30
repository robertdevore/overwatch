"use strict";

function createTopologyView(host) {
  let observer;
  let pendingFrame;

  function clear() {
    observer?.disconnect();
    cancelAnimationFrame(pendingFrame);
    host.replaceChildren();
  }

  function draw(data) {
    clear();
    const status = document.createElement("p");
    status.setAttribute("role", "status");
    const note = [];
    if (data.view === "router") note.push(`Snapshot ${time(data.snapshot_at)} · authorized scope ${data.scope}`);
    if (data.view === "registry") {
      note.push(`Registry as of ${time(data.as_of)} · ${data.scope || "all registered scopes"}`);
      if (data.as_of < data.dependency_history_from) note.push(`Dependency history begins ${time(data.dependency_history_from)}`);
    }
    if (data.truncated) note.push("Display limit reached. Choose an authorized scope to narrow the graph.");
    status.textContent = note.join(" · ");
    host.append(status);
    if (!data.nodes.length) {
      host.append(element("p", "No equipment in this view."));
      return;
    }

    const nodes = new Map(data.nodes.map(node => [node.id, node]));
    const children = new Map(data.nodes.map(node => [node.id, []]));
    const parents = new Map(data.nodes.map(node => [node.id, []]));
    const edges = data.edges.filter(edge => nodes.has(edge.from) && nodes.has(edge.to));
    for (const edge of edges) {
      children.get(edge.from).push(edge);
      parents.get(edge.to).push(edge);
    }

    const tiers = new Map();
    const queue = data.nodes.filter(node => parents.get(node.id).length === 0).map(node => node.id);
    const remaining = new Map(data.nodes.map(node => [node.id, parents.get(node.id).length]));
    for (const id of queue) {
      tiers.set(id, tiers.get(id) ?? 0);
      for (const edge of children.get(id)) {
        tiers.set(edge.to, Math.max(tiers.get(edge.to) ?? 0, tiers.get(id) + 1));
        remaining.set(edge.to, remaining.get(edge.to) - 1);
        if (remaining.get(edge.to) === 0) queue.push(edge.to);
      }
    }

    const legend = element("p", "Solid · operator confirmed   /   Dotted · router reported   /   Dashed · cache inferred", "topology-legend");
    const scroller = element("div", "", "topology-scroll");
    scroller.setAttribute("aria-label", "Network graph");
    scroller.setAttribute("role", "group");
    const graph = element("div", "", "topology-graph");
    const canvas = document.createElement("canvas");
    canvas.setAttribute("aria-hidden", "true");
    const lanes = new Map();
    const controls = new Map();
    const details = element("section", "", "topology-details");
    details.setAttribute("aria-label", "Topology inspection");
    const caption = element("p", "Select a node to inspect its status and relationships.");
    details.append(caption);

    function relationship(edge) {
      const upstream = nodes.get(edge.from);
      const dependent = nodes.get(edge.to);
      const heading = element("h3", `${upstream.label} → ${dependent.label}`);
      details.replaceChildren(heading, element("p", `${edge.certainty} · ${edge.evidence} · ${time(edge.recorded_at)}`));
      for (const target of [upstream, dependent]) {
        details.append(button(`Inspect ${target.label}`, () => inspect(target)));
      }
      heading.tabIndex = -1;
      heading.focus();
    }

    function inspect(node) {
      for (const [id, control] of controls) control.setAttribute("aria-pressed", String(id === node.id));
      const heading = element("h3", node.label);
      details.replaceChildren(heading, element("p", `${node.kind} · ${node.health} · ${node.origin}`));
      if (node.scope) details.append(element("p", `Scope ${node.scope}`));
      if (node.last_contact != null) details.append(element("p", `Last contact ${time(node.last_contact)}`));
      if (node.kind === "gateway") {
        const latency = node.latency_ms == null ? "unavailable" : `${node.latency_ms} ms`;
        const loss = node.loss_percent == null ? "unavailable" : `${node.loss_percent}%`;
        details.append(element("p", `Latency ${latency} · packet loss ${loss}`));
      }
      const links = element("ul");
      for (const edge of [...parents.get(node.id), ...children.get(node.id)]) {
        const item = element("li");
        const other = nodes.get(edge.from === node.id ? edge.to : edge.from);
        const direction = edge.from === node.id ? "Downstream" : "Upstream";
        item.append(button(`${direction} ${other.label} · ${edge.certainty}`, () => relationship(edge)));
        links.append(item);
      }
      details.append(links.children.length ? links : element("p", "No recorded relationships for this node."));
      details.append(button("Return to node in graph", () => controls.get(node.id).focus()));
      heading.tabIndex = -1;
      heading.focus();
    }

    for (const node of data.nodes) {
      const tier = tiers.get(node.id) ?? 0;
      if (!lanes.has(tier)) lanes.set(tier, element("div", "", "topology-lane"));
      const control = button("", () => inspect(node));
      control.classList.add("topology-node");
      control.setAttribute("aria-pressed", "false");
      control.append(element("strong", node.label), element("span", `${node.kind} · ${node.health}`));
      lanes.get(tier).append(control);
      controls.set(node.id, control);
    }

    graph.append(canvas, ...[...lanes].sort(([a], [b]) => a - b).map(([, lane]) => lane));
    scroller.append(graph);
    host.append(legend, scroller, details);

    function drawLines() {
      const bounds = graph.getBoundingClientRect();
      if (!bounds.width || !bounds.height) return;
      // Bound canvas memory for wide/deep registries and high-density screens.
      const scale = Math.min(window.devicePixelRatio || 1, 4096 / Math.max(bounds.width, bounds.height));
      canvas.width = Math.ceil(bounds.width * scale);
      canvas.height = Math.ceil(bounds.height * scale);
      const ctx = canvas.getContext("2d");
      if (!ctx) return;
      ctx.scale(scale, scale);
      const endpoints = new Map([...controls].map(([id, node]) => [id, node.getBoundingClientRect()]));
      ctx.lineWidth = 2;
      for (const edge of edges) {
        const left = endpoints.get(edge.from);
        const right = endpoints.get(edge.to);
        const start = left.right - bounds.left;
        const end = right.left - bounds.left;
        const y1 = left.top + left.height / 2 - bounds.top;
        const y2 = right.top + right.height / 2 - bounds.top;
        const bend = Math.max(10, (end - start) / 2);
        ctx.strokeStyle = edge.certainty === "confirmed" ? "#bcef87" : edge.certainty === "reported" ? "#9fc4e8" : "#ffcb82";
        ctx.setLineDash(edge.certainty === "confirmed" ? [] : edge.certainty === "reported" ? [2, 5] : [7, 5]);
        ctx.beginPath();
        ctx.moveTo(start, y1);
        ctx.bezierCurveTo(start + bend, y1, end - bend, y2, end, y2);
        ctx.stroke();
      }
    }

    observer = new ResizeObserver(() => {
      cancelAnimationFrame(pendingFrame);
      pendingFrame = requestAnimationFrame(drawLines);
    });
    observer.observe(graph);
  }

  return { draw, clear };
}
