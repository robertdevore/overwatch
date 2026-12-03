/* Chromium DevTools smoke test. Requires Node 22+ and a Chromium executable. */
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { execFileSync, spawn } from "node:child_process";
import { mkdtemp, readFile, realpath, rm } from "node:fs/promises";
import { once } from "node:events";
import { get } from "node:http";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { setTimeout as delay } from "node:timers/promises";

const [base, keyFile, dashboardMode] = process.argv.slice(2);
const temporaryRoot = await realpath(tmpdir());
const directory = await mkdtemp(join(temporaryRoot, "ow-"));
const browserEnvironment = { ...process.env, TMPDIR: temporaryRoot };
if (process.platform === "darwin") {
  // Keep Chromium's singleton socket on the same volume as the test profile.
  browserEnvironment.MAC_CHROMIUM_TMPDIR = temporaryRoot;
}
const browser = spawn(process.env.OVERWATCH_BROWSER, [
  "--headless", "--remote-debugging-port=0", "--disable-gpu",
  "--disable-background-networking", "--no-first-run", "--no-default-browser-check",
  // Chrome can still start external network jobs with background networking disabled.
  "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1",
  "--disable-component-update", "--user-data-dir=" + directory, "about:blank",
], { stdio: "ignore", env: browserEnvironment });
let connection;
let browserError;
browser.on("error", error => { browserError = error; });

async function until(check, attempts = 100) {
  for (let attempt = 0; attempt < attempts; attempt++) {
    const value = await check();
    if (value) return value;
    await delay(50);
  }
  throw new Error("Browser condition did not become true");
}

function probeStartupAsset(dashboard, asset) {
  return new Promise(resolve => {
    const started = performance.now();
    const report = result => resolve({ path: asset.path, elapsedMs: Math.round(performance.now() - started), ...result });
    const url = new URL(dashboard);
    url.pathname = asset.path;
    url.search = "";
    // Compare the stalled Chromium request with a new HTTP connection.
    const request = get(url, { agent: false, signal: AbortSignal.timeout(2000) }, response => {
      report({ status: response.statusCode });
      response.destroy();
    });
    request.on("error", error => report({ error: error.code ?? error.name }));
  });
}

function contrast(first, second) {
  const luminance = rgb => rgb.match(/\d+/g).slice(0, 3).map(component => {
    const srgb = Number(component) / 255;
    return srgb <= 0.04045 ? srgb / 12.92 : ((srgb + 0.055) / 1.055) ** 2.4;
  }).reduce((sum, channel, index) => sum + channel * [0.2126, 0.7152, 0.0722][index], 0);
  const [a, b] = [luminance(first), luminance(second)];
  return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
}

