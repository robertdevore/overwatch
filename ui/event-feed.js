"use strict";

function createEventFeed(onChange, onState = () => {}) {
  let session;
  let timer;

  function stop() {
    clearTimeout(timer);
    session?.controller?.abort();
    session = undefined;
    onState("paused");
  }

  function follow(key, source) {
    if (session?.source === source && session.key === key) return;
    stop();
    if (!key || document.hidden) return;
    session = { key, source, cursor: "", failures: 0, idlePages: 0 };
    onState("connecting");
    request(session);
  }

  function processPage(body, current) {
    let invalidate = !current.cursor;
    let cursor = current.cursor;
    let more = false;
    let checkpoint = false;
    for (const block of body.split("\n\n")) {
      if (!block.trim()) continue;
      const lines = block.split("\n");
      const id = lines.find(line => line.startsWith("id: "))?.slice(4);
      const type = lines.find(line => line.startsWith("event: "))?.slice(7);
      const data = JSON.parse(lines.find(line => line.startsWith("data: "))?.slice(6) ?? "null");
      if (!id || !data || data.schema !== "overwatch.events/v1" || data.source !== current.source ||
          !["checkpoint", "reset", "change"].includes(type)) throw new Error("Invalid event page");
      cursor = id;
      if (type === "change" || type === "reset") invalidate = true;
      if (type === "checkpoint" || type === "reset") {
        more = data.more === true;
        checkpoint = true;
      }
    }
    if (!checkpoint) throw new Error("Incomplete event page");
    current.cursor = cursor;
    if (invalidate) onChange();
    current.idlePages = invalidate || more ? 0 : Math.min(4, current.idlePages + 1);
    return more ? 150 : 1000 * (1 + current.idlePages);
  }

  async function request(current) {
    current.controller = new AbortController();
    const deadline = setTimeout(() => current.controller.abort(), 8000);
    let next = 1000;
    try {
      const headers = { "X-Overwatch-Key": current.key, Accept: "text/event-stream" };
      if (current.cursor) headers["Last-Event-ID"] = current.cursor;
      const response = await fetch("/api/v1/events?source=" + encodeURIComponent(current.source),
        { headers, signal: current.controller.signal, cache: "no-store" });
      if (session !== current) return;
      if (response.status === 401) {
        stop();
        onState("locked");
        return;
      }
      if (response.status === 429) {
        onState("rate-limited");
        const seconds = Number(response.headers.get("Retry-After"));
        next = Math.max(1000, Math.min(5000, seconds * 1000 || 1000));
      } else {
        if (!response.ok || !response.headers.get("Content-Type")?.startsWith("text/event-stream")) {
          throw new Error("Event feed unavailable");
        }
        const body = await response.text();
        if (session !== current) return;
        if (current.failures) current.idlePages = 0;
        next = processPage(body, current);
        current.failures = 0;
        onState("live");
      }
    } catch {
      if (session === current) onState("retrying");
      current.failures++;
      next = Math.min(15000, 1000 * 2 ** Math.min(current.failures, 4));
    } finally {
      clearTimeout(deadline);
      if (session === current && !document.hidden) timer = setTimeout(() => request(current), next);
    }
  }

  return { follow, stop };
}
