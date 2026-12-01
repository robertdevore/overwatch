"use strict";

function createDashboardLayout({ api, isUnlocked, onChange }) {
  const container = document.getElementById("dashboard-panels");
  const dialog = document.getElementById("dashboard-layout-settings");
  const editor = document.getElementById("dashboard-layout-editor");
  const status = document.getElementById("dashboard-layout-status");
  const density = document.getElementById("layout-density");
  const motion = document.getElementById("layout-motion");
  const presetPicker = document.getElementById("layout-preset");
  const savedPicker = document.getElementById("layout-saved");
  const nameInput = document.getElementById("layout-name");
  const panelEditor = document.getElementById("layout-panels");
  const navigationStatus = document.getElementById("dashboard-navigation-status");
  const panels = new Map(Array.from(container.children, panel => [panel.id, panel]));
  const titles = new Map([...panels].map(([id, panel]) => [id, panel.querySelector("h2, summary").textContent]));
  const defaults = [...panels].map(([id, panel]) => ({
    id, visible: true, wide: panel.classList.contains("alerts-panel") || id === "observation-panel",
    expanded: panel.tagName !== "DETAILS",
  }));
  const presets = new Map([
    ["Operations", defaults],
    ["Wireless diagnostics", preset(["wifi-tools", "bluetooth-tools", "history-panel", "baseline-tools", "observation-panel", "module-panel", "alert-panel"], ["wifi-tools", "bluetooth-tools"])],
    ["Network administration", preset(["topology-tools", "router-tools", "asset-panel", "sensor-panel", "timeline-panel", "observation-panel", "module-panel", "alert-panel"], ["topology-tools", "router-tools"])],
    ["Radio analysis", preset(["radio-replay", "history-panel", "archive-tools", "observation-panel", "module-panel"], [])],
    ["Intelligence review", preset(["findings-panel", "alert-panel", "alert-history", "timeline-panel", "baseline-tools", "report-tools", "observation-panel"], ["alert-history", "baseline-tools"])],
    ["Minimal monitoring", preset(["module-panel", "alert-panel", "history-panel", "findings-panel"], [])],
  ]);
  let current = fresh();
  let revision = 0;
  let draft;
  let requestGeneration = 0;
  let pendingJump;

  function fresh() {
    return { density: "comfortable", motion: "system", panels: clonePanels(defaults), saved: [] };
  }

  function clonePanels(items) {
    return items.map(panel => ({ ...panel }));
  }

  function preset(order, opened) {
    const prioritized = order.map(id => defaults.find(panel => panel.id === id));
    const remaining = defaults.filter(panel => !order.includes(panel.id));
    return [...prioritized, ...remaining].map(panel => ({
      ...panel, visible: order.includes(panel.id), expanded: panel.expanded || opened.includes(panel.id),
    }));
  }

  function apply(preferences) {
    document.documentElement.dataset.density = preferences.density;
    document.documentElement.dataset.motion = preferences.motion;
    const nodes = [];
    for (const configuration of preferences.panels) {
      const panel = panels.get(configuration.id);
      panel.classList.toggle("layout-hidden", !configuration.visible);
      panel.classList.toggle("layout-wide", configuration.wide);
      panel.classList.toggle("layout-collapsed", panel.tagName !== "DETAILS" && !configuration.expanded);
      if (panel.tagName === "DETAILS") panel.open = configuration.visible && configuration.expanded;
      nodes.push(panel);
    }
    if (nodes.some((panel, index) => container.children[index] !== panel)) container.append(...nodes);
  }

  function restoreDraft() {
    draft = { ...current, panels: clonePanels(current.panels),
      saved: current.saved.map(layout => ({ name: layout.name, panels: clonePanels(layout.panels) })) };
    density.value = draft.density;
    motion.value = draft.motion;
    nameInput.value = "";
    renderSaved();
    renderPanels();
  }

  function renderSaved() {
    savedPicker.replaceChildren(...draft.saved.map((layout, index) => new Option(layout.name, index)));
    for (const id of ["layout-load-saved", "layout-delete-saved"]) {
      document.getElementById(id).disabled = !draft.saved.length;
    }
    savedPicker.disabled = !draft.saved.length;
  }

  function renderPanels(keepFocus) {
    const entries = draft.panels.map((panel, index) => {
      const row = document.createElement("div");
      row.className = "layout-panel-option";
      row.dataset.panelId = panel.id;
      const title = document.createElement("strong");
      title.textContent = titles.get(panel.id);
      row.append(title);
      for (const [field, label] of [["visible", "Show"], ["wide", "Full width"], ["expanded", "Expand"]]) {
        const caption = document.createElement("label");
        const input = document.createElement("input");
        input.type = "checkbox";
        input.checked = panel[field];
        input.setAttribute("aria-label", `${label} ${title.textContent}`);
        input.addEventListener("change", () => { panel[field] = input.checked; });
        caption.append(input, label);
        row.append(caption);
      }
      for (const [offset, titleAction, arrow] of [[-1, "up", "↑"], [1, "down", "↓"]]) {
        const control = document.createElement("button");
        control.type = "button";
        control.className = "secondary";
        control.dataset.move = titleAction;
        control.textContent = arrow;
        control.setAttribute("aria-label", `Move ${title.textContent} ${titleAction}`);
        const destination = index + offset;
        control.disabled = destination < 0 || destination >= draft.panels.length;
        control.addEventListener("click", () => {
          [draft.panels[index], draft.panels[destination]] = [draft.panels[destination], draft.panels[index]];
          renderPanels({ position: destination, direction: titleAction });
          status.textContent = `${title.textContent} moved to position ${destination + 1}.`;
        });
        row.append(control);
      }
      return row;
    });
    panelEditor.replaceChildren(...entries);
    if (keepFocus) {
      const row = entries[keepFocus.position];
      const button = row.querySelector(`[data-move="${keepFocus.direction}"]`);
      (button.disabled ? row.querySelector("button:not(:disabled)") : button).focus();
    }
  }

  async function load(editing = false) {
    const request = ++requestGeneration;
    if (editing) {
      status.textContent = "Loading saved layouts…";
      editor.inert = true;
    }
    try {
      const stored = await api("dashboard-layouts");
      if (!isUnlocked() || request !== requestGeneration) return;
      revision = stored.revision;
      current = stored.preferences ?? fresh();
      apply(current);
      if (editing && dialog.open) {
        restoreDraft();
        editor.inert = false;
        status.textContent = "";
      }
    } catch (error) {
      if (request === requestGeneration && editing && dialog.open) status.textContent = error.message;
    }
  }

  document.getElementById("dashboard-settings").addEventListener("click", () => {
    dialog.showModal();
    load(true);
  });

  presetPicker.replaceChildren(...[...presets.keys()].map(name => new Option(name)));
  document.getElementById("layout-load-preset").addEventListener("click", () => {
    draft.panels = clonePanels(presets.get(presetPicker.value));
    nameInput.value = "";
    renderPanels();
    status.textContent = `${presetPicker.value} loaded. Apply layout to save it.`;
  });
  document.getElementById("layout-load-saved").addEventListener("click", () => {
    const saved = draft.saved[savedPicker.value];
    draft.panels = clonePanels(saved.panels);
    nameInput.value = saved.name;
    renderPanels();
    status.textContent = `${saved.name} loaded. Apply layout to save it.`;
  });
  document.getElementById("layout-delete-saved").addEventListener("click", () => {
    const [removed] = draft.saved.splice(Number(savedPicker.value), 1);
    nameInput.value = "";
    renderSaved();
    status.textContent = `${removed.name} removed. Apply layout to save the change.`;
  });

  document.getElementById("layout-save").addEventListener("submit", async event => {
    event.preventDefault();
    const request = ++requestGeneration;
    const proposed = { ...draft, density: density.value, motion: motion.value, saved: [...draft.saved] };
    const name = nameInput.value.trim();
    if (name) {
      const index = proposed.saved.findIndex(saved => saved.name.toLowerCase() === name.toLowerCase());
      const saved = { name, panels: clonePanels(draft.panels) };
      if (index >= 0) proposed.saved[index] = saved;
      else if (proposed.saved.length < 8) proposed.saved.push(saved);
      else {
        status.textContent = "Remove a saved layout before adding another.";
        return;
      }
    }
    const submit = event.currentTarget.querySelector('button[type="submit"]');
    editor.inert = true;
    status.textContent = "Saving layout…";
    try {
      const saved = await api("dashboard-layouts", { revision, preferences: proposed });
      if (request !== requestGeneration || !isUnlocked()) return;
      current = saved.preferences;
      revision = saved.revision;
      apply(current);
      restoreDraft();
      status.textContent = "Layout saved.";
      onChange();
    } catch (error) {
      if (request === requestGeneration && dialog.open) status.textContent = error.message;
    } finally {
      if (request === requestGeneration && dialog.open) {
        editor.inert = false;
        submit.focus();
      }
    }
  });

  function jump(destination) {
    pendingJump = destination;
    navigationStatus.hidden = true;
  }

  function completeJump() {
    if (!pendingJump) return;
    const destination = pendingJump;
    pendingJump = undefined;
    const panel = panels.get(destination);
    if (!panel) {
      document.querySelector(".intro h1").focus();
      return;
    }
    if (panel.hidden) {
      navigationStatus.textContent = "This panel is unavailable for the selected source and time window.";
      navigationStatus.hidden = false;
      return;
    }
    panel.classList.remove("layout-hidden", "layout-collapsed");
    if (panel.tagName === "DETAILS") panel.open = true;
    const target = panel.querySelector("summary, h2");
    if (target.tagName !== "SUMMARY") target.tabIndex = -1;
    target.focus({ preventScroll: true });
    const reduceMotion = current.motion === "reduced" || window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    panel.scrollIntoView({ block: "start", behavior: reduceMotion ? "auto" : "smooth" });
  }

  function reset() {
    requestGeneration++;
    pendingJump = undefined;
    current = fresh();
    revision = 0;
    draft = undefined;
    dialog.close();
    editor.inert = false;
    panelEditor.replaceChildren();
    savedPicker.replaceChildren();
    nameInput.value = "";
    status.textContent = "";
    navigationStatus.hidden = true;
    apply(current);
  }

  apply(current);
  return { load, reset, jump, completeJump };
}