dashboard: try {
  // Give Chromium time to open a fresh profile on a busy host.
  const port = await until(async () => {
    if (browserError) throw browserError;
    if (browser.exitCode !== null || browser.signalCode !== null) {
      throw new Error(`Chromium exited before DevTools was ready (${browser.signalCode ?? browser.exitCode})`);
    }
    try {
      return (await readFile(join(directory, "DevToolsActivePort"), "utf8")).split("\n")[0];
    } catch { return null; }
  }, 400);
  const targets = await (await fetch(`http://127.0.0.1:${port}/json/list`, { signal: AbortSignal.timeout(5000) })).json();
  const page = targets.find(target => target.type === "page");
  assert.ok(page?.webSocketDebuggerUrl, "Chromium did not expose a DevTools page target");
  connection = new WebSocket(page.webSocketDebuggerUrl);
  await once(connection, "open", { signal: AbortSignal.timeout(10000) });
  let cursor = 0;
  const pending = new Map();
  const faults = [];
  const eventRequests = [];
  const dashboard = new URL(base);
  const dashboardUrl = dashboard.href;
  let navigation;
  const startupAssets = new Map();
  let trackingStartup = false;
  let liveStream;
  let liveBytes = 0;
  connection.addEventListener("message", event => {
    const message = JSON.parse(event.data);
    if (message.method === "Runtime.exceptionThrown") faults.push(message.params.exceptionDetails.text);
    if (trackingStartup && message.method === "Network.requestWillBeSent" &&
        message.params.type === "Document" && message.params.request.url === dashboardUrl) {
      navigation.requestId = message.params.requestId;
    } else if (trackingStartup && message.method === "Network.responseReceived" &&
               message.params.type === "Document" && message.params.response.url === dashboardUrl) {
      navigation.status = message.params.response.status;
    } else if (trackingStartup && message.method === "Network.loadingFailed" &&
               message.params.requestId === navigation.requestId) {
      navigation.error = message.params.errorText;
    }
    if (trackingStartup && message.method === "Network.requestWillBeSent" &&
        ["Script", "Stylesheet"].includes(message.params.type)) {
      const url = new URL(message.params.request.url);
      if (url.origin === dashboard.origin) {
        startupAssets.set(message.params.requestId, { path: url.pathname, type: message.params.type });
      }
    }
    const asset = trackingStartup && startupAssets.get(message.params?.requestId);
    if (asset) {
      if (message.method === "Network.responseReceived") asset.status = message.params.response.status;
      if (message.method === "Network.loadingFinished") asset.finished = true;
      if (message.method === "Network.loadingFailed") asset.error = message.params.errorText;
    }
    if (dashboardMode === "events") {
      if (message.method === "Network.requestWillBeSent") {
        eventRequests.push(new URL(message.params.request.url).pathname);
      } else if (message.method === "Network.responseReceived" &&
                 new URL(message.params.response.url).pathname === "/api/v1/events/stream") {
        liveStream = message.params;
      } else if (message.method === "Network.dataReceived" &&
                 message.params.requestId === liveStream?.requestId) {
        liveBytes += message.params.dataLength;
      }
    }
    if (message.id && pending.has(message.id)) {
      pending.get(message.id)(message);
      pending.delete(message.id);
    }
  });
  async function call(method, params = {}) {
    const id = ++cursor;
    let deadline;
    let response;
    try {
      response = await new Promise((resolve, reject) => {
        deadline = setTimeout(() => reject(new Error(`DevTools request timed out: ${method}`)), 10000);
        pending.set(id, resolve);
        connection.send(JSON.stringify({ id, method, params }));
      });
    } finally {
      clearTimeout(deadline);
      pending.delete(id);
    }
    if (response.error) throw new Error(response.error.message);
    return response.result;
  }
  async function evaluate(expression, awaitPromise = false) {
    const result = await call("Runtime.evaluate", { expression, returnByValue: true, awaitPromise });
    if (result.exceptionDetails) throw new Error(result.exceptionDetails.exception?.description ?? result.exceptionDetails.text);
    return result.result.value;
  }
  async function accessibleNode(selector) {
    return until(async () => {
      try {
        const { root } = await call("DOM.getDocument");
        const { nodeId } = await call("DOM.querySelector", { nodeId: root.nodeId, selector });
        if (!nodeId) return false;
        const { nodes: [node] } = await call("Accessibility.getPartialAXTree", { nodeId });
        return node;
      } catch (error) {
        if (error.message === "Could not find node with given id") return false;
        throw error;
      }
    });
  }
  async function checkBoundary(selector, surface) {
    const [border, background] = await evaluate(`[
      getComputedStyle(document.querySelector(${JSON.stringify(selector)})).borderTopColor,
      getComputedStyle(document.querySelector(${JSON.stringify(surface)})).backgroundColor,
    ]`);
    assert.ok(contrast(border, background) >= 3, `${selector} border contrasts with ${surface}`);
  }
  async function verifySensorRefreshPreservesFocus() {
    const original = await evaluate(`{
      const row = document.querySelector("#sensor-list [data-sensor-id=fixture-sensor]");
      window.sensorSummary = row.querySelector("summary");
      window.sensorSummary.focus();
      const label = window.sensorSummary.textContent;
      window.sensorSummary.textContent = "Waiting for the sensor refresh";
      document.getElementById("source").dispatchEvent(new Event("change"));
      label;
    }`);
    await until(() => evaluate(`window.sensorSummary.textContent === ${JSON.stringify(original)}`));
    assert.equal(await evaluate("document.activeElement === window.sensorSummary && window.sensorSummary.parentElement.open"), true);
  }
  await call("Runtime.enable");
  await call("Network.enable");
  async function loadLockedDashboard(method, params) {
    navigation = {};
    startupAssets.clear();
    trackingStartup = true;
    let readiness;
    try {
      const pageLoad = await call(method, params);
      if (pageLoad?.errorText) navigation.error = pageLoad.errorText;
      await until(async () => {
        if (navigation.error || navigation.status >= 400) throw new Error("Dashboard document request failed");
        readiness = await evaluate(`({
          windowState: document.readyState,
          unlock: !!document.getElementById("unlock"),
          locked: document.getElementById("workspace")?.hidden,
          initialized: !!document.documentElement.dataset.density,
        })`);
        if (readiness.windowState === "complete" &&
            [...startupAssets.values()].some(asset => asset.error || asset.status >= 400)) {
          throw new Error("Dashboard script or stylesheet request failed");
        }
        return navigation.status === 200 && readiness.unlock && readiness.locked && readiness.initialized && readiness.windowState === "complete";
      });
    } catch (error) {
      trackingStartup = false;
      const assets = [...startupAssets.values()].filter(asset => !asset.finished || asset.status >= 400);
      const waiting = assets.find(asset => !asset.status && !asset.error);
      const directProbe = waiting && dashboard.protocol === "http:" ? await probeStartupAsset(dashboard, waiting) : undefined;
      throw new Error(`Dashboard ${method} failed: ${JSON.stringify({
        status: navigation.status, networkError: navigation.error, readiness, assets, directProbe, scriptFaults: faults,
      })}`, { cause: error });
    } finally {
      trackingStartup = false;
    }
  }
  await loadLockedDashboard("Page.navigate", { url: dashboardUrl });
  await checkBoundary("#key", "body");
  const key = (await readFile(keyFile, "utf8")).trim();
  async function waitForUnlockState(check, action) {
    try {
      // The dashboard may still be inside its eight-second API request deadline.
      await until(() => evaluate(check), 200);
    } catch (error) {
      const state = await evaluate(`({
        locked: document.getElementById("workspace")?.hidden,
        error: document.getElementById("error")?.textContent,
        density: document.documentElement.dataset.density,
        requests: performance.getEntriesByType("resource").filter(entry => entry.name.includes("/api/v1/"))
          .slice(-12).map(entry => ({ path: new URL(entry.name).pathname, status: entry.responseStatus, durationMs: Math.round(entry.duration) })),
      })`);
      throw new Error(`Dashboard ${action} failed: ${JSON.stringify({ ...state, scriptFaults: faults })}`, { cause: error });
    }
  }
  async function saveCompactLayout() {
    await evaluate('document.getElementById("dashboard-settings").click()');
    await until(() => evaluate('document.querySelectorAll("#layout-panels .layout-panel-option").length === 17 && !document.getElementById("dashboard-layout-editor").inert'));
    assert.equal(await evaluate('document.getElementById("layout-preset").options.length'), 6);
    await evaluate('document.getElementById("layout-preset").value = "Minimal monitoring"; document.getElementById("layout-load-preset").click(); document.querySelector(`#layout-panels [data-panel-id="history-panel"] [data-move="up"]`).focus()');
    assert.equal(await evaluate('document.activeElement.dataset.move'), "up");
    await call("Input.dispatchKeyEvent", { type: "keyDown", key: " ", code: "Space", windowsVirtualKeyCode: 32 });
    await call("Input.dispatchKeyEvent", { type: "keyUp", key: " ", code: "Space", windowsVirtualKeyCode: 32 });
    await until(() => evaluate('document.querySelectorAll("#layout-panels .layout-panel-option")[1].dataset.panelId === "history-panel"'));
    await evaluate('document.getElementById("layout-density").value = "compact"; document.getElementById("layout-motion").value = "reduced"; document.getElementById("layout-name").value = "Field desk"; document.querySelectorAll(`#layout-panels [data-panel-id="history-panel"] input`)[1].click(); document.querySelectorAll(`#layout-panels [data-panel-id="findings-panel"] input`)[2].click(); document.getElementById("layout-save").requestSubmit()');
    await until(() => evaluate('document.getElementById("dashboard-layout-status").textContent === "Layout saved."'));
    assert.equal(await evaluate('document.documentElement.dataset.density'), "compact");
    assert.equal(await evaluate('document.getElementById("dashboard-panels").children[1].id'), "history-panel");
    assert.equal(await evaluate('document.getElementById("findings-panel").classList.contains("layout-collapsed")'), true);
    assert.equal(await evaluate('document.getElementById("history-panel").classList.contains("layout-wide")'), true);
    await evaluate('document.getElementById("dashboard-layout-settings").close()');
  }
  async function verifyReloadedLayout() {
    await loadLockedDashboard("Page.reload");
    await evaluate(`document.getElementById("key").value = ${JSON.stringify(key)}; document.getElementById("unlock").requestSubmit()`);
    await waitForUnlockState('!document.getElementById("workspace").hidden && document.documentElement.dataset.density === "compact"', "saved layout after reload");
    assert.equal(await evaluate('document.documentElement.dataset.motion'), "reduced");
    assert.equal(await evaluate('document.getElementById("radio-replay").classList.contains("layout-hidden")'), true);
    await evaluate('document.getElementById("dashboard-settings").click()');
    await until(() => evaluate('document.getElementById("layout-saved").options[0]?.text === "Field desk"'));
    await evaluate('document.getElementById("layout-load-saved").click(); document.getElementById("dashboard-layout-settings").close()');
  }
  await evaluate('document.getElementById("key").focus(); document.getElementById("key").value = "0".repeat(64); document.getElementById("unlock").requestSubmit()');
  await waitForUnlockState('!document.getElementById("error").hidden && document.getElementById("error").textContent === "Authorization required"', "invalid key rejection");
  assert.equal(await evaluate('document.activeElement.id'), "key");
  assert.equal(await evaluate('document.getElementById("workspace").hidden'), true);
  await evaluate(`document.getElementById("key").value = ${JSON.stringify(key)}; document.getElementById("unlock").requestSubmit()`);
  await waitForUnlockState('!document.getElementById("workspace").hidden', "unlock");
  async function verifyWindowsDiagnostics() {
    assert.equal(await evaluate('document.documentElement.dataset.dashboardAccess'), "read-only");
    await evaluate('document.getElementById("operational-diagnostics").open = true');
    await until(() => evaluate('document.getElementById("diagnostics-content").textContent.includes("Platform capabilities")'));
    const workstation = await evaluate(`Array.from(document.querySelectorAll("#diagnostics-content dt"))
      .find(term => term.textContent === "Workstation")?.nextElementSibling.textContent`);
    assert.equal(workstation, "Windows · x86_64");
    await evaluate('document.getElementById("operational-diagnostics").open = false');
  }
  async function verifyTimelineFilters() {
    await evaluate(`(() => {
      document.getElementById("timeline-filters").open = true;
      const form = document.getElementById("timeline-filter-form");
      form.elements.kind.value = "finding";
      form.elements.severity.value = "advisory";
      form.elements.subject.value = "lab-gateway";
      form.elements.metric.value = "signal";
      form.requestSubmit();
    })()`);
    await until(() => evaluate('document.getElementById("timeline-filter-status").textContent === "2 matching events." && document.querySelectorAll("#timeline .row button").length === 2'));
    const timelineLink = await accessibleNode("#timeline .row button");
    assert.match(timelineLink.name.value, /Inspect evidence for finding on lab-gateway at/);
    await evaluate('document.querySelector("#timeline .row button").click()');
    await until(() => evaluate('document.getElementById("evidence").open && document.getElementById("evidence-integrity").textContent === "Stored digest verified."'));
    assert.match(await evaluate('document.getElementById("evidence-summary").textContent'), /Synthetic replay.*lab-gateway/);
    await evaluate('document.getElementById("evidence").close(); document.getElementById("timeline-filter-form").reset(); document.getElementById("timeline-filters").open = false');
    await until(() => evaluate('document.getElementById("timeline-filter-status").hidden && document.querySelectorAll("#timeline .row").length > 2'));
  }
  if (dashboardMode === "registry-relationships") {
    const cutoff = Number(process.env.OVERWATCH_REGISTRY_CUTOFF);
    assert.ok(Number.isSafeInteger(cutoff) && cutoff > 0);
    await evaluate(`(() => {
      const source = document.getElementById("source");
      const stamp = new Date(${cutoff} * 1000);
      document.getElementById("until").value =
        new Date(stamp.getTime() - stamp.getTimezoneOffset() * 60000).toISOString().slice(0, 19);
      source.value = "router";
      source.dispatchEvent(new Event("change"));
    })()`);
    const review = 'button[aria-label^="Review "][aria-label*="left-wan"]';
    await until(() => evaluate(`document.querySelector(${JSON.stringify(review)}) !== null`));
    assert.equal(await evaluate('document.getElementById("source-status").textContent'), "Historical playback");
    await evaluate(`document.querySelector(${JSON.stringify(review)}).click()`);
    await until(() => evaluate('document.getElementById("review").open'));
    await evaluate('document.getElementById("finding-hypotheses").open = true');
    const selector = "#registry-relationships-list li";
    await until(() => evaluate(`document.querySelectorAll("${selector}").length === 3`));
    const rows = await evaluate(`Array.from(document.querySelectorAll("${selector}"), item => item.textContent)`);
    assert.match(rows[0], /verified-up.*Direct upstream dependency.*4s earlier/);
    assert.match(rows[1], /verified-peer.*Shared upstream/);
    assert.match(rows[2], /verified-leaf.*Same asset/);
    await evaluate(`document.querySelector("${selector} button").click()`);
    await until(() => evaluate('document.getElementById("evidence").open && document.getElementById("evidence-integrity").textContent === "Stored digest verified."'));
    assert.match(await evaluate('document.getElementById("evidence-summary").textContent'), /uplink-wan/);
    assert.deepEqual(faults, []);
    console.log("Chromium reviewed authorized historical dependencies and verified the linked observation");
    break dashboard;
  }
  if (dashboardMode === "timeline-filters") {
    await evaluate('const source = document.getElementById("source"); source.value = "synthetic"; source.dispatchEvent(new Event("change"))');
    await until(() => evaluate('document.getElementById("source-status").textContent === "Synthetic replay"'));
    await verifyTimelineFilters();
    assert.deepEqual(faults, []);
    console.log("Chromium narrowed the timeline, opened verified observation evidence, and reset the filters");
    break dashboard;
  }
  if (dashboardMode === "windows-diagnostics") {
    await verifyWindowsDiagnostics();
    assert.deepEqual(faults, []);
    console.log("Chromium identified the Windows x64 workstation in read-only diagnostics");
    break dashboard;
  }
  if (dashboardMode === "demo-workspace") {
    assert.equal(await evaluate('!document.getElementById("demo-workspace-notice").hidden'), true);
    assert.equal(await evaluate('document.getElementById("source").value'), "synthetic");
    await until(() => evaluate('document.getElementById("observation-count").textContent === "36"'));
    await evaluate('document.getElementById("dashboard-destination").value = "radio-replay"; document.getElementById("dashboard-navigation").requestSubmit()');
    await until(() => evaluate('!document.getElementById("waterfall").hidden && document.getElementById("radio-title").textContent === "Synthetic spectrum replay"'));
    await evaluate('document.getElementById("dashboard-destination").value = "sensor-panel"; document.getElementById("dashboard-navigation").requestSubmit()');
    await until(() => evaluate('!document.getElementById("sensor-panel").hidden && document.getElementById("sensor-list").textContent.includes("Fixture sensor")'));
    assert.match(await evaluate('document.querySelector("#sensor-list [data-sensor-id=demo-sensor] summary").textContent'), /Awaiting first contact/);
    assert.deepEqual(faults, []);
    console.log("Chromium rendered the isolated demo, spectrum replay and fixture sensor");
    break dashboard;
  }
  if (dashboardMode === "layout-reload") {
    await saveCompactLayout();
    await verifyReloadedLayout();
    assert.deepEqual(faults, []);
    console.log("Chromium restored a saved layout after reload and unlock");
    break dashboard;
  }
  if (dashboardMode === "wifi-shared-name") {
    await evaluate(`(() => {
      const source = document.getElementById("source");
      source.value = "local";
      source.dispatchEvent(new Event("change"));
      document.querySelector("#wifi-tools summary").click();
    })()`);
    await until(() => evaluate('Array.from(document.getElementById("wifi-link").options).some(option => option.value === "asset:wifi-east")'));
    await evaluate('const selected = document.getElementById("wifi-link"); selected.value = "asset:wifi-east"; selected.dispatchEvent(new Event("change"))');
    await until(() => evaluate('document.getElementById("wifi-shared-network-name")?.textContent.includes("West access point")'));
    assert.match(await evaluate('document.querySelector("#wifi-shared-network-name p").textContent'), /^Authorized fixture · Latest authorized observations across bands$/);
    assert.equal((await accessibleNode("#wifi-shared-network-name li button")).name.value, "Inspect West access point signal");
    await evaluate('document.querySelector("#wifi-shared-network-name li button").click()');
    await until(() => evaluate('document.getElementById("evidence").open && document.getElementById("evidence-body").textContent.includes("-59")'));
    await evaluate('document.getElementById("evidence").close()');
    execFileSync("./overwatch", ["wifi-ap-unbind", "wifi-west"], { stdio: "ignore", timeout: 15000, killSignal: "SIGKILL" });
    await evaluate('document.getElementById("wifi-link").dispatchEvent(new Event("change"))');
    await until(() => evaluate('!document.getElementById("wifi-shared-network-name") && document.getElementById("wifi-diagnostics").textContent.includes("East access point")'));
    assert.deepEqual(faults, []);
    console.log("Chromium surfaced a shared authorized Wi-Fi name and opened the peer signal evidence");
    break dashboard;
  }
  if (dashboardMode === "wifi-repeated-interruptions") {
    await evaluate(`(() => {
      const source = document.getElementById("source");
      source.value = "local";
      source.dispatchEvent(new Event("change"));
      document.querySelector("#wifi-tools summary").click();
    })()`);
    await until(() => evaluate('document.getElementById("wifi-diagnostics").textContent.includes("2 observed signal interruptions")'));
    assert.equal(await evaluate('document.getElementById("wifi-repeated-interruptions")'), null);
    execFileSync("python3", ["-c", `
import sqlite3, sys, time
from pathlib import Path
with sqlite3.connect(Path(sys.argv[1]) / "overwatch.sqlite") as database:
    database.execute("INSERT INTO audit(ts,action,subject) VALUES(?,'module-health:associated-signal-unavailable','wifi')", (int(time.time()),))
`, process.env.OVERWATCH_STATE], { stdio: "ignore", timeout: 10000 });
    await until(() => evaluate('document.querySelector("#wifi-repeated-interruptions summary")?.textContent === "3 observed interruptions within 15 minutes"'), 260);
    await evaluate('document.querySelector("#wifi-repeated-interruptions summary").click()');
    assert.equal(await evaluate('document.getElementById("wifi-repeated-interruptions").open'), true);
    assert.equal(await evaluate('document.querySelectorAll("#wifi-repeated-interruptions li").length'), 3);
    assert.deepEqual(faults, []);
    console.log("Chromium displayed the repeated Wi-Fi interruption window and its three recorded timestamps");
    break dashboard;
  }
  if (dashboardMode === "bluetooth-detection-history") {
    await evaluate(`(() => {
      const source = document.getElementById("source");
      source.value = "local";
      source.dispatchEvent(new Event("change"));
      document.querySelector("#bluetooth-tools summary").click();
    })()`);
    await until(() => evaluate('Array.from(document.getElementById("bluetooth-equipment").options).some(option => option.value === "speaker")'));
    await evaluate('const equipment = document.getElementById("bluetooth-equipment"); equipment.value = "speaker"; equipment.dispatchEvent(new Event("change"))');
    await until(() => evaluate('document.querySelector("#bluetooth-detection-history p")?.textContent === "1 detected · 3 without a match"'));
    const changes = await evaluate('Array.from(document.querySelectorAll("#bluetooth-detection-history li"), row => row.firstChild.textContent)');
    assert.match(changes[0], /No matching advertisement$/);
    assert.match(changes[1], /Advertisement detected$/);
    assert.equal(changes.length, 2);
    await evaluate('document.getElementById("bluetooth-check-connection").click()');
    await until(() => evaluate('!document.getElementById("bluetooth-check-connection").disabled && document.getElementById("bluetooth-connection-result").textContent.length > 0'), 180);
    const connectionLabel = await evaluate('document.getElementById("bluetooth-connection-result").textContent');
    assert.equal(connectionLabel, "CoreBluetooth does not recognize this registered identifier.");
    await evaluate('document.getElementById("bluetooth-check-signal").click()');
    const signalText = 'document.getElementById("bluetooth-signal-result").textContent';
    await until(() => evaluate(`!document.getElementById("bluetooth-check-signal").disabled && !!${signalText}`), 230);
    assert.match(await evaluate(signalText), /^No matching advertisement during this scan/);
    await evaluate(`(() => {
      const originalFetch = window.fetch;
      let count = 0;
      window.fetch = (path, options) => {
        if (path !== "/api/v1/bluetooth-signal") return originalFetch(path, options);
        if (options.method !== "POST" || options.body !== '{"id":"speaker"}') throw new Error("Unscoped Bluetooth request");
        const sample = {ts: 1700000000 + count++, rssi_dbm: count === 1 ? -71 : -65};
        if (count === 2) window.fetch = originalFetch;
        return Promise.resolve(Response.json({schema:"overwatch.bluetooth-signal/v1", status:"ready", sample}));
      };
      document.getElementById("bluetooth-check-signal").click();
    })()`);
    await until(() => evaluate(`${signalText}.includes("Signal -71 dBm")`));
    await evaluate('document.getElementById("bluetooth-check-signal").click()');
    await until(() => evaluate(`${signalText}.includes("Signal -65 dBm") && ${signalText}.includes("6 dB stronger")`));
    await evaluate('document.querySelector("#bluetooth-detection-history li button:last-child").click()');
    await until(() => evaluate('document.getElementById("evidence").open && document.getElementById("evidence-body").textContent.includes("ble_seen")'));
    const reading = await evaluate('JSON.parse(document.getElementById("evidence-body").textContent)');
    assert.match(JSON.stringify(reading), /"value":0[,}]/);
    assert.deepEqual(faults, []);
    console.log("Chromium checked the registered connection and one-shot signal, compared fixture readings, and opened retained scan evidence");
    break dashboard;
  }
  if (["empty-radio-monitor", "failed-radio-monitor", "active-radio-monitor"].includes(dashboardMode)) {
    await evaluate(`(() => {
      const source = document.getElementById("source");
      const module = document.getElementById("module");
      source.value = "local";
      module.value = "radio";
      module.dispatchEvent(new Event("change"));
    })()`);
    await until(() => evaluate('!document.getElementById("radio-monitor-status").hidden'));
    const monitorStatus = await evaluate('document.getElementById("radio-monitor-status").textContent');
    if (dashboardMode === "active-radio-monitor") {
      await until(() => evaluate('!document.getElementById("radio-stop-monitor").hidden'));
      const frameRequest = 'document.getElementById("radio-frame-request").textContent';
      const expectedRequest = "Requested 100–100.1 MHz · Maximum bin width 25000 Hz · Requested gain 12.5 dB · Reported bin width 25000 Hz";
      assert.equal(await evaluate(frameRequest), expectedRequest);
      assert.equal((await accessibleNode("#radio-stop-monitor")).name.value, "Stop spectrum recording");
      await evaluate('document.getElementById("radio-stop-monitor").focus(); document.getElementById("radio-stop-monitor").click()');
      await until(() => evaluate('document.getElementById("radio-stop-result").textContent === "Stop requested."'));
      await until(() => evaluate('document.getElementById("radio-stop-monitor").hidden'));
      assert.equal(await evaluate("document.activeElement.id"), "radio-monitor-status");
      await evaluate(`(() => {
        const frameTime = document.getElementById("radio-frame").getAttribute("aria-valuetext").split(", ").at(-1);
        const stamp = new Date(frameTime);
        const cutoff = document.getElementById("until");
        cutoff.value = new Date(stamp.getTime() - stamp.getTimezoneOffset() * 60000).toISOString().slice(0, 19);
        cutoff.dispatchEvent(new Event("change"));
      })()`);
      await until(() => evaluate('document.getElementById("radio-monitor-status").hidden && !document.getElementById("radio-frame-request").hidden'));
      assert.equal(await evaluate(frameRequest), expectedRequest);
      await evaluate('document.getElementById("until").value = ""; const filter = document.getElementById("source"); filter.value = "synthetic"; filter.dispatchEvent(new Event("change"));');
      await until(() => evaluate('document.getElementById("radio-title").textContent === "Synthetic spectrum replay"'));
      assert.equal(await evaluate(frameRequest), "");
      assert.deepEqual(faults, []);
      console.log("Chromium requested a cooperative stop from the active Radio view");
      break dashboard;
    } else if (dashboardMode === "failed-radio-monitor") {
      assert.match(monitorStatus, /^Monitor idle · 0 retained frames · Last session: Capture failed at /);
    } else {
      assert.equal(monitorStatus, "Monitor idle · 0 retained frames");
    }
    assert.equal(await evaluate('document.getElementById("radio-plot").hidden && document.getElementById("radio-export").hidden'), true);
    assert.equal(await evaluate('document.getElementById("radio-stop-monitor").hidden'), true);
    assert.equal((await accessibleNode("#radio-monitor-status")).role.value, "status");
    assert.deepEqual(faults, []);
    console.log("Chromium exposed radio monitor diagnostics without a spectrum capture");
    break dashboard;
  }
  if (dashboardMode === "events") {
    await until(() => liveStream?.response.status === 200 && liveBytes > 0);
    assert.equal(liveStream.response.mimeType, "text/event-stream");
    const lastRefresh = eventRequests.filter(path => path === "/api/v1/modules").length;
    const bytesBeforeCommit = liveBytes;
    execFileSync("./overwatch", ["register", "browser-stream-fixture", "Stream fixture", "computer", "feed-lab"], { stdio: "ignore", timeout: 15000, killSignal: "SIGKILL" });
    await until(() => liveBytes > bytesBeforeCommit &&
      eventRequests.filter(path => path === "/api/v1/modules").length > lastRefresh);
    assert.equal(eventRequests.filter(path => path === "/api/v1/events/stream").length, 1);

    await evaluate(`(() => {
      const state = window.feedSwitch = { viewsAtRequest: [] };
      const fetchNow = window.fetch;
      window.fetch = (...args) => {
        const url = new URL(String(args[0]), location.href);
        if (url.searchParams.get("source") !== "synthetic") return fetchNow(...args);
        if (url.pathname === "/api/v1/observations" && !state.release) {
          return new Promise(resolve => { state.release = () => resolve(fetchNow(...args)); });
        }
        if (url.pathname === "/api/v1/events") {
          state.viewsAtRequest.push(document.getElementById("source-status").textContent);
        }
        return fetchNow(...args);
      };
      const source = document.getElementById("source");
      source.value = "synthetic";
      source.dispatchEvent(new Event("change"));
    })()`);
    await until(() => evaluate("typeof window.feedSwitch.release === 'function'"));
    await delay(150);
    assert.deepEqual(await evaluate("window.feedSwitch.viewsAtRequest"), []);
    await evaluate("window.feedSwitch.release()");
    await until(() => evaluate("window.feedSwitch.viewsAtRequest.length > 0"));
    assert.equal(await evaluate("window.feedSwitch.viewsAtRequest[0]"), "Synthetic replay");
    assert.deepEqual(faults, []);
    console.log("Chromium dashboard refreshed on an open event stream");
    break dashboard;
  }
  if (dashboardMode === "module-setting-refresh") {
    await evaluate(`(async () => {
      const fetchOriginal = window.fetch;
      const cached = await (await fetchOriginal("/api/v1/modules", { headers: { "X-Overwatch-Key": ${JSON.stringify(key)} } })).json();
      window.fetch = (input, options) => {
        const url = new URL(input, location.href);
        if (url.pathname === "/api/v1/module-intelligence" && options?.method === "POST") {
          return new Promise(resolve => {
            window.releaseModuleSetting = () => {
              window.fetch = fetchOriginal;
              resolve(fetchOriginal(input, options));
            };
          });
        }
        if (!options?.method && ["/api/v1/modules", "/api/v1/observations", "/api/v1/findings", "/api/v1/assets", "/api/v1/alerts", "/api/v1/timeline"].includes(url.pathname)) {
          return Promise.resolve(new Response(JSON.stringify(url.pathname === "/api/v1/modules" ? cached : [])));
        }
        return fetchOriginal(input, options);
      };
      const field = document.getElementById("intelligence-wifi");
      window.moduleSettingButton = field.closest(".row").querySelector("label + button");
      field.value = "deviation";
      window.moduleSettingButton.click();
      document.getElementById("observation-count").textContent = "Waiting for refresh";
      document.getElementById("source").dispatchEvent(new Event("change"));
    })()`);
    await until(() => evaluate('document.getElementById("observation-count").textContent !== "Waiting for refresh"'));
    assert.equal(await evaluate('document.getElementById("intelligence-wifi").closest(".row").querySelector("label + button") === window.moduleSettingButton && window.moduleSettingButton.disabled'), true);
    await evaluate('window.releaseModuleSetting()');
    await until(() => evaluate('document.getElementById("intelligence-wifi")?.value === "deviation" && !document.getElementById("intelligence-wifi").closest(".row").querySelector("label + button").disabled'));
    assert.deepEqual(faults, []);
    console.log("Chromium kept the module setting disabled until the save completed");
    break dashboard;
  }
  if (dashboardMode === "sensor-list-isolation") {
    await evaluate(`{
      const fetchOriginal = window.fetch;
      window.fetch = (input, options) => {
        const url = new URL(input, location.href);
        if (url.pathname === "/api/v1/findings" && url.searchParams.get("source") === "sensor") {
          return Promise.resolve(new Response(JSON.stringify({ error: "Fixture findings unavailable" }), { status: 503 }));
        }
        return fetchOriginal(input, options);
      };
      const source = document.getElementById("source");
      source.value = "sensor";
      source.dispatchEvent(new Event("change"));
    }`);
    await until(() => evaluate('document.getElementById("error").textContent === "Fixture findings unavailable"'));
    await until(() => evaluate('!document.getElementById("sensor-panel").hidden && document.getElementById("sensor-list").textContent.includes("Fixture sensor")'));
    await evaluate('const source = document.getElementById("source"); source.value = "local"; source.dispatchEvent(new Event("change"));');
    await until(() => evaluate('document.getElementById("sensor-panel").hidden && !document.getElementById("sensor-list").textContent.includes("Fixture sensor")'));
    assert.deepEqual(faults, []);
    console.log("Chromium kept the enrolled sensor list available during a failed history request");
    break dashboard;
  }
  if (dashboardMode === "availability-focus") {
    await call("Emulation.setFocusEmulationEnabled", { enabled: true });
    await evaluate(`(() => {
      const source = document.getElementById("source");
      source.value = "sensor";
      source.dispatchEvent(new Event("change"));
      document.getElementById("availability-matrix").open = true;
    })()`);
    await until(() => evaluate('document.querySelector("#availability-table [data-state=contact-overdue]") !== null'));
    await evaluate(`(() => {
      const original = window.fetch;
      window.fetch = async (input, options) => {
        const url = new URL(input, location.href);
        if (url.pathname !== "/api/v1/availability-history") return original(input, options);
        window.fetch = original;
        const response = await original(input, options);
        const update = await response.json();
        const cell = update.rows.find(row => row.sensor === "fixture-sensor").cells.find(cell => cell.state === "contact-overdue");
        cell.state = "contact-restored";
        return new Promise(resolve => { window.releaseAvailability = () => resolve(Response.json(update)); });
      };
      const originalNow = performance.now;
      performance.now = () => originalNow.call(performance) + 16000;
      try {
        window.availabilityUpdate = availabilityMatrix.load(query(), document.getElementById("module").value);
      } finally {
        delete performance.now;
      }
    })()`);
    await until(() => evaluate('typeof window.releaseAvailability === "function"'));
    await evaluate(`(async () => {
      const current = document.querySelector("#availability-table [data-state=contact-overdue]");
      current.focus();
      window.releaseAvailability();
      await window.availabilityUpdate;
    })()`, true);
    assert.equal(await evaluate('document.activeElement.dataset.state'), "contact-overdue");
    await evaluate('document.querySelector("#availability-matrix summary").focus()');
    await until(() => evaluate('document.querySelector("#availability-table [data-state=contact-restored]") !== null'));
    assert.equal(await evaluate('document.activeElement === document.querySelector("#availability-matrix summary")'), true);
    assert.deepEqual(faults, []);
    console.log("Chromium applied refreshed availability evidence after keyboard focus left the matrix");
    break dashboard;
  }
  if (dashboardMode === "availability-isolation") {
    const matrix = "#availability-matrix";
    await evaluate(`document.querySelector(${JSON.stringify(matrix)}).open = true`);
    await until(() => evaluate('document.getElementById("availability-status").textContent.startsWith("Registered Bluetooth")'));
    await evaluate(`(() => {
      const original = window.fetch;
      window.fetch = (input, options) => {
        const url = new URL(input, location.href);
        if (url.pathname === "/api/v1/findings" && url.searchParams.get("source") === "sensor") {
          return Promise.resolve(new Response(JSON.stringify({ error: "Fixture findings unavailable" }), { status: 503 }));
        }
        return original(input, options);
      };
      const source = document.getElementById("source");
      source.value = "sensor";
      source.dispatchEvent(new Event("change"));
    })()`);
    await until(() => evaluate('document.getElementById("error").textContent === "Fixture findings unavailable"'));
    await until(() => evaluate('document.querySelector("#availability-table [data-state=contact-overdue]") !== null'));
    await evaluate('document.querySelector("#availability-table [data-state=contact-overdue]").click()');
    await until(() => evaluate('document.getElementById("evidence").open && document.getElementById("evidence-integrity").textContent === "Stored digest verified."'));
    assert.match(await evaluate('document.getElementById("evidence-summary").textContent'), /fixture-sensor/);
    assert.deepEqual(faults, []);
    console.log("Chromium retained availability evidence during a failed findings request");
    break dashboard;
  }
  if (["sensor-empty-state", "sensor-empty-state-overload"].includes(dashboardMode)) {
    await evaluate('const source = document.getElementById("source"); source.value = "sensor"; source.dispatchEvent(new Event("change"));');
    const row = '#sensor-list [data-sensor-id="never-contacted"]';
    await until(() => evaluate(`document.querySelector(${JSON.stringify(row)}) && document.getElementById("source-status").textContent === "Enrolled sensors"`));
    const overload = dashboardMode === "sensor-empty-state-overload";
    if (overload) {
      await evaluate(`(() => {
        const original = window.fetch;
        window.sensorDisclosureAttempts = 0;
        window.fetch = (path, options) => {
          const url = new URL(path, location.href);
          if (url.pathname === "/api/v1/observations" && url.searchParams.get("sensor") === "never-contacted") {
            window.sensorDisclosureAttempts++;
            if (window.sensorDisclosureAttempts === 1) {
              return Promise.resolve(new Response(null, { status: 503, headers: { "Retry-After": "6" } }));
            }
            window.fetch = original;
          }
          return original(path, options);
        };
      })()`);
    }
    await evaluate(`(async () => {
      const details = document.querySelector(${JSON.stringify(row)});
      const panel = document.getElementById("sensor-panel");
      const toggled = new Promise(resolve => details.addEventListener("toggle", resolve, { once: true }));
      // The disclosure event is deferred and can arrive during a presentation change.
      panel.hidden = true;
      details.querySelector("summary").click();
      await toggled;
      panel.hidden = false;
    })()`, true);
    try {
      // The dashboard gives this read eight seconds, including any Retry-After delay.
      await until(() => evaluate(`document.querySelector(${JSON.stringify(row + " [role=status]")})?.textContent === "No retained observations for this sensor."`), 200);
    } catch (error) {
      const detail = await evaluate(`({
        open: document.querySelector(${JSON.stringify(row)})?.open,
        status: document.querySelector(${JSON.stringify(row + " [role=status]")})?.textContent,
        source: document.getElementById("source").value,
        attemptsDuringOverload: window.sensorDisclosureAttempts,
        requests: performance.getEntriesByType("resource").filter(entry => entry.name.includes("never-contacted"))
          .map(entry => ({ status: entry.responseStatus, durationMs: Math.round(entry.duration) })),
      })`);
      throw new Error(`Unseen sensor disclosure failed: ${JSON.stringify({ ...detail, faults })}`, { cause: error });
    }
    assert.deepEqual(faults, []);
    if (overload) {
      assert.equal(await evaluate("window.sensorDisclosureAttempts"), 2);
      console.log("Chromium loaded an opened sensor's empty state after a bounded overload retry");
    } else {
      console.log("Chromium loaded an opened sensor's empty state across a presentation change");
    }
    break dashboard;
  }
  if (dashboardMode === "radio-activity-report") {
    await evaluate('document.getElementById("report-tools").open = true');
    await until(() => evaluate('document.querySelector("#report-type option[value=radio]") !== null'));
    await evaluate('document.getElementById("report-type").value = "radio"; document.getElementById("generate-report").requestSubmit()');
    await until(() => evaluate('document.getElementById("report-preview").textContent.includes("4 bin appearances and 3 disappearances across 6 sampled pairs")'));
    assert.match(await evaluate('document.getElementById("report-preview").textContent'), /One gap exceeded 15s/);
    await evaluate('document.querySelector("#report-preview details summary").click()');
    assert.equal(await evaluate('document.querySelector("#report-preview details").open'), true);
    assert.match(await evaluate('document.querySelector("#report-preview details").textContent'), /100\.000000 MHz · 3 observed appearances/);
    assert.equal(await evaluate('document.querySelectorAll("#report-preview details li ul li").length'), 2);
    assert.deepEqual(faults, []);
    console.log("Chromium displayed repeated radio appearances and their retained evidence references");
    break dashboard;
  }
  if (dashboardMode === "start-radio-recording") {
    await evaluate('document.getElementById("module").value = "radio"; document.getElementById("module").dispatchEvent(new Event("change"))');
    await until(() => evaluate('!document.getElementById("radio-record-controls").hidden && !document.querySelector("#radio-record-form button").disabled'));
    await evaluate(`(() => {
      document.getElementById("radio-preview-controls").open = true;
      const receiver = document.getElementById("radio-preview-form");
      receiver.elements.low_hz.value = "100000000";
      receiver.elements.high_hz.value = "100100000";
      receiver.elements.max_bin_hz.value = "25000";
      const recording = document.getElementById("radio-record-form");
      recording.elements.interval_seconds.value = "10";
      recording.elements.frames.value = "2";
      recording.querySelector("button").click();
    })()`);
    assert.equal(await evaluate('document.getElementById("radio-record-result").textContent'), "Enter a fixed tuner gain to start a recording.");
    await evaluate('document.getElementById("radio-preview-form").elements.gain.value = "12.5"; document.querySelector("#radio-record-form button").click()');
    await until(() => evaluate('document.getElementById("radio-record-result").textContent === "Spectrum recording started."'));
    await until(() => evaluate('document.getElementById("radio-monitor-status").textContent.includes("Recording spectrum")'));
    assert.equal(await evaluate('!document.getElementById("radio-stop-monitor").hidden'), true);
    assert.deepEqual(faults, []);
    console.log("Chromium started an opted-in finite spectrum recording from the current Radio view");
    break dashboard;
  }
  if (dashboardMode === "clear-radio-history") {
    await evaluate('document.getElementById("module").value = "radio"; document.getElementById("module").dispatchEvent(new Event("change"))');
    await until(() => evaluate('!document.getElementById("radio-clear-history").hidden'));
    const initial = await evaluate('document.getElementById("radio-monitor-status").textContent');
    await evaluate('document.getElementById("radio-clear-history").click()');
    assert.equal((await accessibleNode("#radio-clear-dialog")).role.value, "dialog");
    assert.equal(await evaluate('document.activeElement.textContent'), "Cancel");
    await call("Input.dispatchKeyEvent", { type: "keyDown", key: "Escape", code: "Escape", windowsVirtualKeyCode: 27 });
    await call("Input.dispatchKeyEvent", { type: "keyUp", key: "Escape", code: "Escape", windowsVirtualKeyCode: 27 });
    await until(() => evaluate('!document.getElementById("radio-clear-dialog").open'));
    assert.equal(await evaluate('document.getElementById("radio-monitor-status").textContent'), initial);
    await evaluate('document.getElementById("radio-clear-history").click()');
    await evaluate('document.querySelector("#radio-clear-dialog button[value=delete]").click()');
    await until(() => evaluate('document.getElementById("radio-clear-result").textContent === "Retained spectrum history deleted."'));
    await until(() => evaluate('document.getElementById("radio-monitor-status").textContent.includes("0 retained frames")'));
    assert.equal(await evaluate('document.getElementById("radio-clear-history").hidden'), true);
    assert.equal(await evaluate('document.getElementById("radio-title").textContent'), "RTL-SDR receiver capture");
    assert.deepEqual(faults, []);
    console.log("Chromium canceled and confirmed retained spectrum history deletion");
    break dashboard;
  }
  if (dashboardMode === "radio-noise-report") {
    await evaluate('document.getElementById("report-tools").open = true');
    await until(() => evaluate('document.querySelector("#report-type option[value=radio]") !== null'));
    await evaluate('document.getElementById("report-type").value = "radio"; document.getElementById("generate-report").requestSubmit()');
    const selector = '#report-preview details:has(h5)';
    await until(() => evaluate(`document.querySelector(${JSON.stringify(selector)})?.querySelector("summary").textContent === "Sustained higher noise floor"`));
    await evaluate(`document.querySelector(${JSON.stringify(selector)}).querySelector("summary").click()`);
    assert.match(await evaluate(`document.querySelector(${JSON.stringify(selector)}).textContent`), /Reference median -95\.00 relative-dB · Recent median -91\.00 relative-dB/);
    assert.equal(await evaluate(`document.querySelector(${JSON.stringify(selector)}).querySelectorAll("li").length`), 11);
    assert.deepEqual(faults, []);
    console.log("Chromium displayed verified reference and recent noise-floor frames");
    break dashboard;
  }
  if (dashboardMode === "radio-preview") {
    await evaluate('const modulePicker = document.getElementById("module"); modulePicker.value = "radio"; modulePicker.dispatchEvent(new Event("change"));');
    await until(() => evaluate('!document.getElementById("radio-preview-controls").hidden && !document.getElementById("radio-replay").hidden'));
    await evaluate(`(() => {
      document.getElementById("radio-preview-controls").open = true;
      const form = document.getElementById("radio-preview-form");
      form.elements.low_hz.value = "100000000";
      form.elements.high_hz.value = "100100000";
      form.elements.max_bin_hz.value = "25000";
      form.elements.gain.value = "12.5";
      form.requestSubmit();
    })()`);
    await until(() => evaluate('document.getElementById("radio-title").textContent === "RTL-SDR receiver preview"'));
    assert.equal(await evaluate('document.getElementById("radio-evidence-export").hidden'), true);
    assert.match(await evaluate('document.getElementById("radio-frame-request").textContent'), /12\.5 dB/);
    await evaluate('document.getElementById("radio-bin-values").open = true');
    await until(() => evaluate('document.getElementById("radio-bin-table").tBodies[0].rows.length === 4'));
    await evaluate('document.getElementById("radio-preview-clear").click()');
    await until(() => evaluate('document.getElementById("radio-title").textContent === "RTL-SDR receiver" && document.getElementById("radio-plot").hidden'));
    await evaluate('document.getElementById("source").value = "synthetic"; document.getElementById("source").dispatchEvent(new Event("change"));');
    await until(() => evaluate('document.getElementById("radio-title").textContent === "Synthetic spectrum replay" && document.getElementById("radio-preview-controls").hidden'));
    assert.deepEqual(faults, []);
    console.log("Chromium tuned, discarded, and isolated a temporary RTL-SDR spectrum using a simulated driver");
    break dashboard;
  }
  if (dashboardMode === "sensor-refresh") {
    await evaluate('const source = document.getElementById("source"); source.value = "sensor"; source.dispatchEvent(new Event("change"))');
    await until(() => evaluate('!!document.querySelector("#sensor-list [data-sensor-id=fixture-sensor] summary")'));
    await evaluate('document.querySelector("#sensor-list [data-sensor-id=fixture-sensor]").open = true');
    await verifySensorRefreshPreservesFocus();
    assert.deepEqual(faults, []);
    console.log("Chromium retained focus and the open sensor details through a refreshed label");
    break dashboard;
  }
  if (dashboardMode === "packwrite") {
    async function download(format, folder) {
      const path = join(directory, folder);
      const extension = format === "html" ? "html" : "json";
      await call("Browser.setDownloadBehavior", { behavior: "allow", downloadPath: path });
      await evaluate(`document.getElementById("report-format").value = ${JSON.stringify(format)}; document.getElementById("export-report").click()`);
      const contents = await until(async () => {
        try {
          return await readFile(join(path, `overwatch-${format}.${extension}`), "utf8");
        } catch (error) {
          if (error.code !== "ENOENT") throw error;
          return null;
        }
      });
      return format === "html" ? contents : JSON.parse(contents);
    }

    await evaluate('const source = document.getElementById("source"); source.value = "synthetic"; source.dispatchEvent(new Event("change"))');
    await until(() => evaluate('document.getElementById("source-status").textContent === "Synthetic replay"'));
    await evaluate('document.querySelector("#report-tools summary").click()');
    await until(() => evaluate('document.getElementById("report-type").options.length === 12'));
    await evaluate('document.getElementById("report-type").value = "daily"; document.getElementById("generate-report").requestSubmit()');
    await until(() => evaluate('document.getElementById("report-preview").textContent.includes("36 measurements")'));
    const manualBundle = await download("bundle", "manual-bundle");
    const manual = await download("packwrite", "manual");
    const printable = await download("html", "manual-printable");
    assert.match(printable, /<h1>Daily Environmental Briefing<\/h1>/);
    assert.match(printable, /@media print/);
    assert.ok(printable.includes(`Report SHA-256 ${manualBundle.digest}</small>`));
    assert.equal(manual.files.length, 8);
    assert.match(manual.files.find(file => file.path === "agent/MASTER.md").content, /- Source synthetic/);
    assert.ok(manual.files.find(file => file.path === "agent/MASTER.md").content.includes(`- Report SHA-256 ${manualBundle.digest}\n`));
    await evaluate(`(() => {
      const original = window.fetch;
      window.fetch = (input, options) => {
        const url = new URL(input, location.href);
        if (url.pathname !== "/api/v1/reports" || !url.searchParams.has("format")) return original(input, options);
        window.fetch = original;
        return Promise.resolve(new Response(null, { status: 412 }));
      };
      document.getElementById("export-report").click();
    })()`);
    await until(() => evaluate('document.getElementById("report-status").textContent.includes("Generate the report again")'));
    assert.equal(await evaluate('document.getElementById("export-report").disabled'), true);
    assert.equal(await evaluate('document.querySelector(\'#report-format option[value="bundle-observations"]\').disabled'), true);
    await evaluate('document.getElementById("report-type").value = "evidence"; document.getElementById("generate-report").requestSubmit()');
    await until(() => evaluate('document.querySelector("#report-preview h3")?.textContent === "Evidence Review"'));
    const attached = await download("bundle-observations", "observations");
    const replay = JSON.parse(attached.payload_json);
    assert.equal(replay.source, "synthetic");
    assert.ok(replay.observation_evidence.records.length);

    await until(() => evaluate('!!document.querySelector("#job-list [data-workflow=fixture-brief] summary")'));
    await evaluate('document.querySelector("#job-list [data-workflow=fixture-brief] summary").click()');
    await until(() => evaluate('!!document.querySelector("#job-list [data-workflow=fixture-brief] [data-run-status=completed] button")'));
    await evaluate('document.querySelector("#job-list [data-workflow=fixture-brief] [data-run-status=completed] button").click()');
    await until(() => evaluate('document.getElementById("report-status").textContent.includes("fixture-brief")'));
    assert.equal(await evaluate('document.querySelector(\'#report-format option[value="bundle-observations"]\').disabled'), true);
    const bundle = await download("bundle", "saved");
    const saved = await download("packwrite", "saved");
    const savedPrintable = await download("html", "saved-printable");
    assert.ok(savedPrintable.includes(`Report SHA-256 ${bundle.digest}</small>`));
    assert.equal(saved.files.length, 8);
    assert.match(saved.files.find(file => file.path === "agent/MASTER.md").content,
      new RegExp(`- Report SHA-256 ${bundle.digest}\n`));
    assert.deepEqual(faults, []);
    console.log("Chromium downloaded manual and saved PackWrite reports with matching saved evidence");
    break dashboard;
  }
  if (["radio-refresh", "radio-retry", "radio-overload-retry"].includes(dashboardMode)) {
    const retryStatus = { "radio-retry": 408, "radio-overload-retry": 503 }[dashboardMode] ?? 0;
    await evaluate(`{
      // Pause event-driven refreshes so the replay fetch has one caller.
      if (${retryStatus}) {
        Object.defineProperty(document, "hidden", { configurable: true, value: true });
        document.dispatchEvent(new Event("visibilitychange"));
      }
      const fetchOriginal = window.fetch;
      window.fetch = (input, options) => {
        const url = new URL(input, location.href);
        if (${retryStatus} && url.pathname === "/api/v1/radio/replay") {
          window.radioReplayAttempts = (window.radioReplayAttempts ?? 0) + 1;
          if (window.radioReplayAttempts === 1) {
            window.radioReplaySignal = options.signal;
            window.radioReplayFirstAttempt = performance.now();
            return Promise.resolve(new Response(null, {
              status: ${retryStatus}, headers: ${retryStatus} === 503 ? { "Retry-After": "1" } : {},
            }));
          }
          window.radioReplayRetryDelay = performance.now() - window.radioReplayFirstAttempt;
          window.radioReplayReusedDeadline = window.radioReplaySignal === options.signal;
        }
        if (url.pathname !== "/api/v1/observations" || !url.searchParams.has("until")) {
          return fetchOriginal(input, options);
        }
        window.replayRequestHeld = true;
        return new Promise((resolve, reject) => {
          options.signal.addEventListener("abort", () => {
            window.replayRequestCanceled = options.signal.reason.name === "AbortError";
            reject(options.signal.reason);
          }, { once: true });
        });
      };
      const until = document.getElementById("until");
      document.getElementById("source").value = "synthetic";
      until.value = "2026-05-28T21:00";
      until.dispatchEvent(new Event("change"));
    }`);
    await until(() => evaluate("window.replayRequestHeld"));
    await evaluate('document.getElementById("module").value = "radio"; document.getElementById("return-live").click()');
    try {
      await until(() => evaluate('window.replayRequestCanceled && !document.getElementById("radio-replay").hidden'));
    } catch (error) {
      const view = await evaluate('({ canceled: window.replayRequestCanceled, attempts: window.radioReplayAttempts, error: document.getElementById("error").textContent })');
      throw new Error(`Radio transition failed: ${JSON.stringify(view)}`, { cause: error });
    }
    assert.equal(await evaluate('document.getElementById("radio-title").textContent'), "Synthetic spectrum replay");
    if (retryStatus) {
      assert.equal(await evaluate("window.radioReplayAttempts"), 2);
      assert.equal(await evaluate("window.radioReplayReusedDeadline"), true);
    }
    if (retryStatus === 503) assert.ok(await evaluate("window.radioReplayRetryDelay >= 1000"));
    assert.equal(await evaluate('document.getElementById("error").hidden'), true);
    assert.deepEqual(faults, []);
    console.log(retryStatus ? `Chromium retried the Radio replay GET once after HTTP ${retryStatus}` :
      "Chromium canceled a stale historical read and rendered the Radio view");
    break dashboard;
  }
  if (dashboardMode === "radio-timing") {
    const samples = [];
    for (let iteration = 0; iteration < 7; iteration++) {
      await evaluate(`{
        const source = document.getElementById("source");
        const module = document.getElementById("module");
        const panel = document.getElementById("radio-replay");
        const spectrum = document.getElementById("spectrum");
        window.radioTimingMs = null;
        source.value = "synthetic";
        module.value = "radio";
        const started = performance.now();
        module.dispatchEvent(new Event("change"));
        function afterRender() {
          if (!panel.hidden && spectrum.width > 0) {
            requestAnimationFrame(() => { window.radioTimingMs = performance.now() - started; });
          } else {
            requestAnimationFrame(afterRender);
          }
        }
        requestAnimationFrame(afterRender);
      }`);
      await until(() => evaluate('window.radioTimingMs !== null'));
      samples.push(await evaluate('Math.round(window.radioTimingMs * 1000) / 1000'));
      await evaluate(`{
        const module = document.getElementById("module");
        module.value = "";
        module.dispatchEvent(new Event("change"));
      }`);
      await until(() => evaluate('document.getElementById("radio-replay").hidden'));
    }
    assert.deepEqual(faults, []);
    const warm = samples.slice(1).sort((a, b) => a - b);
    console.log(JSON.stringify({
      schema: "overwatch.radio-dashboard-timing/v1",
      chromium: (await call("Browser.getVersion")).product,
      cold_ms: samples[0],
      warm_ms: samples.slice(1),
      warm_median_ms: (warm[2] + warm[3]) / 2,
      warm_max_ms: warm.at(-1),
    }));
    break dashboard;
  }
  assert.equal(await evaluate('document.getElementById("source-status").textContent'), "Local measurements");
  assert.equal(await evaluate('document.activeElement.id'), "dashboard-destination");
  await call("Input.dispatchKeyEvent", { type: "keyDown", key: "Tab", code: "Tab", windowsVirtualKeyCode: 9, modifiers: 8 });
  await call("Input.dispatchKeyEvent", { type: "keyUp", key: "Tab", code: "Tab", windowsVirtualKeyCode: 9, modifiers: 8 });
  assert.equal(await evaluate('document.activeElement.id'), "skip-to-filters");
  assert.equal(await evaluate('document.activeElement.getBoundingClientRect().top >= 0'), true);
  assert.equal(await evaluate('getComputedStyle(document.activeElement).outlineStyle'), "solid");
  assert.equal(await evaluate('getComputedStyle(document.activeElement).outlineWidth'), "2px");
  await call("Input.dispatchKeyEvent", { type: "keyDown", key: "Enter", code: "Enter", windowsVirtualKeyCode: 13, text: "\r" });
  await call("Input.dispatchKeyEvent", { type: "keyUp", key: "Enter", code: "Enter", windowsVirtualKeyCode: 13 });
  await until(() => evaluate('document.activeElement.id === "view-filters"'));
  assert.equal(await evaluate('location.hash'), "");
  await call("Input.dispatchKeyEvent", { type: "keyDown", key: "Tab", code: "Tab", windowsVirtualKeyCode: 9 });
  await call("Input.dispatchKeyEvent", { type: "keyUp", key: "Tab", code: "Tab", windowsVirtualKeyCode: 9 });
  assert.equal(await evaluate('document.activeElement.id'), "source");
  await checkBoundary("#source", "body");
  await checkBoundary("#return-live", "body");
  const networkGroup = await accessibleNode('#modules [aria-labelledby="module-title-network"]');
  assert.equal(networkGroup.role.value, "group");
  assert.equal(networkGroup.name.value, "Network");
  await evaluate('document.getElementById("dashboard-navigation").requestSubmit()');
  await until(() => evaluate('document.activeElement === document.querySelector(".intro h1")'));
  await call("Emulation.setEmulatedMedia", { features: [{ name: "prefers-reduced-motion", value: "reduce" }] });
  await evaluate(`{
    const panel = document.getElementById("timeline-panel");
    const scrollIntoView = panel.scrollIntoView;
    panel.scrollIntoView = function (options) {
      window.timelineJumpMotion = options.behavior;
      return scrollIntoView.call(this, options);
    };
    document.getElementById("dashboard-destination").value = panel.id;
    document.getElementById("dashboard-navigation").requestSubmit();
  }`);
  await until(() => evaluate('typeof window.timelineJumpMotion === "string"'));
  assert.equal(await evaluate('window.timelineJumpMotion'), "auto");
  assert.equal(await evaluate('document.activeElement === document.querySelector("#timeline-panel h2")'), true);
  await evaluate('delete document.getElementById("timeline-panel").scrollIntoView; document.getElementById("dashboard-destination").value = "workspace"; document.getElementById("dashboard-navigation").requestSubmit()');
  await call("Emulation.setEmulatedMedia", { features: [] });
  if (dashboardMode === "read-only") {
    await verifyWindowsDiagnostics();
    assert.match(await evaluate('document.getElementById("read-only-dashboard").innerText'), /PowerShell/);
    assert.equal(await evaluate('document.getElementById("read-only-dashboard").hidden'), false);
    assert.equal(await evaluate('getComputedStyle(document.getElementById("dashboard-settings")).display'), "none");
    assert.equal(await evaluate('getComputedStyle(document.getElementById("asset-register")).display'), "none");
    assert.equal(await evaluate('getComputedStyle(document.getElementById("alert-webhook-settings")).display'), "none");
    assert.match(await evaluate('document.getElementById("modules").innerText'), /Enabled · 15s interval/);
    assert.equal(await evaluate('document.querySelectorAll("#modules button, #modules select, #modules input").length'), 0);
    await evaluate('document.getElementById("observation-settings").open = true; document.getElementById("retention-settings").open = true');
    await until(() => evaluate('!document.getElementById("observation-policy-form").hidden && !document.getElementById("retention-form").hidden'));
    assert.equal(await evaluate('document.querySelectorAll("#observation-policy-options input:enabled, #retention-form input:not([readonly])").length'), 0);
    assert.equal(await evaluate('getComputedStyle(document.querySelector("#retention-form button")).display'), "none");
    await evaluate('document.getElementById("topology-tools").open = true; document.getElementById("network-configuration").open = true');
    await until(() => evaluate('!!document.getElementById("dns-health") && !!document.getElementById("icmp-health")'));
    await evaluate('document.getElementById("dns-health").open = true; document.getElementById("icmp-health").open = true');
    await until(() => evaluate('document.getElementById("dns-health")?.innerText.includes("Resolved") && document.getElementById("icmp-health")?.innerText.includes("packet loss")'));
    assert.match(await evaluate('document.getElementById("icmp-health").innerText'), /Interruption alert · 2 missed batches/);
    assert.equal(await evaluate('document.querySelectorAll("#dns-health form, #icmp-health form").length'), 0);
    await evaluate('document.querySelector("#dns-health button").click()');
    await until(() => evaluate('document.getElementById("dns-health")?.innerText.includes("Result refreshed.")'));
    await evaluate('document.getElementById("lock").click()');
    assert.equal(await evaluate('document.getElementById("workspace").hidden'), true);
    assert.deepEqual(faults, []);
    console.log("Chromium read-only dashboard flow passed");
    break dashboard;
  }
  assert.equal(await evaluate('document.documentElement.dataset.dashboardAccess'), "read-write");
  assert.equal(await evaluate('document.getElementById("read-only-dashboard").hidden'), true);
  await evaluate('document.querySelector("#alert-webhook-settings summary").click()');
  await until(() => evaluate('!document.getElementById("alert-webhook-form").hidden && document.getElementById("alert-webhook-form").elements.port.value === "18726"'));
  await evaluate('(() => { const form = document.getElementById("alert-webhook-form"); form.elements.port.value = "18727"; form.elements.source.value = "local"; form.elements.min_rank.value = "2"; form.requestSubmit(form.querySelector(\'button[value="enable"]\')); })()');
  await until(() => evaluate('document.getElementById("alert-webhook-status").textContent === "Webhook enabled." && !document.querySelector(\'#alert-webhook-form button[value="disable"]\').disabled'));
  await evaluate('document.querySelector("#alert-webhook-settings summary").click();');
  await until(() => evaluate('document.getElementById("alert-webhook-form").hidden'));
  await evaluate('document.querySelector("#alert-webhook-settings summary").click()');
  await until(() => evaluate('(() => { const form = document.getElementById("alert-webhook-form"); return !form.hidden && form.elements.port.value === "18727" && form.elements.source.value === "local"; })()'));
  await evaluate('document.querySelector(\'#alert-webhook-form button[value="disable"]\').click()');
  await until(() => evaluate('document.getElementById("alert-webhook-status").textContent === "Webhook disabled." && document.getElementById("alert-webhook-form").elements.port.value === ""'));
  await evaluate('document.querySelector("#alert-webhook-settings summary").click()');
  await until(() => evaluate('!document.getElementById("observation-rate-tile").hidden && document.getElementById("observation-rate").textContent !== "Unavailable"'));
  await evaluate('document.querySelector("#operational-diagnostics summary").click()');
  await until(() => evaluate('document.getElementById("diagnostics-content").textContent.includes("Collector resident memory") && document.getElementById("diagnostics-events").textContent.includes("receiving updates")'));
  assert.match(await evaluate('document.getElementById("diagnostics-content").textContent'), /SQLite page headroom[\d,]+ pages including reusable pages/);
  assert.match(await evaluate('document.getElementById("diagnostics-content").textContent'), /SQLite database file[\d,.]+ (?:B|MiB).*SQLite write-ahead log[\d,.]+ (?:B|MiB).*SQLite total file size[\d,.]+ (?:B|MiB)/s);
  assert.match(await evaluate('document.getElementById("diagnostics-content").textContent'), /Network · 3 polls · mean 12\.5 ms · max 23\.4 ms · 2 adapter calls · mean 4\.5 ms · max 8\.2 ms/);
  const diagnosticsRefresh = await evaluate(`(async () => {
    const history = document.getElementById("diagnostics-resource-history");
    const summary = history.querySelector("summary");
    const firstSample = history.querySelector("li");
    const status = document.getElementById("diagnostics-api");
    const sampledAt = document.getElementById("diagnostics-sampled-at");
    async function reloadUntil(complete) {
      for (let attempt = 0; attempt < 30; attempt++) {
        await diagnosticsPanel.load(query(), document.getElementById("module").value, true);
        if (complete()) return;
        await new Promise(resolve => setTimeout(resolve, 50));
      }
      throw new Error("Diagnostic refresh did not reach expected state: " + status.textContent);
    }
    history.open = true;
    summary.focus();
    const initialTimestamp = sampledAt.textContent;
    await reloadUntil(() => sampledAt.textContent !== initialTimestamp);
    const refresh = [!history.hidden, history.open, document.activeElement === summary,
      firstSample === history.querySelector("li"), status.textContent, sampledAt.textContent];
    const fetchOriginal = window.fetch;
    try {
      window.fetch = (input, options) => new URL(input, location.href).pathname === "/api/v1/diagnostics" ?
        Promise.resolve(new Response(null, { status: 500 })) : fetchOriginal(input, options);
      await reloadUntil(() => status.textContent === "Diagnostics request unavailable");
      refresh.push(status.textContent, sampledAt.textContent);
    } finally {
      window.fetch = fetchOriginal;
    }
    await reloadUntil(() => status.textContent === "Diagnostics connection restored");
    refresh.push(status.textContent, sampledAt.getAttribute("role"), !history.hidden);
    return refresh;
  })()`, true);
  assert.deepEqual(diagnosticsRefresh.slice(0, 5), [true, true, true, true, ""]);
  assert.match(diagnosticsRefresh[5], /^Diagnostics received /);
  assert.deepEqual(diagnosticsRefresh.slice(6), ["Diagnostics request unavailable", "",
    "Diagnostics connection restored", null, true]);
  assert.equal((await accessibleNode("#diagnostics-api")).role.value, "status");
  await evaluate('document.querySelector("#diagnostic-history summary").click()');
  await until(() => evaluate('document.getElementById("diagnostic-log").textContent.includes("OW-COLLECTOR-RETRY")'));
  await evaluate('const level = document.getElementById("diagnostic-level"); level.value = "error"; level.dispatchEvent(new Event("change"))');
  await until(() => evaluate('!document.getElementById("diagnostic-log").textContent.includes("OW-COLLECTOR-RETRY")'));
  await evaluate('document.querySelector("#operational-diagnostics summary").click()');
  const delivery = await evaluate('document.getElementById("diagnostics-events").dataset.delivery');
  assert.ok(["paged", "stream"].includes(delivery));
  if (delivery === "paged") {
    await until(() => evaluate('performance.getEntriesByType("resource").filter(entry => new URL(entry.name).pathname === "/api/v1/events").length >= 2'));
  }
  await evaluate('document.querySelector("#activity-view summary").click()');
  await until(() => evaluate('document.getElementById("activity-asset-list").textContent.includes("Activity fixture workstation")'));
  assert.match(await evaluate('document.getElementById("activity-status").textContent'), /Live workstation/);
  await evaluate('document.querySelector("#activity-asset-list button").click()');
  await until(() => evaluate('document.getElementById("asset-title").textContent === "Activity fixture workstation"'));
  await evaluate('document.getElementById("asset-inspector").close()');
  await until(() => evaluate('(() => { const chart = document.getElementById("activity-chart"); return chart.width > 0 && chart.getContext("2d").getImageData(0, 0, chart.width, chart.height).data.some((value, index) => index % 4 === 3 && value > 0); })()'));
  await evaluate('document.querySelector("#activity-rows tr button").focus()');
  await call("Input.dispatchKeyEvent", { type: "keyDown", key: " ", code: "Space", windowsVirtualKeyCode: 32 });
  await call("Input.dispatchKeyEvent", { type: "keyUp", key: " ", code: "Space", windowsVirtualKeyCode: 32 });
  await until(() => evaluate('document.getElementById("evidence").open && document.getElementById("evidence-body").textContent.includes("local")'));
  const evidence = await accessibleNode("#evidence");
  assert.equal(evidence.role.value, "dialog");
  assert.equal(evidence.name.value, "Evidence record");
  assert.equal(evidence.description.value, "Stored digest verified.");
  const evidencePayload = await evaluate('JSON.parse(document.getElementById("evidence-body").textContent)');
  const summary = await evaluate(`Object.fromEntries(Array.from(document.querySelectorAll("#evidence-summary dt"),
    term => [term.textContent, term.nextElementSibling.textContent]))`);
  assert.equal(summary.Measurement, `${evidencePayload.record.value} ${evidencePayload.record.unit} · ${evidencePayload.record.quality} quality`);
  assert.match(summary.Source, /^Workstation ·/);
  assert.equal(await evaluate('document.getElementById("evidence-json").open'), false);
  await evaluate('document.querySelector("#evidence-json summary").focus()');
  await call("Input.dispatchKeyEvent", { type: "keyDown", key: " ", code: "Space", windowsVirtualKeyCode: 32 });
  await call("Input.dispatchKeyEvent", { type: "keyUp", key: " ", code: "Space", windowsVirtualKeyCode: 32 });
  assert.equal(await evaluate('document.getElementById("evidence-json").open'), true);
  await call("Input.dispatchKeyEvent", { type: "keyDown", key: "Escape", code: "Escape", windowsVirtualKeyCode: 27 });
  await call("Input.dispatchKeyEvent", { type: "keyUp", key: "Escape", code: "Escape", windowsVirtualKeyCode: 27 });
  await until(() => evaluate('!document.getElementById("evidence").open && document.getElementById("activity-rows").contains(document.activeElement)'));
  await evaluate(`(async () => {
    const original = window.fetch;
    try {
      window.fetch = async (input, options) => {
        const response = await original(input, options);
        if (new URL(input, location.href).pathname !== "/api/v1/evidence") return response;
        return Response.json({ ...await response.json(), verified: false,
          linked_asset: { id: "activity-host", label: "Unverified fixture link", importance: "routine" } });
      };
      await viewEvidence(${JSON.stringify(evidencePayload.digest)}, true);
    } finally {
      window.fetch = original;
    }
  })()`, true);
  assert.equal((await accessibleNode("#evidence")).description.value, "Stored digest verification failed.");
  assert.equal(await evaluate('document.getElementById("evidence-summary").children.length'), 0);
  assert.equal(await evaluate('document.getElementById("evidence-asset").hidden'), true);
  assert.equal(await evaluate('document.getElementById("evidence-json").open'), false);
  assert.equal(await evaluate('JSON.parse(document.getElementById("evidence-body").textContent).verified'), false);
  await evaluate('document.getElementById("evidence").close()');
  async function openLinkedFixtureEvidence() {
    await evaluate('document.querySelector("#activity-asset-list button").click()');
    await until(() => evaluate('document.getElementById("asset-content").textContent.includes("Activity view fixture")'));
    await evaluate('Array.from(document.querySelectorAll("#asset-content li")).find(item => item.textContent.includes("Activity view fixture")).querySelector("button").click()');
    await until(() => evaluate('!!document.querySelector("#evidence-asset button")'));
  }
  await openLinkedFixtureEvidence();
  const linkedEquipment = await accessibleNode("#evidence-asset button");
  assert.equal(linkedEquipment.role.value, "button");
  assert.equal(linkedEquipment.name.value, "Inspect linked equipment Activity fixture workstation");
  await evaluate('document.querySelector("#evidence-asset button").focus()');
  await call("Input.dispatchKeyEvent", { type: "keyDown", key: " ", code: "Space", windowsVirtualKeyCode: 32 });
  await call("Input.dispatchKeyEvent", { type: "keyUp", key: " ", code: "Space", windowsVirtualKeyCode: 32 });
  await until(() => evaluate('!document.getElementById("evidence").open && document.getElementById("asset-inspector").open && document.getElementById("asset-title").textContent === "Activity fixture workstation"'));
  assert.equal(await evaluate('document.activeElement === document.querySelector("#asset-inspector button")'), true);
  await evaluate('document.getElementById("asset-inspector").close()');
  const assetCutoff = await evaluate(`(() => {
    const field = document.getElementById("until");
    const cutoff = new Date(Math.floor(Date.now() / 1000) * 1000);
    field.value = new Date(cutoff.getTime() - cutoff.getTimezoneOffset() * 60000).toISOString().slice(0, 19);
    field.dispatchEvent(new Event("change"));
    return String(cutoff.getTime() / 1000);
  })()`);
  await until(() => evaluate('document.getElementById("activity-status").textContent.includes("Live workstation playback")'));
  await openLinkedFixtureEvidence();
  await evaluate('document.querySelector("#evidence-asset button").click()');
  await until(() => evaluate('document.getElementById("asset-content").textContent.includes("Activity view fixture")'));
  const assetQuery = await evaluate(`performance.getEntriesByType("resource")
    .map(entry => new URL(entry.name)).filter(url => url.pathname === "/api/v1/asset").at(-1).searchParams.get("until")`);
  assert.equal(assetQuery, assetCutoff);
  assert.equal(await evaluate('!!document.querySelector("#asset-content form")'), false);
  await evaluate('document.getElementById("asset-inspector").close(); document.getElementById("return-live").click()');
  await until(() => evaluate('!document.getElementById("activity-status").textContent.includes("playback")'));
  execFileSync("./overwatch", ["register", "browser-feed", "Feed delivery fixture", "computer", "lab"], { stdio: "ignore", timeout: 15000, killSignal: "SIGKILL" });
  await until(() => evaluate('document.getElementById("assets").textContent.includes("Feed delivery fixture")'));
  await evaluate('(() => { const field = document.getElementById("intelligence-wifi"); field.value = "deviation"; field.closest(".row").querySelector("label + button").click(); })()');
  await until(() => evaluate('document.getElementById("intelligence-wifi")?.value === "deviation" && !document.getElementById("intelligence-wifi").closest(".row").querySelector("label + button").disabled'));
  await evaluate('(() => { const field = document.getElementById("intelligence-wifi"); field.value = "full"; field.closest(".row").querySelector("label + button").click(); })()');
  await until(() => evaluate('document.getElementById("intelligence-wifi")?.value === "full" && !document.getElementById("intelligence-wifi").closest(".row").querySelector("label + button").disabled'));
  await evaluate('(() => { const field = document.getElementById("log-level-wifi"); field.value = "debug"; field.closest("label").nextElementSibling.click(); })()');
  await until(() => evaluate('document.getElementById("log-level-wifi")?.value === "debug" && !document.getElementById("log-level-wifi").closest("label").nextElementSibling.disabled'));
  await evaluate('(() => { const field = document.getElementById("log-level-wifi"); field.value = ""; field.closest("label").nextElementSibling.click(); })()');
  await until(() => evaluate('document.getElementById("log-level-wifi")?.value === "" && !document.getElementById("log-level-wifi").closest("label").nextElementSibling.disabled'));
  await evaluate('(() => { const form = document.getElementById("adapter-limits-wifi"); form.closest("details").open = true; form.elements.timeout_ms.value = "3000"; form.elements.timeout_ms.focus(); form.requestSubmit(); })()');
  await until(() => evaluate('document.querySelector("#adapter-limits-wifi [role=status]")?.textContent === "Poll limits saved."'));
  await evaluate('(() => { const form = document.getElementById("adapter-limits-wifi"); form.elements.timeout_ms.value = ""; form.requestSubmit(); })()');
  await until(() => evaluate('!document.querySelector("#adapter-limits-wifi button").disabled && document.querySelector("#adapter-limits-wifi [role=status]").textContent === "Poll limits saved."'));
  await until(() => evaluate('document.getElementById("timeline").textContent.includes("Network configuration changed · addresses, primary DNS")'));
  await until(() => evaluate('document.getElementById("timeline").textContent.includes("Network configuration changed · routes")'));
  await evaluate(`(() => {
    const module = document.getElementById("module");
    window.timelineRegistryModule = module.value;
    if (module.value) { module.value = ""; module.dispatchEvent(new Event("change")); }
    document.getElementById("timeline-filters").open = true;
    const form = document.getElementById("timeline-filter-form");
    form.elements.asset.value = "fixture-ap";
    form.elements.scope.value = "authorized-lab";
    form.elements.tag.value = "test-ap";
    form.elements.kind.value = "operational";
    form.requestSubmit();
  })()`);
  await until(() => evaluate('document.getElementById("timeline").textContent.includes("fixture-ap · operational · asset-revised")'));
  assert.ok(await evaluate('Array.from(document.querySelectorAll("#timeline .row")).every(row => row.textContent.includes("fixture-ap · operational"))'));
  await evaluate('const scopedForm = document.getElementById("timeline-filter-form"); scopedForm.elements.tag.value = "another-tag"; scopedForm.requestSubmit()');
  await until(() => evaluate('document.getElementById("timeline-filter-status").textContent === "0 matching events."'));
  await evaluate('document.getElementById("timeline-filter-form").reset(); document.getElementById("timeline-filters").open = false; const restored = document.getElementById("module"); if (restored.value !== window.timelineRegistryModule) { restored.value = window.timelineRegistryModule; restored.dispatchEvent(new Event("change")); }');
  await until(() => evaluate('document.getElementById("timeline").textContent.includes("Network configuration changed · routes")'));
  await evaluate('(() => { const field = document.getElementById("configuration-history-network"); field.value = "on"; field.parentElement.nextElementSibling.click(); })()');
  await until(() => evaluate('document.getElementById("configuration-history-network")?.value === "on" && !document.getElementById("configuration-history-network").parentElement.nextElementSibling.disabled'));
  const configuredHistory = async () => {
    const response = await fetch(base + "/api/v1/modules", { headers: { "X-Overwatch-Key": key } });
    assert.ok(response.ok);
    return (await response.json()).find(module => module.id === "network").configuration_history;
  };
  assert.equal(await configuredHistory(), "on");
  await evaluate('(() => { const field = document.getElementById("configuration-history-network"); field.value = "off"; field.parentElement.nextElementSibling.click(); })()');
  await until(() => evaluate('document.getElementById("configuration-history-network")?.value === "off" && !document.getElementById("configuration-history-network").parentElement.nextElementSibling.disabled'));
  assert.equal(await configuredHistory(), "off");
  await evaluate('(() => { const field = document.getElementById("identity-policy-wifi"); field.value = "aggregate-only"; field.parentElement.nextElementSibling.click(); })()');
  await until(() => evaluate('document.getElementById("identity-policy-wifi")?.value === "aggregate-only" && !document.getElementById("identity-policy-wifi").parentElement.nextElementSibling.disabled'));
  assert.equal(await evaluate('document.getElementById("identity-policy-network")'), null);
  await evaluate('(() => { const field = document.getElementById("identity-policy-wifi"); field.value = "authorized"; field.parentElement.nextElementSibling.click(); })()');
  await until(() => evaluate('document.getElementById("identity-policy-wifi")?.value === "authorized" && !document.getElementById("identity-policy-wifi").parentElement.nextElementSibling.disabled'));
  await evaluate('(() => { const form = document.getElementById("adapter-interface-wifi"); form.closest("details").open = true; form.elements.interface.focus(); })()');
  await until(() => evaluate('document.querySelector("#adapter-interface-wifi select option").value === "" && !document.querySelector("#adapter-interface-wifi button").disabled'));
  await evaluate('document.getElementById("adapter-interface-wifi").requestSubmit()');
  await until(() => evaluate('document.querySelector("#adapter-interface-wifi [role=status]")?.textContent === "Interface saved."'));
  await evaluate('document.querySelector("#observation-settings summary").click()');
  await until(() => evaluate('!document.getElementById("observation-policy-form").hidden'));
  await evaluate('(() => { const picker = document.getElementById("observation-policy-module"); picker.value = "wifi"; picker.dispatchEvent(new Event("change")); for (const input of document.querySelectorAll("#observation-policy-options input")) input.checked = input.value === "signal"; document.querySelector("#observation-policy-form button[value=custom]").click(); })()');
  await until(() => evaluate('document.getElementById("observation-policy-status").textContent === "Observation settings saved."'));
  assert.equal(await evaluate('document.querySelectorAll("#observation-policy-options input:checked").length'), 1);
  await evaluate('document.querySelector("#observation-policy-form button[value=all]").click()');
  await until(() => evaluate('document.querySelectorAll("#observation-policy-options input:checked").length === 8 && document.getElementById("observation-policy-status").textContent === "Observation settings saved."'));
  await evaluate('document.querySelector("#retention-settings summary").click()');
  await until(() => evaluate('!document.getElementById("retention-form").hidden'));
  assert.match(await evaluate('document.getElementById("retention-effective").textContent'), /Raw history.*Workstation window.*sequences/);
  await evaluate('(() => { const picker = document.getElementById("retention-module"); picker.value = "wifi"; picker.dispatchEvent(new Event("change")); const form = document.getElementById("retention-form"); form.elements.raw_days.value = "4"; form.elements.hourly_days.value = "0"; form.requestSubmit(); })()');
  await until(() => evaluate('document.getElementById("retention-status").textContent === "Retention saved."'));
  assert.match(await evaluate('document.getElementById("retention-effective").textContent'), /Hourly archive off/);
  await evaluate('document.querySelector("#retention-settings summary").click(); document.querySelector("#retention-settings summary").click()');
  await until(() => evaluate('!document.getElementById("retention-form").hidden && document.getElementById("retention-form").elements.raw_days.value === "4"'));
  assert.equal(await evaluate('document.getElementById("retention-form").elements.hourly_days.value'), "0");
  await evaluate('(() => { const form = document.getElementById("retention-form"); form.elements.raw_days.value = ""; form.elements.hourly_days.value = ""; form.requestSubmit(); })()');
  await until(() => evaluate('document.getElementById("retention-status").textContent === "Retention saved."'));
  await evaluate('document.querySelector("#availability-matrix summary").click()');
  await until(() => evaluate('document.getElementById("availability-table").textContent.includes("Fixture desk keyboard")'));
  assert.match(await evaluate('document.getElementById("availability-table").textContent'), /No sample/);
  await evaluate('document.querySelector("#bluetooth-tools summary").click()');
  await until(() => evaluate('document.getElementById("bluetooth-detail").textContent.includes("Fixture desk keyboard")'));
  assert.match(await evaluate('document.getElementById("bluetooth-detail").textContent'), /No retained readings/);
  assert.match(await evaluate('document.getElementById("bluetooth-status").textContent'), /Collection disabled/);
  await evaluate('document.querySelector("#bluetooth-tools summary").click()');
  await evaluate('document.querySelector("#router-tools summary").click()');
  await until(() => evaluate('document.querySelectorAll("#router-snapshot-view .topology-node").length === 4'));
  await until(() => evaluate('!document.getElementById("router-neighbor-policy-form").hidden'));
  assert.equal(await evaluate('document.getElementById("router-neighbor-policy-form").elements.policy.value'), "gateway-only");
  await evaluate('(() => { const form = document.getElementById("router-neighbor-policy-form"); form.elements.policy.value = "scoped-neighbors"; form.requestSubmit(); })()');
  await until(() => evaluate('document.getElementById("router-policy-status").textContent === "Neighbor policy saved."'));
  await evaluate('document.getElementById("router-refresh").click()');
  await until(() => evaluate('!document.getElementById("router-neighbor-policy-form").hidden && document.getElementById("router-neighbor-policy-form").elements.policy.value === "scoped-neighbors" && document.querySelectorAll("#router-snapshot-view .topology-node").length === 4'));
  await evaluate('Array.from(document.querySelectorAll("#router-snapshot-view .topology-node")).find(node => node.textContent.includes("fixture_wan")).click()');
  await until(() => evaluate('document.querySelector("#router-snapshot-view .topology-details").textContent.includes("23 ms")'));
  await evaluate('const snapshots = document.getElementById("router-snapshot"); snapshots.selectedIndex = 1; snapshots.dispatchEvent(new Event("change"))');
  await until(() => evaluate('document.querySelectorAll("#router-snapshot-view .topology-node").length === 4'));
  await evaluate('Array.from(document.querySelectorAll("#router-snapshot-view .topology-node")).find(node => node.textContent.includes("fixture_wan")).click()');
  await until(() => evaluate('document.querySelector("#router-snapshot-view .topology-details").textContent.includes("11 ms")'));
  await evaluate('Array.from(document.querySelectorAll("#router-snapshot-view .topology-node")).find(node => node.textContent.includes("192.168.43.2")).click(); document.querySelector("#router-snapshot-view .topology-details li button").click()');
  assert.match(await evaluate('document.querySelector("#router-snapshot-view .topology-details").textContent'), /inferred · IPv4 neighbor-cache association/);
  await evaluate('document.querySelector("#router-tools summary").click()');
  await evaluate('document.querySelector("#topology-tools summary").click()');
  await until(() => evaluate('document.querySelectorAll("#registry-topology .topology-node").length >= 3'));
  await evaluate('document.querySelector("#network-configuration summary").click()');
  await until(() => evaluate('document.getElementById("network-configuration-data").textContent.includes("Primary DNS servers") || document.getElementById("network-configuration-status").textContent === "Local configuration unavailable."'));
  if (await evaluate('!!document.getElementById("network-routes")')) {
    await evaluate('document.querySelector("#network-routes summary").click()');
    await until(() => evaluate('!!document.querySelector("#network-routes tbody tr") || /No routes reported|Routing table unavailable/.test(document.querySelector("#network-routes [role=status]").textContent)'));
    await evaluate('document.querySelector("#network-routes summary").click()');
    await until(() => evaluate('!document.querySelector("#network-routes table")'));
  }
  if (await evaluate('!!document.getElementById("dns-configuration")')) {
    await evaluate('document.querySelector("#dns-configuration summary").click()');
    await until(() => evaluate('!!document.querySelector("#dns-configuration tbody tr") || document.querySelector("#dns-configuration [role=status]").textContent === "DNS resolvers unavailable."'));
    await evaluate('document.querySelector("#dns-configuration summary").click()');
    await until(() => evaluate('!document.querySelector("#dns-configuration table")'));
  }
  await evaluate('document.querySelector("#dns-health summary").click()');
  await until(() => evaluate('document.querySelector("#dns-health").textContent.includes("DNS probing is off.")'));
  await evaluate('(() => { const form = document.querySelector("#dns-health form"); form.elements.address.value = "127.0.0.1"; form.elements.port.value = "5300"; form.elements.name.value = "browser.example."; form.elements.authorized.checked = true; form.requestSubmit(); })()');
  await until(() => evaluate('document.querySelector("#dns-health").textContent.includes("DNS probe saved.")'));
  await evaluate('Array.from(document.querySelectorAll("#dns-health button")).find(button => button.textContent === "Disable DNS probe").click()');
  await until(() => evaluate('document.querySelector("#dns-health").textContent.includes("DNS probe disabled.")'));
  await evaluate('document.querySelector("#dns-health summary").click()');
  await until(() => evaluate('!document.querySelector("#dns-health form")'));
  const dnsOutageView = await evaluate(`(() => {
    const target = document.createElement("div");
    const probe = { network_enabled: 1, interval_s: 60, last_state: 0, last_sample: 1780000030,
      last_resolved_at: 1780000000, last_resolved_digest: "a".repeat(64) };
    renderDNSHealth({ probe }, target, () => true);
    return { recent: target.firstElementChild.textContent, recovery: target.lastElementChild.textContent,
      action: target.lastElementChild.querySelector("button").textContent };
  })()`);
  assert.match(dnsOutageView.recent, /No response/);
  assert.match(dnsOutageView.recovery, /^Last successful resolution/);
  assert.equal(dnsOutageView.action, "Inspect successful DNS result");
  await evaluate('document.querySelector("#icmp-health summary").click()');
  await until(() => evaluate('document.querySelector("#icmp-health").textContent.includes("ICMP probing is off.")'));
  await evaluate('(() => { const form = document.querySelector("#icmp-health form"); form.elements.address.value = "127.0.0.1"; form.elements.requests.value = "4"; form.elements.authorized.checked = true; form.requestSubmit(); })()');
  await until(() => evaluate('document.querySelector("#icmp-health").textContent.includes("ICMP probe saved.") && document.querySelector("#icmp-health form").elements.requests.value === "4"'));
  await evaluate('document.getElementById("icmp-availability").requestSubmit()');
  await until(() => evaluate('document.querySelector("#icmp-health").textContent.includes("Interruption alert saved.")'));
  await evaluate('Array.from(document.querySelectorAll("#icmp-availability button")).find(button => button.textContent === "Disable interruption alert").click()');
  await until(() => evaluate('document.querySelector("#icmp-health").textContent.includes("Interruption alert disabled.")'));
  await evaluate('Array.from(document.querySelectorAll("#icmp-health button")).find(button => button.textContent === "Disable ICMP probe").click()');
  await until(() => evaluate('document.querySelector("#icmp-health").textContent.includes("ICMP probe disabled.")'));
  await evaluate('document.querySelector("#icmp-health summary").click()');
  await until(() => evaluate('!document.querySelector("#icmp-health form")'));
  await evaluate('document.querySelector("#network-configuration summary").click()');
  await until(() => evaluate('document.getElementById("network-configuration-data").textContent === ""'));
  await evaluate('document.getElementById("topology-scope").value = "authorized-lab"; document.getElementById("topology-scope-form").requestSubmit()');
  await until(() => evaluate('document.querySelectorAll("#registry-topology .topology-node").length === 3'));
  await until(() => evaluate('(() => { const canvas = document.querySelector("#registry-topology canvas"); return canvas.getContext("2d").getImageData(0, 0, canvas.width, canvas.height).data.some((component, index) => index % 4 === 3 && component > 0); })()'));
  await evaluate('const gateway = Array.from(document.querySelectorAll("#registry-topology .topology-node")).find(node => node.textContent.includes("Fixture gateway")); gateway.focus()');
  assert.match(await evaluate('document.activeElement.textContent'), /Fixture gateway/);
  await call("Input.dispatchKeyEvent", { type: "keyDown", key: " ", code: "Space", windowsVirtualKeyCode: 32 });
  await call("Input.dispatchKeyEvent", { type: "keyUp", key: " ", code: "Space", windowsVirtualKeyCode: 32 });
  await until(() => evaluate('document.querySelector("#registry-topology .topology-details li button")?.textContent.includes("confirmed")'));
  await evaluate('document.querySelector("#registry-topology .topology-details li button").click()');
  assert.match(await evaluate('document.querySelector("#registry-topology .topology-details").textContent'), /Fixture gateway → Fixture access point/);
  await evaluate('document.querySelector("#topology-tools summary").click()');
  await evaluate('Array.from(document.querySelectorAll("#assets .row")).find(row => row.textContent.includes("Fixture access point")).querySelector("button").click()');
  await until(() => evaluate('document.getElementById("asset-inspector").open && document.getElementById("asset-content").textContent.includes("Fixture Works")'));
  await evaluate('const form = document.querySelector("#asset-content form"); form.parentElement.open = true; form.elements.model.value = "Browser fixture"; form.elements.reason.value = "Confirm UI correction"; form.requestSubmit();');
  await until(() => evaluate('document.querySelector("#asset-content dl")?.textContent.includes("Browser fixture") && document.getElementById("asset-content").textContent.includes("Confirm UI correction")'));
  await evaluate('document.getElementById("asset-inspector").close()');
  await evaluate('document.querySelector("#wifi-tools summary").click()');
  await until(() => evaluate('!document.getElementById("wifi-survey").hidden'));
  assert.equal(await evaluate('document.getElementById("wifi-survey-status").textContent'), "");
  await evaluate('document.getElementById("wifi-survey-read").click()');
  await until(() => evaluate('!document.getElementById("wifi-survey-read").disabled && !!document.getElementById("wifi-survey-status").textContent'));
  const surveyStatus = await evaluate('document.getElementById("wifi-survey-status").textContent');
  assert.match(surveyStatus, /cache read|no usable cached channels|available on macOS|Cached channels unavailable/);
  if (surveyStatus.includes("cache read")) {
    const table = await accessibleNode("#wifi-survey-results table");
    assert.equal(table.role.value, "table");
    assert.equal(table.name.value, "Cached records by primary channel");
    await evaluate('const surveyBand = document.getElementById("wifi-band"); surveyBand.value = "2"; surveyBand.dispatchEvent(new Event("change"))');
    assert.ok((await evaluate('Array.from(document.querySelectorAll("#wifi-survey-results tbody tr"), row => row.cells[0].textContent)')).every(band => band === "2.4 GHz"));
    await evaluate('const allBands = document.getElementById("wifi-band"); allBands.value = "0"; allBands.dispatchEvent(new Event("change"))');
  }
  await until(() => evaluate('Array.from(document.getElementById("wifi-link").options).some(option => option.value === "asset:wifi-east")'));
  await evaluate('const link = document.getElementById("wifi-link"); link.value = "asset:wifi-east"; link.dispatchEvent(new Event("change"))');
  await until(() => evaluate('document.querySelector("#wifi-diagnostics canvas")?.getAttribute("aria-label")?.includes("6 plotted readings")'));
  assert.match(await evaluate('document.getElementById("wifi-shared-network-name").textContent'), /Authorized fixture.*West access point/);
  assert.match(await evaluate('document.querySelector(".wifi-signal-figure figcaption").textContent'), / to .*Local associated Wi-Fi · 6 good signal readings in dBm/);
  const recordedReading = await accessibleNode(".wifi-signal-controls select");
  assert.equal(recordedReading.role.value, "combobox");
  assert.equal(recordedReading.name.value, "Recorded reading");
  await evaluate(`(() => {
    const chart = document.querySelector(".wifi-signal-history");
    const bounds = chart.getBoundingClientRect();
    chart.dispatchEvent(new MouseEvent("click", {
      clientX: bounds.left + 65 * bounds.width / chart.width,
      clientY: bounds.top + (150 - (77 / 127) * 130) * bounds.height / chart.height,
    }));
  })()`);
  assert.equal(await evaluate('document.querySelector(".wifi-signal-controls select").selectedIndex'), 0);
  await evaluate('document.querySelector(".wifi-signal-controls select").focus()');
  await call("Input.dispatchKeyEvent", { type: "keyDown", key: "Tab", code: "Tab", windowsVirtualKeyCode: 9 });
  await call("Input.dispatchKeyEvent", { type: "keyUp", key: "Tab", code: "Tab", windowsVirtualKeyCode: 9 });
  assert.equal(await evaluate('document.activeElement.textContent'), "Inspect selected reading");
  await call("Input.dispatchKeyEvent", { type: "keyDown", key: " ", code: "Space", windowsVirtualKeyCode: 32 });
  await call("Input.dispatchKeyEvent", { type: "keyUp", key: " ", code: "Space", windowsVirtualKeyCode: 32 });
  await until(() => evaluate('document.getElementById("evidence").open'));
  const wifiEvidence = await evaluate('JSON.parse(document.getElementById("evidence-body").textContent)');
  assert.match(JSON.stringify(wifiEvidence), /"metric":"signal"/);
  assert.match(JSON.stringify(wifiEvidence), /"value":-50[,}]/);
  await evaluate('document.getElementById("evidence").close()');
  assert.match(await evaluate('document.getElementById("wifi-diagnostics").textContent'), /Validate channel 36/);
  assert.match(await evaluate('document.getElementById("wifi-diagnostics").textContent'), /6 of 6 readings included signal and noise/);
  const primaryChannels = await evaluate('Array.from(document.querySelectorAll("#wifi-diagnostics .wifi-overlap-rows li > span:first-child"), label => label.textContent)');
  assert.deepEqual(primaryChannels, ["Ch 36 · 5180 MHz", "Ch 40 · 5200 MHz"]);
  await evaluate('const peer = document.getElementById("wifi-compare"); peer.value = "wifi-west"; peer.dispatchEvent(new Event("change"))');
  await until(() => evaluate('document.getElementById("wifi-diagnostics").textContent.includes("West access point · -59.0 dBm mean")')).catch(async error => {
    const state = await evaluate('({ status: document.getElementById("wifi-status").textContent, comparison: document.getElementById("wifi-compare").value, diagnostics: document.getElementById("wifi-diagnostics").textContent.slice(0, 280) })');
    throw new Error(`${error.message} ${JSON.stringify(state)}`);
  });
  await evaluate('document.querySelector("#wifi-tools summary").click()');
  await evaluate('(() => { const series = document.getElementById("series"); series.value = Array.from(series.options).find(option => option.value.includes("channel (channel)")).value; series.dispatchEvent(new Event("change")); const kind = document.getElementById("history-chart-type"); kind.value = "distribution"; kind.dispatchEvent(new Event("change")); })()');
  assert.match(await evaluate('document.getElementById("history-legend").textContent'), /Frequency by recorded code/);
  assert.equal(await evaluate('document.querySelector("#history-chart-type option[value=scatter]").disabled'), true);
  await evaluate('(() => { const kind = document.getElementById("history-chart-type"); kind.value = "line"; kind.dispatchEvent(new Event("change")); })()');
  await evaluate('const sensorSource = document.getElementById("source"); sensorSource.value = "sensor"; sensorSource.dispatchEvent(new Event("change"));');
  await until(() => evaluate('!document.getElementById("sensor-panel").hidden && document.getElementById("sensor-list").textContent.includes("Fixture sensor")'));
  // Sensor metadata can render before the dashboard's selected history.
  await until(() => evaluate('document.getElementById("source-status").textContent === "Enrolled sensors"')).catch(async error => {
    const state = await evaluate('({source: document.getElementById("source-status").textContent, error: document.getElementById("error").textContent})');
    throw new Error(`${error.message} ${JSON.stringify(state)}`);
  });
  assert.match(await evaluate('document.querySelector("#sensor-list [data-sensor-id=never-contacted] summary").textContent'), /Awaiting first contact/);
  await evaluate('window.sensorSummary = document.querySelector("#sensor-list [data-sensor-id=fixture-sensor] summary"); window.sensorSummary.focus()');
  await call("Input.dispatchKeyEvent", { type: "keyDown", key: " ", code: "Space", windowsVirtualKeyCode: 32 });
  await call("Input.dispatchKeyEvent", { type: "keyUp", key: " ", code: "Space", windowsVirtualKeyCode: 32 });
  await until(() => evaluate('document.querySelector("#sensor-list [data-sensor-id=fixture-sensor]").open && document.querySelector("#sensor-list [data-sensor-id=fixture-sensor] li")?.textContent.includes("sensor_contact_age")'));
  const sensorFields = await evaluate('Object.fromEntries(Array.from(document.querySelectorAll("#sensor-list [data-sensor-id=fixture-sensor] dt"), term => [term.textContent, term.nextElementSibling.textContent]))');
  assert.equal(sensorFields["Authorized scope"], "authorized-lab");
  assert.equal(sensorFields["Reported modules"], "Network");
  assert.equal(sensorFields["Clock offset"], "4 s behind");
  assert.equal(sensorFields["Reported queue depth"], "2");
  assert.equal(sensorFields["Adapter"], "fixture-adapter");
  assert.equal(sensorFields["Software"], "fixture-1");
  assert.equal(sensorFields["Accepted observations"], "8 good · 2 limited");
  await evaluate('document.querySelector("#sensor-list [data-sensor-id=fixture-sensor] li button").click()');
  await until(() => evaluate('document.getElementById("evidence").open && document.getElementById("evidence-body").textContent.includes("fixture-sensor")'));
  await evaluate('document.getElementById("evidence").close()');
  await verifySensorRefreshPreservesFocus();
  await evaluate('document.querySelector("#sensor-list [data-sensor-id=never-contacted] summary").click()');
  // The GET allows up to eight seconds, including a bounded overload retry.
  await until(() => evaluate('document.querySelector("#sensor-list [data-sensor-id=never-contacted] [role=status]").textContent === "No retained observations for this sensor."'), 200).catch(async error => {
    const state = await evaluate(`(() => {
      const row = document.querySelector("#sensor-list [data-sensor-id=never-contacted]");
      return { open: row?.open, status: row?.querySelector("[role=status]")?.textContent };
    })()`);
    throw new Error(`${error.message} for the never-contacted fixture ${JSON.stringify(state)}`);
  });
  await until(() => evaluate('document.querySelector("#availability-table [data-state=contact-overdue]") !== null')).catch(async error => {
    const state = await evaluate(`(async () => {
      const matrix = await api("availability-history?source=sensor&sensor=fixture-sensor");
      return {
        status: document.getElementById("availability-status").textContent,
        rendered: [...document.querySelectorAll("#availability-table button[data-state]")].map(cell => cell.dataset.state),
        returned: matrix.rows.flatMap(row => row.cells.map(cell => cell.state)),
      };
    })()`, true);
    throw new Error(`${error.message} (${JSON.stringify(state)})`);
  });
  await evaluate('document.querySelector("#availability-table [data-state=contact-overdue]").focus()');
  await call("Input.dispatchKeyEvent", { type: "keyDown", key: " ", code: "Space", windowsVirtualKeyCode: 32 });
  await call("Input.dispatchKeyEvent", { type: "keyUp", key: " ", code: "Space", windowsVirtualKeyCode: 32 });
  await until(() => evaluate('document.getElementById("evidence").open && document.getElementById("evidence-body").textContent.includes("sensor_contact_age")'));
  await evaluate('document.getElementById("evidence").close()');
  await until(() => evaluate('document.getElementById("findings").textContent.includes("1 availability sample") && document.getElementById("alerts").textContent.includes("High")'));
  assert.equal(await evaluate('document.querySelector("#findings details pre")'), null);
  await evaluate('const summary = document.querySelector("#findings details summary"); summary.focus(); summary.click()');
  await until(() => evaluate('document.querySelector("#findings details button") !== null'));
  await evaluate('document.querySelector("#findings details button").click()');
  await until(() => evaluate('document.getElementById("evidence").open && document.getElementById("evidence").textContent.includes("sensor_contact_age")'));
  await evaluate('document.getElementById("evidence").close()');
  await evaluate('const mode = document.getElementById("source"); mode.value = "synthetic"; mode.dispatchEvent(new Event("change"));');
  await until(() => evaluate('document.getElementById("observation-count").textContent === "36"'));
  assert.equal(await evaluate('document.getElementById("source-status").textContent'), "Synthetic replay");
  await verifyTimelineFilters();
  assert.equal(await evaluate('document.querySelectorAll("#sensor-list [data-sensor-id]").length'), 0);
  assert.equal(await evaluate('document.getElementById("retention-settings").hidden'), true);
  assert.equal(await evaluate('document.getElementById("observation-settings").hidden'), true);
  assert.equal(await evaluate('document.getElementById("availability-table").hidden'), true);
  assert.match(await evaluate('document.getElementById("availability-status").textContent'), /No availability history/);
  await until(() => evaluate('document.getElementById("activity-status").textContent.startsWith("Synthetic replay")'));
  assert.equal(await evaluate('document.getElementById("activity-assets").hidden'), true);
  assert.equal(await evaluate('document.querySelectorAll("#activity-rows tr").length'), 4);
  assert.equal(await evaluate('document.getElementById("observation-rate-tile").hidden'), true);
  assert.match(await evaluate('document.getElementById("chart").getAttribute("aria-label")'), /9 readings/);
  await evaluate('(() => { const series = document.getElementById("series"); series.value = Array.from(series.options).find(option => option.value.includes("signal (dBm)")).value; series.dispatchEvent(new Event("change")); })()');
  await evaluate('(() => { const kind = document.getElementById("history-chart-type"); kind.value = "area"; kind.dispatchEvent(new Event("change")); const zoom = document.getElementById("history-zoom"); zoom.value = "300"; zoom.dispatchEvent(new Event("change")); })()');
  assert.match(await evaluate('document.getElementById("history-legend").textContent'), /Area.*6 readings/);
  await evaluate('(() => { const quality = document.getElementById("history-quality"); quality.value = "limited"; quality.dispatchEvent(new Event("change")); })()');
  assert.match(await evaluate('document.getElementById("no-series").textContent'), /No readings match/);
  await evaluate('(() => { for (const [id, value] of [["history-quality", ""], ["history-zoom", "0"], ["history-chart-type", "distribution"]]) { const control = document.getElementById(id); control.value = value; control.dispatchEvent(new Event("change")); } })()');
  assert.match(await evaluate('document.getElementById("history-legend").textContent'), /Histogram.*9 readings/);
  await evaluate('(() => { const type = document.getElementById("history-chart-type"); type.value = "heatmap"; type.dispatchEvent(new Event("change")); })()');
  assert.match(await evaluate('document.getElementById("history-legend").textContent'), /Heatmap.*9 readings/);
  const heatmapColors = await evaluate(`(() => {
    const chart = document.getElementById("chart");
    const selected = document.getElementById("series").value;
    const params = query();
    const example = rows.find(row => seriesKey(row) === selected);
    const fixture = Array.from({length: 101}, (_, index) => ({
      ...example, seq: index, digest: String(index), value: index ? -80 : -45,
      ts: index ? example.ts : example.ts + 120,
    }));
    const ctx = chart.getContext("2d");
    const fillRect = ctx.fillRect;
    const cells = [];
    ctx.fillRect = function (x, y, width, height) {
      cells.push([x + width / 2, y + height / 2, this.fillStyle === "#bcef87"]);
      return fillRect.apply(this, arguments);
    };
    try {
      historyChart.update(fixture, selected, params);
      const background = getComputedStyle(document.getElementById("history-panel")).backgroundColor
        .slice(4, -1).split(",").map(Number);
      const scale = Math.min(2, window.devicePixelRatio || 1);
      return cells.map(([x, y, populated]) => {
        const pixel = ctx.getImageData(Math.floor(x * scale), Math.floor(y * scale), 1, 1).data;
        const alpha = pixel[3] / 255;
        const rgb = background.map((channel, i) => Math.round(channel * (1 - alpha) + pixel[i] * alpha));
        return { populated, color: "rgb(" + rgb.join(", ") + ")" };
      });
    } finally {
      ctx.fillRect = fillRect;
      historyChart.update(rows, selected, params);
    }
  })()`);
  const emptyHeatmapCell = heatmapColors.find(cell => !cell.populated);
  const filledHeatmapCells = heatmapColors.filter(cell => cell.populated);
  assert.equal(filledHeatmapCells.length, 2);
  assert.ok(emptyHeatmapCell);
  const heatmapRatios = filledHeatmapCells.map(cell => contrast(cell.color, emptyHeatmapCell.color));
  assert.ok(heatmapRatios.every(ratio => ratio >= 3), "sparse and dense heatmap cells contrast with empty cells");
  console.log("Chromium heatmap minimum populated-cell contrast " + Math.min(...heatmapRatios).toFixed(3) + ":1");

  await until(() => evaluate('(() => { const chart = document.getElementById("chart"); return chart.width > 0 && chart.getContext("2d").getImageData(0, 0, chart.width, chart.height).data.some((value, i) => i % 4 === 3 && value > 0); })()'));
  await evaluate('(() => { const canvas = document.getElementById("chart"); const box = canvas.getBoundingClientRect(); const kind = document.getElementById("history-chart-type"); const ctx = canvas.getContext("2d"); const original = ctx.fillRect; const marks = []; ctx.fillRect = function(x, y, w, h) { if (this.fillStyle === "#bcef87") marks.push([x + w / 2, y + h / 2]); return original.call(this, x, y, w, h); }; kind.dispatchEvent(new Event("change")); ctx.fillRect = original; const [x, y] = marks[0]; canvas.dispatchEvent(new PointerEvent("pointermove", {clientX: box.left + x, clientY: box.top + y})); })()');
  assert.match(await evaluate('document.getElementById("history-tooltip").textContent'), /dBm.*readings.*latest reading/);
  await evaluate('(() => { const kind = document.getElementById("history-chart-type"); kind.value = "scatter"; kind.dispatchEvent(new Event("change")); })()');
  assert.match(await evaluate('document.getElementById("history-peer").value'), /latency \(ms\)/);
  assert.match(await evaluate('document.getElementById("history-legend").textContent'), /Paired scatter.*9 pairs/);
  await evaluate('document.getElementById("history-inspect-peer").focus()');
  await call("Input.dispatchKeyEvent", { type: "keyDown", key: " ", code: "Space", windowsVirtualKeyCode: 32 });
  await call("Input.dispatchKeyEvent", { type: "keyUp", key: " ", code: "Space", windowsVirtualKeyCode: 32 });
  await until(() => evaluate('document.getElementById("evidence").open && document.getElementById("evidence-body").textContent.includes("latency")'));
  await evaluate('document.getElementById("evidence").close(); (() => { const type = document.getElementById("history-chart-type"); type.value = "line"; type.dispatchEvent(new Event("change")); })()');
  await evaluate('const picker = document.getElementById("series"); picker.value = Array.from(picker.options).find(option => option.text.includes("signal")).value; picker.dispatchEvent(new Event("change")); document.querySelector("#baseline-tools summary").click()');
  await until(() => evaluate('document.getElementById("baseline-comparison").textContent.includes("Previous")'));
  assert.equal(await evaluate('document.getElementById("baseline-form").hidden'), false);
  await evaluate('document.getElementById("baseline-minimum").value = "6"; document.querySelector("#baseline-form button[value=approve]").click()');
  await until(() => evaluate('document.getElementById("baseline-comparison").textContent.includes("minimum 6")'));
  await until(() => evaluate('!!document.querySelector("#baseline-comparison details summary")'));
  const baselineStatistics = await accessibleNode("#baseline-comparison details summary");
  assert.equal(baselineStatistics.name.value, "Current baseline statistics");
  await evaluate('document.querySelector("#baseline-comparison details summary").click()');
  assert.match(await evaluate('document.querySelector("#baseline-comparison details").innerText'), /10th to 90th percentile.*Median trend/s);
  await evaluate('document.querySelector("#baseline-comparison details button").click()');
  await until(() => evaluate('document.getElementById("evidence").open && document.getElementById("evidence-integrity").textContent === "Stored digest verified."'));
  await evaluate('document.getElementById("evidence").close()');
  await evaluate('document.querySelector("#wifi-tools summary").click()');
  await until(() => evaluate('document.getElementById("wifi-status").textContent.includes("9 associated-link observations")'));
  const signalArc = await accessibleNode("#wifi-diagnostics .wifi-radial");
  assert.equal(signalArc.role.value, "image");
  assert.match(signalArc.name.value, /^Latest observed signal -[0-9.]+ dBm$/);
  assert.match(signalArc.description.value, /^Synthetic replay · Good-quality reading at .*Longer arcs indicate stronger received signal/);
  assert.match(signalArc.description.value, /clips at −90 and −40 dBm/);
  const linkTable = await accessibleNode("#wifi-diagnostics table");
  assert.equal(linkTable.role.value, "table");
  assert.equal(linkTable.name.value, "Link observations");
  assert.equal((await accessibleNode("#wifi-diagnostics thead th")).role.value, "columnheader");
  const signalButtons = await Promise.all([1, 2].map(row =>
    accessibleNode(`#wifi-diagnostics tbody tr:nth-child(${row}) button`)));
  assert.ok(signalButtons.every(node => node.role.value === "button" && /^Inspect signal -[0-9.]+ dBm at /.test(node.name.value)));
  assert.notEqual(signalButtons[0].name.value, signalButtons[1].name.value);
  assert.match(await evaluate('document.getElementById("wifi-diagnostics").textContent'), /Channel metadata is unavailable/);
  assert.equal(await evaluate('document.querySelectorAll("#wifi-diagnostics .wifi-overlap").length'), 0);
  await evaluate('const band = document.getElementById("wifi-band"); band.value = "5"; band.dispatchEvent(new Event("change"))');
  await until(() => evaluate('document.getElementById("wifi-status").textContent.includes("0 associated-link observations")'));
  await evaluate('document.querySelector("#wifi-tools summary").click()');
  await evaluate('document.querySelector("#archive-tools summary").click()');
  await until(() => evaluate('document.getElementById("archive-status").textContent.includes("No archived measurements")'));
  await evaluate('document.querySelector("#archive-tools summary").click()');
  await evaluate('document.querySelector("#report-tools summary").click()');
  await until(() => evaluate('document.getElementById("report-type").options.length === 12'));
  await evaluate('document.getElementById("generate-report").requestSubmit()');
  await until(() => evaluate('document.getElementById("report-preview").textContent.includes("36 measurements")'));
  assert.equal(await evaluate('document.getElementById("export-report").disabled'), false);
  await until(() => evaluate('!!document.querySelector("#job-list [data-workflow=fixture-brief]")'));
  assert.match(await evaluate('document.querySelector("#job-list [data-workflow=verify-workstation] summary").textContent'), /failed/);
  await evaluate('window.verificationWorkflow = document.querySelector("#job-list [data-workflow=verify-workstation]"); window.verificationWorkflow.querySelector("summary").focus()');
  await call("Input.dispatchKeyEvent", { type: "keyDown", key: " ", code: "Space", windowsVirtualKeyCode: 32 });
  await call("Input.dispatchKeyEvent", { type: "keyUp", key: " ", code: "Space", windowsVirtualKeyCode: 32 });
  await until(() => evaluate('window.verificationWorkflow.querySelectorAll("[data-run-status]").length === 3'));
  assert.deepEqual(await evaluate('Array.from(window.verificationWorkflow.querySelectorAll("[data-run-status]"), row => row.dataset.runStatus)'), ["failed", "completed", "interrupted"]);
  assert.equal(await evaluate('window.verificationWorkflow.querySelectorAll("li button").length'), 1);
  assert.match(await evaluate('window.verificationWorkflow.textContent'), /Fixture failure.*Worker lease expired/);
  const workflowFields = await evaluate('Object.fromEntries(Array.from(window.verificationWorkflow.querySelectorAll("dt"), term => [term.textContent, term.nextElementSibling.textContent]))');
  assert.equal(workflowFields["Permissions"], "Private workstation state read and write");
  assert.equal(workflowFields["Trigger"], "Every 5 minutes");
  assert.equal(workflowFields["Execution lease"], "60 s");
  assert.equal(workflowFields["Stored result limit"], "64 KiB");
  await evaluate('document.getElementById("reload-jobs").click()');
  await until(() => evaluate('(() => { const node = document.querySelector("#job-list [data-workflow=verify-workstation]"); return node !== window.verificationWorkflow && node.open && node.querySelectorAll("[data-run-status]").length === 3; })()'));
  await evaluate('document.querySelector("#job-list [data-workflow=verify-workstation] [data-run-status=completed] button").click()');
  await until(() => evaluate('document.getElementById("report-preview").textContent.includes("overwatch.verification/v1")'));
  assert.match(await evaluate('document.getElementById("report-status").textContent'), /Viewing run \d+ of verify-workstation/);
  assert.equal(await evaluate('document.activeElement.id'), "report-preview");
  assert.equal(await evaluate('document.getElementById("export-report").disabled'), true);
  await evaluate('document.querySelector("#job-list [data-workflow=fixture-sensor-health] summary").click()');
  await until(() => evaluate('!!document.querySelector("#job-list [data-workflow=fixture-sensor-health] [data-run-status=completed] button")'));
  await evaluate('document.querySelector("#job-list [data-workflow=fixture-sensor-health] [data-run-status=completed] button").click()');
  await until(() => evaluate('document.getElementById("report-preview").textContent.includes("overwatch.sensor-diagnostics/v1")'));
  assert.match(await evaluate('document.getElementById("report-preview").textContent'), /fixture-sensor/);
  assert.equal(await evaluate('document.getElementById("export-report").disabled'), true);
  await evaluate('document.querySelector("#job-list [data-workflow=fixture-baseline] summary").click()');
  await until(() => evaluate('!!document.querySelector("#job-list [data-workflow=fixture-baseline] [data-run-status=completed] button")'));
  await evaluate('document.querySelector("#job-list [data-workflow=fixture-baseline] [data-run-status=completed] button").click()');
  await until(() => evaluate('document.getElementById("report-preview").textContent.includes("overwatch.baseline-evaluation/v1")'));
  assert.equal(await evaluate('document.getElementById("export-report").disabled'), true);
  await evaluate('document.querySelector("#job-list [data-workflow=fixture-availability] summary").click()');
  await until(() => evaluate('!!document.querySelector("#job-list [data-workflow=fixture-availability] [data-run-status=completed] button")'));
  await evaluate('document.querySelector("#job-list [data-workflow=fixture-availability] [data-run-status=completed] button").click()');
  await until(() => evaluate('document.getElementById("report-preview").textContent.includes("overwatch.asset-availability/v1")'));
  assert.equal(await evaluate('document.getElementById("export-report").disabled'), true);
  await evaluate('document.querySelector("#job-list [data-workflow=fixture-digest] summary").click()');
  await until(() => evaluate('!!document.querySelector("#job-list [data-workflow=fixture-digest] [data-run-status=completed] button")'));
  assert.match(await evaluate('document.querySelector("#job-list [data-workflow=fixture-digest]").textContent'), /Authorized local webhook/);
  await evaluate('document.querySelector("#job-list [data-workflow=fixture-digest] [data-run-status=completed] button").click()');
  await until(() => evaluate('document.getElementById("report-preview").textContent.includes("overwatch.notification-digest/v1")'));
  assert.equal(await evaluate('document.getElementById("export-report").disabled'), true);
  await evaluate('document.querySelector("#job-list [data-workflow=fixture-inventory] summary").click()');
  await until(() => evaluate('!!document.querySelector("#job-list [data-workflow=fixture-inventory] [data-run-status=completed] button")'));
  assert.match(await evaluate('document.querySelector("#job-list [data-workflow=fixture-inventory]").textContent'), /Authorized IPv4 prefix.*192\.168\.222\.99\/32.*Authorized local neighbor cache/);
  await evaluate('document.querySelector("#job-list [data-workflow=fixture-inventory] [data-run-status=completed] button").click()');
  await until(() => evaluate('document.getElementById("report-preview").textContent.includes("overwatch.inventory-scan/v1")'));
  assert.equal(await evaluate('document.getElementById("export-report").disabled'), true);
  await evaluate('document.querySelector("#job-list [data-workflow=fixture-brief] summary").click()');
  await until(() => evaluate('!!document.querySelector("#job-list [data-workflow=fixture-brief] [data-run-status=completed] button")'));
  await evaluate('document.querySelector("#job-list [data-workflow=fixture-brief] [data-run-status=completed] button").click()');
  await until(() => evaluate('document.getElementById("report-preview").textContent.includes("36 measurements") && document.getElementById("report-status").textContent.includes("fixture-brief")'));
  assert.equal(await evaluate('document.getElementById("export-report").disabled'), false);
  await evaluate(`{
    const original = window.fetch;
    window.fetch = async (...args) => {
      if (!String(args[0]).startsWith("/api/v1/job-result?")) return original(...args);
      window.fetch = original;
      const response = await original(...args);
      return new Promise(resolve => { window.releaseWorkflowResult = () => resolve(response); });
    };
    document.querySelector("#job-list [data-workflow=verify-workstation] [data-run-status=completed] button").click();
  }`);
  await until(() => evaluate('typeof window.releaseWorkflowResult === "function"'));
  await evaluate('document.querySelector("#job-list [data-workflow=fixture-brief] [data-run-status=completed] button").click()');
  await until(() => evaluate('document.getElementById("report-status").textContent.includes("fixture-brief")'));
  await evaluate('window.releaseWorkflowResult()');
  await delay(100);
  assert.match(await evaluate('document.getElementById("report-status").textContent'), /fixture-brief/);
  await evaluate('document.querySelector("#report-tools summary").click()');
  const observationTable = await accessibleNode("#observation-panel table");
  assert.equal(observationTable.role.value, "table");
  assert.equal(observationTable.name.value, "Observation log");
  assert.equal((await accessibleNode("#observation-panel th:last-child")).role.value, "columnheader");
  const inspect = await accessibleNode("#observations button");
  assert.equal(inspect.role.value, "button");
  assert.equal(inspect.name.value, await evaluate(`(() => {
    const cells = document.querySelector("#observations tr").cells;
    return \`Inspect \${cells[3].textContent} for \${cells[2].textContent}, \${cells[0].textContent}\`;
  })()`));
  assert.match((await accessibleNode("#findings .row summary")).name.value, /^Analysis for .+, .+, /);
  assert.match((await accessibleNode("#findings .row > .inline > button:first-child")).name.value, /^Observation for .+, .+, /);
  assert.match((await accessibleNode("#findings .row > .inline > button:last-child")).name.value, /^Review .+, .+, /);
  await evaluate('document.querySelector("#observations button").click()');
  await until(() => evaluate('document.getElementById("evidence").open'));
  assert.equal(await evaluate('JSON.parse(document.getElementById("evidence-body").textContent).verified'), true);
  await evaluate('document.getElementById("evidence").close()');
  await evaluate('Array.from(document.querySelectorAll("#findings .row")).find(row => row.textContent.includes("signal departed from its baseline")).querySelector("button:last-child").click()');
  await until(() => evaluate('document.getElementById("review").open'));
  const assessment = await evaluate('document.getElementById("review-assessment").textContent');
  assert.match(assessment, /Recorded observationWi-Fi · signal · /);
  assert.match(assessment, /SourceSynthetic replay · local \/ lab-gateway/);
  assert.match(assessment, /Measurement-7[02] dBm · good quality/);
  await evaluate('document.getElementById("review-observation").click()');
  await until(() => evaluate('document.getElementById("evidence").open && JSON.parse(document.getElementById("evidence-body").textContent).verified'));
  const { record: reviewObservation } = await evaluate('JSON.parse(document.getElementById("evidence-body").textContent)');
  assert.equal(reviewObservation.subject, "lab-gateway");
  assert.equal(reviewObservation.source, "synthetic");
  assert.equal(reviewObservation.quality, "good");
  assert.equal(await evaluate('document.getElementById("evidence-asset").hidden && !document.querySelector("#evidence-asset button")'), true);
  await evaluate('document.getElementById("evidence").close()');
  assert.match(assessment, /assigns advisory severity/);
  assert.match(assessment, /leaves the cause open/);
  assert.match(assessment, /compare with an independent measurement/);
  await evaluate('document.querySelector("#finding-hypotheses summary").click()');
  await until(() => evaluate('document.getElementById("correlation-links").textContent.includes("weight") && !document.getElementById("new-hypothesis").hidden'));
  assert.match(await evaluate('document.getElementById("finding-correlation-chart").getAttribute("aria-label")'), /recorded 120s lookback/);
  assert.equal(await evaluate('document.getElementById("finding-correlation").hidden'), false);
  assert.match(await evaluate('document.getElementById("correlation-anchor-label").textContent'), /Finding · lab-gateway · signal/);
  const relationshipButton = '#correlation-links [data-relationship="related"] button';
  assert.match(await evaluate(`document.getElementById(document.querySelector(${JSON.stringify(relationshipButton)}).getAttribute("aria-describedby")).textContent`), /^Related finding · .*weight \d+/);
  await evaluate(`document.querySelector(${JSON.stringify(relationshipButton)}).focus()`);
  await call("Input.dispatchKeyEvent", { type: "keyDown", key: " ", code: "Space", windowsVirtualKeyCode: 32 });
  await call("Input.dispatchKeyEvent", { type: "keyUp", key: " ", code: "Space", windowsVirtualKeyCode: 32 });
  await until(() => evaluate('document.getElementById("evidence").open && JSON.parse(document.getElementById("evidence-body").textContent).verified'));
  const relatedEvidence = await evaluate('JSON.parse(document.getElementById("evidence-body").textContent).record');
  await evaluate('document.getElementById("evidence").close()');
  await evaluate('document.getElementById("new-hypothesis").click(); document.getElementById("hypothesis-name").value = "test-context"; document.getElementById("hypothesis-statement").value = "A separate workload change could explain the timing."; document.getElementById("hypothesis-missing").value = "The fixture workload history."; document.getElementById("hypothesis-validation").value = "Compare the authorized workload log."; document.getElementById("hypothesis-form").requestSubmit()');
  await until(() => evaluate('document.getElementById("hypothesis-list").textContent.includes("A separate workload change")'));
  await evaluate('document.getElementById("replay-finding").click()');
  await until(() => evaluate('document.getElementById("replay-output").textContent.includes("reproduced")'));
  assert.match(await evaluate('document.getElementById("replay-status").textContent'), /Evidence completeness: complete · Measurement quality: good/);
  assert.match(await evaluate('document.getElementById("finding-baseline-chart").getAttribute("aria-label")'), /reproduced mean.*dBm.*Dashed bounds/);
  assert.ok(await evaluate('document.querySelectorAll("#finding-baseline-rows tr").length >= 6'));
  await until(() => evaluate('["finding-baseline-chart", "finding-correlation-chart"].every(id => { const chart = document.getElementById(id); return chart.width > 0 && chart.getContext("2d").getImageData(0, 0, chart.width, chart.height).data.some((value, i) => i % 4 === 3 && value > 0); })'));
  await evaluate('document.querySelector("#finding-baseline-rows button").focus()');
  await call("Input.dispatchKeyEvent", { type: "keyDown", key: " ", code: "Space", windowsVirtualKeyCode: 32 });
  await call("Input.dispatchKeyEvent", { type: "keyUp", key: " ", code: "Space", windowsVirtualKeyCode: 32 });
  await until(() => evaluate('document.getElementById("evidence").open && JSON.parse(document.getElementById("evidence-body").textContent).verified'));
  await evaluate('document.getElementById("evidence").close()');
  await evaluate('const action = document.getElementById("review-action"); action.value = "note"; action.dispatchEvent(new Event("change"))');
  await checkBoundary("#review-value", "#review");
  await evaluate('document.getElementById("review-value").value = "Synthetic analyst note"; document.getElementById("add-review").requestSubmit()');
  await until(() => evaluate('document.getElementById("review-entries").textContent.includes("Synthetic analyst note")'));
  await evaluate('document.getElementById("review").close()');
  await evaluate('document.querySelector("#alert-history summary").click()');
  await until(() => evaluate('document.getElementById("alert-history-list").textContent.includes("available in app")'));
  await until(() => evaluate('document.getElementById("alert-history-list").textContent.includes("Webhook delivered · 1 attempt")'));
  const priorityFilter = '#alert-filters [name="min_priority"]';
  assert.equal((await accessibleNode(priorityFilter)).name.value, "Minimum priority");
  await evaluate(`(() => {
    const field = document.querySelector(${JSON.stringify(priorityFilter)});
    field.focus();
    field.value = "4";
    field.dispatchEvent(new Event("change", { bubbles: true }));
  })()`);
  await until(() => evaluate('document.getElementById("alert-filter-status").textContent === "0 matching entries." && document.getElementById("alert-count").textContent === "0"'));
  assert.equal(await evaluate(`document.activeElement.matches(${JSON.stringify(priorityFilter)})`), true);
  await evaluate(`(() => {
    const current = document.getElementById("alert-filters");
    current.elements.min_priority.value = "0";
    current.elements.state.value = "resolved";
    current.elements.state.dispatchEvent(new Event("change", { bubbles: true }));
    const decision = document.getElementById("alert-history-filters").elements.event;
    decision.value = "resolved";
    decision.dispatchEvent(new Event("change", { bubbles: true }));
  })()`);
  await until(() => evaluate('document.getElementById("alert-filter-status").textContent === "1 matching entry." && document.querySelectorAll("#alerts .row").length === 1 && document.getElementById("alerts").textContent.includes("resolved")'));
  await until(() => evaluate('document.getElementById("alert-history-filter-status").textContent === "1 matching entry." && document.querySelectorAll("#alert-history-list .row").length === 1'));
  await evaluate('const until = document.getElementById("until"); const cutoff = new Date(1780000700 * 1000); until.value = new Date(cutoff.getTime() - cutoff.getTimezoneOffset() * 60000).toISOString().slice(0, 19); until.dispatchEvent(new Event("change"));');
  await until(() => evaluate('document.getElementById("alert-panel").hidden && document.getElementById("findings").textContent.includes("Review activity after the playback cutoff")'));
  assert.equal(await evaluate('document.getElementById("alert-webhook-settings").hidden'), true);
  await until(() => evaluate('document.getElementById("alert-history-list").textContent.includes("No alert events in this view.")'));
  assert.match(await evaluate('document.getElementById("activity-status").textContent'), /Synthetic replay playback/);
  await until(() => evaluate('document.getElementById("baseline-comparison").textContent.includes("Default rolling policy")'));
  assert.equal(await evaluate('document.getElementById("baseline-form").hidden'), true);
  await evaluate('document.querySelector("#baseline-tools summary").click()');
  await evaluate('Array.from(document.querySelectorAll("#findings .row")).find(row => row.textContent.includes("signal departed from its baseline")).querySelector("button:last-child").click()');
  await until(() => evaluate('document.getElementById("review-entries").textContent.includes("No review activity")'));
  assert.equal(await evaluate('document.getElementById("add-review").hidden'), true);
  await evaluate('document.getElementById("review-observation").click()');
  await until(() => evaluate('document.getElementById("evidence").open && JSON.parse(document.getElementById("evidence-body").textContent).verified'));
  assert.deepEqual(await evaluate('JSON.parse(document.getElementById("evidence-body").textContent).record'), reviewObservation);
  await evaluate('document.getElementById("evidence").close()');
  await evaluate('document.querySelector("#finding-hypotheses summary").click()');
  await until(() => evaluate('document.getElementById("hypothesis-list").textContent.includes("shared-change")'));
  assert.match(await evaluate('document.getElementById("finding-correlation-legend").textContent'), /Synthetic replay playback/);
  await evaluate(`document.querySelector(${JSON.stringify(relationshipButton)}).click()`);
  await until(() => evaluate('document.getElementById("evidence").open && JSON.parse(document.getElementById("evidence-body").textContent).verified'));
  assert.deepEqual(await evaluate('JSON.parse(document.getElementById("evidence-body").textContent).record'), relatedEvidence);
  await evaluate('document.getElementById("evidence").close()');
  await evaluate('document.getElementById("replay-finding").click()');
  await until(() => evaluate('document.getElementById("finding-baseline-legend").textContent.includes("Synthetic replay playback")'));
  assert.equal(await evaluate('document.getElementById("new-hypothesis").hidden'), true);
  assert.equal(await evaluate('document.getElementById("hypothesis-list").textContent.includes("test-context")'), false);
  await evaluate('document.getElementById("review").close(); document.getElementById("module").value = "radio"; document.getElementById("return-live").click()');
  try {
    await until(() => evaluate('!document.getElementById("radio-replay").hidden'));
  } catch (error) {
    const view = await evaluate(`({
      source: document.getElementById("source").value,
      module: document.getElementById("module").value,
      historical: !!document.getElementById("until").value,
      status: document.getElementById("connection").textContent,
      error: document.getElementById("error").textContent,
      requests: performance.getEntriesByType("resource").slice(-12).map(entry => ({
        path: new URL(entry.name).pathname, status: entry.responseStatus, durationMs: Math.round(entry.duration),
      })),
    })`);
    throw new Error(`Chromium did not return to live Radio: ${JSON.stringify(view)}`, { cause: error });
  }
  assert.match(await evaluate('document.getElementById("spectrum").getAttribute("aria-label")'), /Synthetic spectrum/);
  const frame = await accessibleNode("#radio-frame");
  assert.equal(frame.role.value, "slider");
  assert.equal(frame.name.value.trim(), "Frame");
  assert.equal(frame.value.value, 18);
  assert.match(frame.description.value, /^Frame 18 of 18 · 2026-.*Z ·/);
  await evaluate('document.querySelector("#radio-bin-values summary").focus()');
  await call("Input.dispatchKeyEvent", { type: "keyDown", key: " ", code: "Space", windowsVirtualKeyCode: 32 });
  await call("Input.dispatchKeyEvent", { type: "keyUp", key: " ", code: "Space", windowsVirtualKeyCode: 32 });
  await until(() => evaluate('document.querySelector("#radio-bin-table tbody").rows.length === 48'));
  assert.equal((await accessibleNode("#radio-bin-table")).role.value, "table");
  assert.equal((await accessibleNode("#radio-bin-table tbody th")).role.value, "rowheader");
  assert.match(await evaluate('document.querySelector("#radio-bin-table caption").textContent'), /^Synthetic spectrum .*18 frames$/);
  assert.equal(await evaluate('document.querySelector("#radio-bin-table tbody td").textContent'), "-87.5");
  await evaluate('document.getElementById("radio-frame").focus()');
  await call("Input.dispatchKeyEvent", { type: "keyDown", key: "Home", code: "Home", windowsVirtualKeyCode: 36 });
  assert.match(await evaluate('document.getElementById("radio-frame").getAttribute("aria-valuetext")'), /^Frame 1 of 18, 2026-.*Z$/);
  assert.equal(await evaluate('document.querySelector("#radio-bin-table tbody td").textContent'), "-88");
  assert.match(await evaluate('document.querySelector("#radio-bin-table caption").textContent'), /across 1 frame$/);
  await call("Input.dispatchKeyEvent", { type: "keyUp", key: "Home", code: "Home", windowsVirtualKeyCode: 36 });
  await call("Input.dispatchKeyEvent", { type: "keyDown", key: "End", code: "End", windowsVirtualKeyCode: 35 });
  await call("Input.dispatchKeyEvent", { type: "keyUp", key: "End", code: "End", windowsVirtualKeyCode: 35 });
  assert.match(await evaluate('document.getElementById("radio-frame").getAttribute("aria-valuetext")'), /^Frame 18 of 18, 2026-.*Z$/);
  await evaluate('document.getElementById("radio-crossings-only").focus()');
  await call("Input.dispatchKeyEvent", { type: "keyDown", key: " ", code: "Space", windowsVirtualKeyCode: 32 });
  await call("Input.dispatchKeyEvent", { type: "keyUp", key: " ", code: "Space", windowsVirtualKeyCode: 32 });
  assert.equal(await evaluate('document.getElementById("radio-crossings-only").checked'), true);
  const selectSpectrumFrame = value => evaluate(`(() => { const frame = document.getElementById("radio-frame"); frame.value = ${value}; frame.dispatchEvent(new Event("input")); })()`);
  const crossingRows = () => evaluate('Array.from(document.querySelector("#radio-bin-table tbody").rows, row => [row.cells[0].textContent, row.cells[row.cells.length - 1].textContent])');
  await selectSpectrumFrame(6);
  assert.deepEqual(await crossingRows(), [["101.3", "Reached or exceeded threshold · -71.2 → -64.1 dBFS"]]);
  assert.match(await evaluate('document.getElementById("radio-crossing-window").textContent'), /Previous frame 2026-.*Z/);
  await selectSpectrumFrame(8);
  assert.deepEqual(await crossingRows(), [["101.2", "Reached or exceeded threshold · -67.6 → -65 dBFS"]]);
  await selectSpectrumFrame(10);
  await evaluate('(() => { const comparison = document.getElementById("radio-compare"); comparison.value = "first"; comparison.dispatchEvent(new Event("change")); })()');
  assert.deepEqual(await crossingRows(), [["101.6", "Fell below threshold · -62 → -67.5 dBFS"]]);
  assert.match(await evaluate('document.getElementById("radio-bin-reference").textContent'), new RegExp(new Date(1780000000 * 1000).toISOString().slice(0, -5)));
  assert.match(await evaluate('document.getElementById("radio-crossing-window").textContent'), new RegExp(new Date(1780000240 * 1000).toISOString().slice(0, -5)));
  await evaluate('(() => { const comparison = document.getElementById("radio-compare"); comparison.value = "off"; comparison.dispatchEvent(new Event("change")); })()');
  await selectSpectrumFrame(2);
  assert.deepEqual(await crossingRows(), []);
  assert.match(await evaluate('document.getElementById("radio-crossing-window").textContent'), /No threshold crossings/);
  await selectSpectrumFrame(1);
  assert.deepEqual(await crossingRows(), []);
  assert.equal(await evaluate('document.getElementById("radio-bin-crossing").hidden'), true);
  assert.match(await evaluate('document.getElementById("radio-crossing-window").textContent'), /No earlier frame/);
  await evaluate('document.getElementById("radio-crossings-only").click()');
  await selectSpectrumFrame(18);
  assert.equal(await evaluate('document.querySelector("#activity-rows tr td").textContent'), "Radio");
  assert.equal(await evaluate('document.querySelectorAll("#activity-rows tr").length'), 1);
  await evaluate('(() => { const picker = document.getElementById("activity-window"); picker.value = "300"; picker.dispatchEvent(new Event("change")); })()');
  assert.equal(await evaluate('document.querySelector("#activity-rows tr td:nth-child(2)").textContent'), "6");
  assert.match(await evaluate('document.getElementById("waterfall").getAttribute("aria-label")'), /18 sequential frames/);
  await evaluate('const radioBand = document.getElementById("radio-band"); radioBand.value = "high"; radioBand.dispatchEvent(new Event("change"));');
  assert.match(await evaluate('document.getElementById("radio-summary").textContent'), /100.4–102.7 MHz/);
  await evaluate('document.getElementById("radio-low").value = "98.2"; document.getElementById("radio-high").value = "99.6"; document.getElementById("radio-range").requestSubmit()');
  assert.match(await evaluate('document.getElementById("radio-summary").textContent'), /98.2–99.6 MHz/);
  await evaluate('document.getElementById("radio-pan-right").click()');
  assert.match(await evaluate('document.getElementById("radio-summary").textContent'), /98.6–100.0 MHz/);
  await evaluate('document.getElementById("radio-palette").value = "gray"; document.getElementById("radio-dark").value = "-100"; document.getElementById("radio-bright").value = "-40"; document.getElementById("radio-colors").requestSubmit(); const threshold = document.getElementById("radio-threshold"); threshold.value = "-70"; threshold.dispatchEvent(new Event("change"))');
  assert.match(await evaluate('document.getElementById("radio-legend").textContent'), /-100 to -40 dBFS.*-70 dBFS/);
  await evaluate('const comparison = document.getElementById("radio-compare"); comparison.value = "first"; comparison.dispatchEvent(new Event("change"))');
  assert.match(await evaluate('document.getElementById("radio-summary").textContent'), /Occupancy change.*Noise change/);
  assert.equal(await evaluate('document.querySelector("#radio-bin-table tbody th").textContent'), "98.6");
  assert.equal(await evaluate('document.getElementById("radio-bin-reference").hidden'), false);
  assert.match(await evaluate('document.querySelector("#radio-bin-table caption").textContent'), /at or above -70 dBFS/);
  await evaluate('for (const [id, epoch] of [["since",1780000030],["until",1780000090]]) { const field = document.getElementById(id); const date = new Date(epoch * 1000); field.value = new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 19); field.dispatchEvent(new Event("change")); }');
  await until(() => evaluate('document.getElementById("radio-frame").max === "3"'));
  assert.match(await evaluate('document.getElementById("radio-summary").textContent'), /Occupancy 20.0% · Noise floor -83 dBFS/);
  assert.match(await evaluate('document.getElementById("waterfall").getAttribute("aria-label")'), /3 sequential frames/);
  assert.match((await accessibleNode("#waterfall")).name.value, /98.6 to 100.0 MHz.*newest first.*-100 to -40 dBFS/);
  const waterfallLabels = await evaluate(`(() => {
    const labels = [];
    const originalFillText = CanvasRenderingContext2D.prototype.fillText;
    try {
      CanvasRenderingContext2D.prototype.fillText = function (text, ...args) {
        if (this.canvas.id === "waterfall") labels.push(text);
        originalFillText.call(this, text, ...args);
      };
      document.getElementById("radio-frame").dispatchEvent(new Event("input"));
    } finally {
      CanvasRenderingContext2D.prototype.fillText = originalFillText;
    }
    return labels;
  })()`);
  assert.deepEqual(waterfallLabels, ["UTC", new Date(1780000090 * 1000).toISOString().slice(11, 19),
    new Date(1780000030 * 1000).toISOString().slice(11, 19), "98.6", "100.0 MHz"]);
  await evaluate(`(() => {
    const plot = document.getElementById("waterfall");
    const bounds = plot.getBoundingClientRect();
    plot.dispatchEvent(new MouseEvent("click", { clientX: bounds.left + 66, clientY: bounds.bottom - 27 }));
  })()`);
  assert.equal(await evaluate('document.getElementById("radio-frame").valueAsNumber'), 1);
  assert.equal(await evaluate('document.getElementById("waterfall-reading").textContent'),
    `${new Date(1780000030 * 1000).toISOString().replace(".000Z", "Z")} · 98.6 MHz · -83 dBFS`);
  assert.equal(await evaluate('document.querySelector("#radio-bin-table tbody td").textContent'), "-83");
  const frequency = await accessibleNode("#waterfall-frequency");
  assert.equal(frequency.role.value, "slider");
  assert.equal(frequency.name.value.trim(), "Waterfall frequency");
  assert.equal((await accessibleNode("#waterfall-reading")).role.value, "status");
  await evaluate('document.getElementById("waterfall-frequency").focus()');
  await call("Input.dispatchKeyEvent", { type: "keyDown", key: "ArrowRight", code: "ArrowRight", windowsVirtualKeyCode: 39 });
  await call("Input.dispatchKeyEvent", { type: "keyUp", key: "ArrowRight", code: "ArrowRight", windowsVirtualKeyCode: 39 });
  assert.equal(await evaluate('document.activeElement.id'), "waterfall-frequency");
  assert.equal(await evaluate('document.activeElement.getAttribute("aria-valuetext")'), "98.7 MHz, -83 dBFS");
  assert.equal(await evaluate('document.getElementById("waterfall-reading").textContent'),
    `${new Date(1780000030 * 1000).toISOString().replace(".000Z", "Z")} · 98.7 MHz · -83 dBFS`);
  await evaluate('document.getElementById("radio-frame").focus()');
  await call("Input.dispatchKeyEvent", { type: "keyDown", key: "ArrowRight", code: "ArrowRight", windowsVirtualKeyCode: 39 });
  await call("Input.dispatchKeyEvent", { type: "keyUp", key: "ArrowRight", code: "ArrowRight", windowsVirtualKeyCode: 39 });
  assert.equal(await evaluate('document.getElementById("waterfall-reading").textContent'),
    `${new Date(1780000060 * 1000).toISOString().replace(".000Z", "Z")} · 98.7 MHz · -86 dBFS`);
  await call("Input.dispatchKeyEvent", { type: "keyDown", key: "Home", code: "Home", windowsVirtualKeyCode: 36 });
  await call("Input.dispatchKeyEvent", { type: "keyUp", key: "Home", code: "Home", windowsVirtualKeyCode: 36 });
  await evaluate('document.getElementById("radio-play").click()');
  await until(() => evaluate('document.getElementById("radio-frame").valueAsNumber >= 2'));
  await evaluate('if (document.getElementById("radio-play").textContent === "Pause") document.getElementById("radio-play").click()');
  assert.equal(await evaluate('document.getElementById("radio-play").textContent'), "Play");
  await evaluate('const originalCreate = URL.createObjectURL; const originalAnchor = HTMLAnchorElement.prototype.click; URL.createObjectURL = blob => { blob.arrayBuffer().then(buffer => { window.spectrumExportSignature = Array.from(new Uint8Array(buffer).slice(0, 8)); }); return originalCreate.call(URL, blob); }; HTMLAnchorElement.prototype.click = function () { window.spectrumExportName = this.download; }; document.getElementById("radio-export").click()');
  await until(() => evaluate('Array.isArray(window.spectrumExportSignature) && !!window.spectrumExportName'));
  assert.deepEqual(await evaluate('window.spectrumExportSignature'), [137, 80, 78, 71, 13, 10, 26, 10]);
  assert.match(await evaluate('window.spectrumExportName'), /^overwatch-synthetic-spectrum-1780000[0-9]+\.png$/);
  await evaluate('URL.createObjectURL = originalCreate; HTMLAnchorElement.prototype.click = originalAnchor');
  await evaluate(`(() => {
    URL.createObjectURL = blob => { blob.text().then(text => { window.radioEvidenceJSON = text; }); return originalCreate.call(URL, blob); };
    HTMLAnchorElement.prototype.click = function () { window.radioEvidenceName = this.download; };
    document.getElementById("radio-evidence-export").click();
  })()`);
  await until(() => evaluate('!!window.radioEvidenceJSON && !!window.radioEvidenceName'));
  const radioEvidence = JSON.parse(await evaluate('window.radioEvidenceJSON'));
  const radioEvidencePayload = JSON.parse(radioEvidence.evidence_json);
  assert.equal(await evaluate('window.radioEvidenceName'), "overwatch-synthetic-radio-evidence.json");
  assert.equal(radioEvidence.schema, "overwatch.radio-evidence/v1");
  assert.equal(createHash("sha256").update(radioEvidence.evidence_json).digest("hex"), radioEvidence.sha256);
  assert.equal(createHash("sha256").update(radioEvidencePayload.fixture_json).digest("hex"), radioEvidencePayload.fixture_sha256);
  assert.deepEqual([radioEvidencePayload.source, radioEvidencePayload.since, radioEvidencePayload.until], ["synthetic", 1780000030, 1780000090]);
  await evaluate('URL.createObjectURL = originalCreate; HTMLAnchorElement.prototype.click = originalAnchor');
  await evaluate('(() => { for (const id of ["since", "until"]) document.getElementById(id).value = ""; const source = document.getElementById("source"); source.value = "local"; source.dispatchEvent(new Event("change")); })()');
  await until(() => evaluate('!document.getElementById("radio-replay").hidden && document.getElementById("radio-title").textContent === "RTL-SDR receiver history"'));
  assert.equal(await evaluate('document.getElementById("radio-receiver-discovery").hidden'), false);
  assert.equal(await evaluate('document.getElementById("radio-receiver-result").textContent'), "");
  await evaluate('document.getElementById("radio-check-receivers").click()');
  await until(() => evaluate('!document.getElementById("radio-check-receivers").disabled'));
  assert.match(await evaluate('document.getElementById("radio-receiver-result").textContent'),
    /^(USB candidates · RTL-SDR: \d+ · Airspy: \d+|No supported receiver USB identifiers were found|USB receiver discovery is unavailable)/);
  assert.match(await evaluate('document.getElementById("radio-monitor-status").textContent'),
    /^Monitor idle · 2 retained frames · Latest frame .+ · Last session: Stopped cleanly at /);
  assert.equal((await accessibleNode("#radio-monitor-status")).role.value, "status");
  assert.match(await evaluate('document.getElementById("spectrum").getAttribute("aria-label")'), /RTL-SDR receiver spectrum.*Peak -80 relative dB/);
  assert.match(await evaluate('document.getElementById("radio-legend").textContent'), /Uncalibrated receiver power/);
  assert.equal(await evaluate('!document.getElementById("waterfall").hidden && !document.getElementById("radio-play").hidden'), true);
  assert.match(await evaluate('document.getElementById("waterfall").getAttribute("aria-label")'), /2 retained frames/);
  assert.match((await accessibleNode("#waterfall")).name.value, /Uncalibrated power.*relative dB/);
  assert.equal(await evaluate('document.getElementById("waterfall-reading").textContent'), "");
  await evaluate('const timeline = document.getElementById("radio-frame"); timeline.value = "1"; timeline.dispatchEvent(new Event("input"))');
  assert.match(await evaluate('document.getElementById("radio-summary").textContent'), /Frame 1 of 2/);
  assert.match(await evaluate('document.getElementById("waterfall-frequency").getAttribute("aria-valuetext")'), /MHz, -90 relative dB$/);
  await evaluate('document.getElementById("radio-bin-values").open = true');
  await until(() => evaluate('document.querySelector("#radio-bin-table tbody").rows.length === 4'));
  assert.match(await evaluate('document.querySelector("#radio-bin-table caption").textContent'), /^Uncalibrated RTL-SDR receiver power/);
  assert.equal(await evaluate('document.getElementById("radio-bin-power").textContent'), "Power (relative dB)");
  assert.equal(await evaluate('document.querySelector("#radio-bin-table tbody tr:nth-child(2) td").textContent'), "-80");
  const evolvingPlayback = await evaluate(`(() => {
    const play = document.getElementById("radio-play");
    const summary = document.getElementById("radio-summary");
    const sample = ts => ({ ts, bins: [-90, -80, -85, -95] });
    const history = (...timestamps) => ({
      source: "local", recorded: true, start_mhz: 100, step_mhz: 0.025,
      frames: timestamps.map(sample),
    });
    const nativeSetInterval = window.setInterval;
    const states = [];
    let tick;
    try {
      window.setInterval = callback => {
        tick = callback;
        return nativeSetInterval(callback, 60_000);
      };
      radioReplay.show(history(100, 110, 120), 0, Infinity);
      document.getElementById("radio-frame").value = "3";
      play.click();
      tick();
      radioReplay.show(history(110, 120, 130), 0, Infinity);
      states.push([play.textContent, summary.textContent]);
      tick();
      tick();
      states.push([play.textContent, summary.textContent]);
      radioReplay.show(history(100, 110, 120), 0, Infinity);
      const frame = document.getElementById("radio-frame");
      const frequency = document.getElementById("waterfall-frequency");
      const reading = document.getElementById("waterfall-reading");
      frame.value = "3";
      frequency.value = "1";
      frequency.dispatchEvent(new Event("input"));
      radioReplay.show(history(110, 120, 130), 0, Infinity);
      states.push([frame.valueAsNumber, reading.textContent]);
      radioReplay.show(history(130, 140, 150), 0, Infinity);
      states.push([frame.valueAsNumber, reading.textContent]);
    } finally {
      if (play.textContent === "Pause") play.click();
      window.setInterval = nativeSetInterval;
    }
    return states;
  })()`);
  assert.equal(evolvingPlayback[0][0], "Pause");
  assert.match(evolvingPlayback[0][1], /^Frame 1 of 3 · 1970-01-01T00:01:50Z/);
  assert.equal(evolvingPlayback[1][0], "Play");
  assert.match(evolvingPlayback[1][1], /^Frame 2 of 3 · 1970-01-01T00:02:00Z/);
  assert.deepEqual(evolvingPlayback[2], [2, "1970-01-01T00:02:00Z · 100.025 MHz · -80 relative dB"]);
  assert.deepEqual(evolvingPlayback[3], [3, ""]);
  await evaluate('(() => { const source = document.getElementById("source"); source.value = "synthetic"; source.dispatchEvent(new Event("change")); })()');
  await until(() => evaluate('document.getElementById("radio-title").textContent === "Synthetic spectrum replay" && !document.getElementById("waterfall").hidden'));
  assert.equal(await evaluate('document.getElementById("radio-monitor-status").hidden'), true);
  assert.equal(await evaluate('document.getElementById("radio-receiver-discovery").hidden'), true);
  assert.equal(await evaluate('document.getElementById("radio-receiver-result").textContent'), "");
  await saveCompactLayout();
  await evaluate('document.getElementById("dashboard-destination").value = "radio-replay"; document.getElementById("dashboard-navigation").requestSubmit()');
  await until(() => evaluate('!document.getElementById("radio-replay").hidden && !document.getElementById("radio-replay").classList.contains("layout-hidden")'));
  assert.match(await evaluate('document.activeElement.textContent'), /Synthetic spectrum replay/);
  assert.equal(await evaluate('document.activeElement.tabIndex'), -1);
  await verifyReloadedLayout();
  await call("Emulation.setDeviceMetricsOverride", { width: 390, height: 844, deviceScaleFactor: 2, mobile: true });
  await until(() => evaluate("screen.width === 390"));
  await evaluate('document.getElementById("availability-matrix").open = true');
  await until(() => evaluate('!document.getElementById("availability-table").hidden'));
  assert.equal(await evaluate('(() => { const matrix = document.getElementById("availability-table").parentElement; return matrix.scrollWidth > matrix.clientWidth && document.documentElement.scrollWidth <= 390; })()'), true);
  await call("Emulation.setDeviceMetricsOverride", { width: 320, height: 720, deviceScaleFactor: 2, mobile: true });
  await until(() => evaluate("screen.width === 320"));
  const reflow = await evaluate('(() => { const matrix = document.getElementById("availability-table").parentElement; return [matrix.scrollWidth > matrix.clientWidth, document.documentElement.scrollWidth]; })()');
  assert.deepEqual(reflow, [true, 320], "the availability matrix scrolls inside the dashboard at 320px");
  await evaluate('(() => { const source = document.getElementById("source"); source.value = "synthetic"; source.dispatchEvent(new Event("change")); document.getElementById("activity-view").open = true; })()');
  await until(() => evaluate('!document.getElementById("activity-chart").hidden && document.getElementById("activity-chart").width > 0'));
  assert.match(await evaluate('document.getElementById("activity-status").textContent'), /Synthetic replay/);
  const overflow = await evaluate('Array.from(document.querySelectorAll("main, .summary, .summary > div, .filters, .filters > div, .panels, .panel, .panel header select, .intro, .row")).filter(node => node.getBoundingClientRect().right > 320).map(node => [node.tagName, node.className, node.id, node.getBoundingClientRect().right])');
  assert.deepEqual(overflow, []);
  assert.equal(await evaluate('document.documentElement.scrollWidth <= 320'), true);
  await evaluate('document.getElementById("lock").click()');
  assert.equal(await evaluate('!document.querySelector("#radio-bin-table tbody").rows.length && !document.getElementById("radio-bin-reference").textContent'), true);
  assert.equal(await evaluate('!document.getElementById("radio-crossings-only").checked && !document.getElementById("radio-crossing-window").textContent'), true);
  assert.equal(await evaluate('document.getElementById("workspace").hidden'), true);
  assert.equal(await evaluate('document.getElementById("retention-module").options.length'), 0);
  assert.equal(await evaluate('document.getElementById("retention-effective").textContent'), "");
  assert.equal(await evaluate('document.getElementById("evidence-body").textContent'), "");
  assert.equal(await evaluate('document.getElementById("evidence-summary").children.length'), 0);
  assert.equal(await evaluate('document.getElementById("evidence-integrity").textContent'), "");
  assert.equal(await evaluate('document.getElementById("activity-rows").textContent'), "");
  assert.equal(await evaluate('document.getElementById("activity-chart").width'), 0);
  assert.equal(await evaluate('document.getElementById("finding-baseline-rows").children.length'), 0);
  assert.equal(await evaluate('document.getElementById("finding-correlation-chart").width'), 0);
  assert.equal(await evaluate('document.getElementById("correlation-links").children.length'), 0);
  assert.equal(await evaluate('document.getElementById("history-reading").options.length'), 0);
  assert.equal(await evaluate('document.getElementById("chart").width'), 0);
  assert.equal(await evaluate('document.getElementById("availability-table").tBodies[0].textContent'), "");
  assert.deepEqual(faults, []);
  console.log("Chromium dashboard flow passed");
} finally {
  connection?.close();
  if (browser.pid && browser.exitCode === null && browser.signalCode === null) {
    const exited = once(browser, "exit");
    const forceExit = setTimeout(() => browser.kill("SIGKILL"), 3000);
    try {
      browser.kill();
      await exited;
    } finally {
      clearTimeout(forceExit);
    }
  }
  await rm(directory, { recursive: true, force: true, maxRetries: 8 });
}
