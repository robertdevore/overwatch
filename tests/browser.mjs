/* Chromium DevTools smoke test. Requires Node 22+ and a Chromium executable. */
import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { once } from "node:events";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { setTimeout as delay } from "node:timers/promises";

const [base, keyFile] = process.argv.slice(2);
const directory = await mkdtemp(join(tmpdir(), "overwatch-browser-"));
const browser = spawn(process.env.OVERWATCH_BROWSER, [
  "--headless", "--remote-debugging-port=0", "--disable-gpu",
  "--disable-background-networking", "--no-first-run", "--no-default-browser-check",
  "--disable-component-update", "--user-data-dir=" + directory, "about:blank",
], { stdio: "ignore" });
let connection;

async function until(check) {
  for (let attempt = 0; attempt < 100; attempt++) {
    const value = await check();
    if (value) return value;
    await delay(50);
  }
  throw new Error("Browser condition did not become true");
}

try {
  const port = await until(async () => {
    try {
      return (await readFile(join(directory, "DevToolsActivePort"), "utf8")).split("\n")[0];
    } catch { return null; }
  });
  const targets = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
  connection = new WebSocket(targets.find(target => target.type === "page").webSocketDebuggerUrl);
  await once(connection, "open");
  let cursor = 0;
  const pending = new Map();
  const faults = [];
  connection.addEventListener("message", event => {
    const message = JSON.parse(event.data);
    if (message.method === "Runtime.exceptionThrown") faults.push(message.params.exceptionDetails.text);
    if (message.id && pending.has(message.id)) {
      pending.get(message.id)(message);
      pending.delete(message.id);
    }
  });
  async function call(method, params = {}) {
    const id = ++cursor;
    const response = await new Promise(resolve => {
      pending.set(id, resolve);
      connection.send(JSON.stringify({ id, method, params }));
    });
    if (response.error) throw new Error(response.error.message);
    return response.result;
  }
  async function evaluate(expression) {
    const result = await call("Runtime.evaluate", { expression, returnByValue: true });
    if (result.exceptionDetails) throw new Error(result.exceptionDetails.exception?.description ?? result.exceptionDetails.text);
    return result.result.value;
  }
  await call("Runtime.enable");
  await call("Page.navigate", { url: base });
  await until(() => evaluate('!!document.getElementById("unlock") && document.readyState === "complete"'));
  const key = (await readFile(keyFile, "utf8")).trim();
  await evaluate(`document.getElementById("key").value = ${JSON.stringify(key)}; document.getElementById("unlock").requestSubmit()`);
  await until(() => evaluate('!document.getElementById("workspace").hidden'));
  assert.equal(await evaluate('document.getElementById("source-status").textContent'), "Local measurements");
  await until(() => evaluate('!document.getElementById("observation-rate-tile").hidden && document.getElementById("observation-rate").textContent !== "Unavailable"'));
  await evaluate('document.querySelector("#operational-diagnostics summary").click()');
  await until(() => evaluate('document.getElementById("diagnostics-content").textContent.includes("Collector resident memory") && document.getElementById("diagnostics-events").textContent.includes("receiving updates")'));
  await evaluate('document.querySelector("#diagnostic-history summary").click()');
  await until(() => evaluate('document.getElementById("diagnostic-log").textContent.includes("OW-COLLECTOR-RETRY")'));
  await evaluate('const level = document.getElementById("diagnostic-level"); level.value = "error"; level.dispatchEvent(new Event("change"))');
  await until(() => evaluate('!document.getElementById("diagnostic-log").textContent.includes("OW-COLLECTOR-RETRY")'));
  await evaluate('document.querySelector("#operational-diagnostics summary").click()');
  await until(() => evaluate('performance.getEntriesByType("resource").filter(entry => entry.name.includes("/api/v1/events")).length >= 2'));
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
  await evaluate('document.getElementById("evidence").close()');
  execFileSync("./overwatch", ["register", "browser-feed", "Feed delivery fixture", "computer", "lab"], { stdio: "ignore" });
  await until(() => evaluate('document.getElementById("assets").textContent.includes("Feed delivery fixture")'));
  await evaluate('document.querySelector("#bluetooth-tools summary").click()');
  await until(() => evaluate('document.getElementById("bluetooth-detail").textContent.includes("Fixture desk keyboard")'));
  assert.match(await evaluate('document.getElementById("bluetooth-detail").textContent'), /No retained readings/);
  assert.match(await evaluate('document.getElementById("bluetooth-status").textContent'), /Collection disabled/);
  await evaluate('document.querySelector("#bluetooth-tools summary").click()');
  await evaluate('document.querySelector("#router-tools summary").click()');
  await until(() => evaluate('document.querySelectorAll("#router-snapshot-view .topology-node").length === 4'));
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
  await until(() => evaluate('Array.from(document.getElementById("wifi-link").options).some(option => option.value === "asset:wifi-east")'));
  await evaluate('const link = document.getElementById("wifi-link"); link.value = "asset:wifi-east"; link.dispatchEvent(new Event("change"))');
  await until(() => evaluate('document.querySelector("#wifi-diagnostics canvas")?.getAttribute("aria-label")?.includes("6 plotted readings")'));
  assert.match(await evaluate('document.getElementById("wifi-diagnostics").textContent'), /Validate channel 36/);
  assert.match(await evaluate('document.getElementById("wifi-diagnostics").textContent'), /6 of 6 readings included signal and noise/);
  await evaluate('const peer = document.getElementById("wifi-compare"); peer.value = "wifi-west"; peer.dispatchEvent(new Event("change"))');
  await until(() => evaluate('document.getElementById("wifi-diagnostics").textContent.includes("Both authorized access points reported the same network name")')).catch(async error => {
    const state = await evaluate('({ status: document.getElementById("wifi-status").textContent, comparison: document.getElementById("wifi-compare").value, diagnostics: document.getElementById("wifi-diagnostics").textContent.slice(0, 280) })');
    throw new Error(`${error.message} ${JSON.stringify(state)}`);
  });
  await evaluate('document.querySelector("#wifi-tools summary").click()');
  await evaluate('const sensorSource = document.getElementById("source"); sensorSource.value = "sensor"; sensorSource.dispatchEvent(new Event("change"));');
  await until(() => evaluate('!document.getElementById("sensor-panel").hidden && document.getElementById("sensor-list").textContent.includes("Fixture sensor")'));
  assert.equal(await evaluate('document.getElementById("source-status").textContent'), "Enrolled sensors");
  await until(() => evaluate('document.getElementById("findings").textContent.includes("1 availability sample") && document.getElementById("alerts").textContent.includes("High")'));
  await evaluate('document.querySelector("#findings details summary").click(); document.querySelector("#findings details button").click()');
  await until(() => evaluate('document.getElementById("evidence").open && document.getElementById("evidence").textContent.includes("sensor_contact_age")'));
  await evaluate('document.getElementById("evidence").close()');
  await evaluate('const mode = document.getElementById("source"); mode.value = "synthetic"; mode.dispatchEvent(new Event("change"));');
  await until(() => evaluate('document.getElementById("observation-count").textContent === "36"'));
  assert.equal(await evaluate('document.getElementById("source-status").textContent'), "Synthetic replay");
  await until(() => evaluate('document.getElementById("activity-status").textContent.startsWith("Synthetic replay")'));
  assert.equal(await evaluate('document.getElementById("activity-assets").hidden'), true);
  assert.equal(await evaluate('document.querySelectorAll("#activity-rows tr").length'), 4);
  assert.equal(await evaluate('document.getElementById("observation-rate-tile").hidden'), true);
  assert.match(await evaluate('document.getElementById("chart").getAttribute("aria-label")'), /9 readings/);
  await evaluate('const picker = document.getElementById("series"); picker.value = Array.from(picker.options).find(option => option.text.includes("signal")).value; picker.dispatchEvent(new Event("change")); document.querySelector("#baseline-tools summary").click()');
  await until(() => evaluate('document.getElementById("baseline-comparison").textContent.includes("Previous")'));
  assert.equal(await evaluate('document.getElementById("baseline-form").hidden'), false);
  await evaluate('document.getElementById("baseline-minimum").value = "6"; document.querySelector("#baseline-form button[value=approve]").click()');
  await until(() => evaluate('document.getElementById("baseline-comparison").textContent.includes("minimum 6")'));
  await evaluate('document.querySelector("#wifi-tools summary").click()');
  await until(() => evaluate('document.getElementById("wifi-status").textContent.includes("9 associated-link observations")'));
  assert.match(await evaluate('document.querySelector("#wifi-diagnostics .wifi-radial").getAttribute("aria-label")'), /observed signal/);
  assert.match(await evaluate('document.getElementById("wifi-diagnostics").textContent'), /Channel metadata is unavailable/);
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
  assert.match(await evaluate('document.getElementById("job-list").textContent'), /fixture-brief/);
  await evaluate('Array.from(document.querySelectorAll("#job-list li")).find(row => row.textContent.includes("verify-workstation")).querySelector("button").click()');
  await until(() => evaluate('document.getElementById("report-preview").textContent.includes("overwatch.verification/v1")'));
  assert.equal(await evaluate('document.getElementById("export-report").disabled'), true);
  await evaluate('document.querySelector("#report-tools summary").click()');
  await evaluate('document.querySelector("#observations button").click()');
  await until(() => evaluate('document.getElementById("evidence").open'));
  assert.equal(await evaluate('JSON.parse(document.getElementById("evidence-body").textContent).verified'), true);
  await evaluate('document.getElementById("evidence").close()');
  await evaluate('Array.from(document.querySelectorAll("#findings .row")).find(row => row.textContent.includes("signal departed from its baseline")).querySelector("button:last-child").click()');
  await until(() => evaluate('document.getElementById("review").open'));
  await evaluate('document.querySelector("#finding-hypotheses summary").click()');
  await until(() => evaluate('document.getElementById("correlation-links").textContent.includes("weight") && !document.getElementById("new-hypothesis").hidden'));
  await evaluate('document.querySelector("#correlation-links button").click()');
  await until(() => evaluate('document.getElementById("evidence").open'));
  assert.equal(await evaluate('JSON.parse(document.getElementById("evidence-body").textContent).verified'), true);
  await evaluate('document.getElementById("evidence").close()');
  await evaluate('document.getElementById("new-hypothesis").click(); document.getElementById("hypothesis-name").value = "test-context"; document.getElementById("hypothesis-statement").value = "A separate workload change could explain the timing."; document.getElementById("hypothesis-missing").value = "The fixture workload history."; document.getElementById("hypothesis-validation").value = "Compare the authorized workload log."; document.getElementById("hypothesis-form").requestSubmit()');
  await until(() => evaluate('document.getElementById("hypothesis-list").textContent.includes("A separate workload change")'));
  await evaluate('document.getElementById("replay-finding").click()');
  await until(() => evaluate('document.getElementById("replay-output").textContent.includes("reproduced")'));
  await evaluate('const action = document.getElementById("review-action"); action.value = "note"; action.dispatchEvent(new Event("change")); document.getElementById("review-value").value = "Synthetic analyst note"; document.getElementById("add-review").requestSubmit();');
  await until(() => evaluate('document.getElementById("review-entries").textContent.includes("Synthetic analyst note")'));
  await evaluate('document.getElementById("review").close()');
  await evaluate('document.querySelector("#alert-history summary").click()');
  await until(() => evaluate('document.getElementById("alert-history-list").textContent.includes("available in app")'));
  await evaluate('const until = document.getElementById("until"); const cutoff = new Date(1780000700 * 1000); until.value = new Date(cutoff.getTime() - cutoff.getTimezoneOffset() * 60000).toISOString().slice(0, 19); until.dispatchEvent(new Event("change"));');
  await until(() => evaluate('document.getElementById("alert-panel").hidden && document.getElementById("findings").textContent.includes("Review activity after the playback cutoff")'));
  await until(() => evaluate('document.getElementById("alert-history-list").textContent.includes("No alert events in this view.")'));
  assert.match(await evaluate('document.getElementById("activity-status").textContent'), /Synthetic replay playback/);
  await until(() => evaluate('document.getElementById("baseline-comparison").textContent.includes("Default rolling policy")'));
  assert.equal(await evaluate('document.getElementById("baseline-form").hidden'), true);
  await evaluate('document.querySelector("#baseline-tools summary").click()');
  await evaluate('Array.from(document.querySelectorAll("#findings .row")).find(row => row.textContent.includes("signal departed from its baseline")).querySelector("button:last-child").click()');
  await until(() => evaluate('document.getElementById("review-entries").textContent.includes("No review activity")'));
  assert.equal(await evaluate('document.getElementById("add-review").hidden'), true);
  await evaluate('document.querySelector("#finding-hypotheses summary").click()');
  await until(() => evaluate('document.getElementById("hypothesis-list").textContent.includes("shared-change")'));
  assert.equal(await evaluate('document.getElementById("new-hypothesis").hidden'), true);
  assert.equal(await evaluate('document.getElementById("hypothesis-list").textContent.includes("test-context")'), false);
  await evaluate('document.getElementById("review").close(); document.getElementById("return-live").click()');
  await evaluate('const moduleFilter = document.getElementById("module"); moduleFilter.value = "radio"; moduleFilter.dispatchEvent(new Event("change"));');
  await until(() => evaluate('!document.getElementById("radio-replay").hidden'));
  assert.match(await evaluate('document.getElementById("spectrum").getAttribute("aria-label")'), /Synthetic spectrum/);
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
  await evaluate('for (const [id, epoch] of [["since",1780000030],["until",1780000090]]) { const field = document.getElementById(id); const date = new Date(epoch * 1000); field.value = new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 19); field.dispatchEvent(new Event("change")); }');
  await until(() => evaluate('document.getElementById("radio-frame").max === "2"'));
  assert.match(await evaluate('document.getElementById("radio-summary").textContent'), /Occupancy 20.0% · Noise floor -83 dBFS/);
  assert.match(await evaluate('document.getElementById("waterfall").getAttribute("aria-label")'), /3 sequential frames/);
  await evaluate('document.getElementById("radio-play").click()');
  await until(() => evaluate('Number(document.getElementById("radio-frame").value) >= 1'));
  await evaluate('if (document.getElementById("radio-play").textContent === "Pause") document.getElementById("radio-play").click()');
  assert.equal(await evaluate('document.getElementById("radio-play").textContent'), "Play");
  await evaluate('const originalCreate = URL.createObjectURL; const originalAnchor = HTMLAnchorElement.prototype.click; URL.createObjectURL = blob => { blob.arrayBuffer().then(buffer => { window.spectrumExportSignature = Array.from(new Uint8Array(buffer).slice(0, 8)); }); return originalCreate.call(URL, blob); }; HTMLAnchorElement.prototype.click = function () { window.spectrumExportName = this.download; }; document.getElementById("radio-export").click()');
  await until(() => evaluate('Array.isArray(window.spectrumExportSignature) && !!window.spectrumExportName'));
  assert.deepEqual(await evaluate('window.spectrumExportSignature'), [137, 80, 78, 71, 13, 10, 26, 10]);
  assert.match(await evaluate('window.spectrumExportName'), /^overwatch-synthetic-spectrum-1780000[0-9]+\.png$/);
  await evaluate('URL.createObjectURL = originalCreate; HTMLAnchorElement.prototype.click = originalAnchor');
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
  await evaluate('document.getElementById("dashboard-layout-settings").close(); document.getElementById("dashboard-destination").value = "radio-replay"; document.getElementById("dashboard-navigation").requestSubmit()');
  await until(() => evaluate('!document.getElementById("radio-replay").hidden && !document.getElementById("radio-replay").classList.contains("layout-hidden")'));
  assert.match(await evaluate('document.activeElement.textContent'), /Synthetic spectrum replay/);
  await call("Page.reload");
  await until(() => evaluate('document.getElementById("workspace")?.hidden && document.readyState === "complete"'));
  await evaluate(`document.getElementById("key").value = ${JSON.stringify(key)}; document.getElementById("unlock").requestSubmit()`);
  await until(() => evaluate('!document.getElementById("workspace").hidden && document.documentElement.dataset.density === "compact"'));
  assert.equal(await evaluate('document.documentElement.dataset.motion'), "reduced");
  assert.equal(await evaluate('document.getElementById("radio-replay").classList.contains("layout-hidden")'), true);
  await evaluate('document.getElementById("dashboard-settings").click()');
  await until(() => evaluate('document.getElementById("layout-saved").options[0]?.text === "Field desk"'));
  await evaluate('document.getElementById("layout-load-saved").click(); document.getElementById("dashboard-layout-settings").close()');
  await call("Emulation.setDeviceMetricsOverride", { width: 390, height: 844, deviceScaleFactor: 2, mobile: true });
  await until(() => evaluate("screen.width === 390"));
  await evaluate('(() => { const source = document.getElementById("source"); source.value = "synthetic"; source.dispatchEvent(new Event("change")); document.getElementById("activity-view").open = true; })()');
  await until(() => evaluate('!document.getElementById("activity-chart").hidden && document.getElementById("activity-chart").width > 0'));
  assert.match(await evaluate('document.getElementById("activity-status").textContent'), /Synthetic replay/);
  const overflow = await evaluate('Array.from(document.querySelectorAll("main, .summary, .summary > div, .filters, .filters > div, .panels, .panel, .panel header select, .intro, .row")).filter(node => node.getBoundingClientRect().right > 390).map(node => [node.tagName, node.className, node.id, node.getBoundingClientRect().right])');
  assert.deepEqual(overflow, []);
  assert.equal(await evaluate('document.documentElement.scrollWidth <= 390'), true);
  await evaluate('document.getElementById("lock").click()');
  assert.equal(await evaluate('document.getElementById("workspace").hidden'), true);
  assert.equal(await evaluate('document.getElementById("evidence-body").textContent'), "");
  assert.equal(await evaluate('document.getElementById("activity-rows").textContent'), "");
  assert.equal(await evaluate('document.getElementById("activity-chart").width'), 0);
  assert.deepEqual(faults, []);
  console.log("Chromium dashboard flow passed");
} finally {
  connection?.close();
  if (browser.pid && browser.exitCode === null) {
    browser.kill();
    await once(browser, "exit");
  }
  await rm(directory, { recursive: true, force: true });
}
