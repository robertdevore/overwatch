"use strict";

const EVENT_STREAM_PATH = "/api/v1/events/stream";
const MAX_EVENT_PAGE_BYTES = 65536;

function createEventFeed(onChange, onState = () => {}) {
  let session;
  let timer;

  function stop() {
    clearTimeout(timer);
    session?.controller?.abort();
    session = undefined;
    onState("paused");
  }

  function stopIfSourceChanged(source) {
    if (session && session.source !== source) stop();
  }

  function follow(key, source) {
    if (session?.source === source && session.key === key) return;
    stop();
    if (!key || document.hidden) return;
    session = { key, source, cursor: "", failures: 0, idlePages: 0, streaming: false, streamRetryAt: 0 };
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

  async function readStream(response, current, extendDeadline) {
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let pending = "";
    let page = "";
    try {
      while (session === current) {
        const { value, done } = await reader.read();
        if (session !== current) return;
        if (done) {
          if (pending || page) throw new Error("Incomplete event stream");
          return;
        }
        extendDeadline();
        pending += decoder.decode(value, { stream: true });
        let end = pending.indexOf("\n\n");
        while (end >= 0) {
          const frame = pending.slice(0, end + 2);
          pending = pending.slice(end + 2);
          page += frame;
          if (page.length > MAX_EVENT_PAGE_BYTES) throw new Error("Event page exceeds limit");
          if (/^event: (checkpoint|reset)$/m.test(frame)) {
            processPage(page, current);
            page = "";
            current.failures = 0;
            onState("live", "stream");
          }
          end = pending.indexOf("\n\n");
        }
        if (page.length + pending.length > MAX_EVENT_PAGE_BYTES) throw new Error("Event page exceeds limit");
      }
    } finally {
      await reader.cancel().catch(() => {});
      reader.releaseLock();
    }
  }

  function deferStream(current, delay) {
    current.streaming = false;
    current.streamRetryAt = Date.now() + Math.max(delay, 5000);
  }

  async function request(current) {
    current.controller = new AbortController();
    let deadline;
    function setDeadline(milliseconds) {
      clearTimeout(deadline);
      deadline = setTimeout(() => current.controller.abort(), milliseconds);
    }
    setDeadline(8000);
    let next = 1000;
    try {
      const headers = { "X-Overwatch-Key": current.key, Accept: "text/event-stream" };
      if (current.cursor) headers["Last-Event-ID"] = current.cursor;
      const path = current.streaming ? EVENT_STREAM_PATH : "/api/v1/events";
      const response = await fetch(path + "?source=" + encodeURIComponent(current.source),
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
        if (current.streaming) {
          deferStream(current, next);
        }
      } else if (current.streaming && response.status === 503) {
        deferStream(current, next);
      } else {
        if (!response.ok || !response.headers.get("Content-Type")?.startsWith("text/event-stream")) {
          throw new Error("Event feed unavailable");
        }
        if (current.streaming) {
          setDeadline(12000);
          await readStream(response, current, () => setDeadline(12000));
        } else {
          const body = await response.text();
          if (session !== current) return;
          if (current.failures) current.idlePages = 0;
          next = processPage(body, current);
          current.failures = 0;
          current.streaming = response.headers.get("X-Overwatch-Event-Stream") === EVENT_STREAM_PATH &&
            typeof ReadableStream !== "undefined" && Date.now() >= current.streamRetryAt;
          if (current.streaming) next = 150;
          onState("live", "paged");
        }
      }
    } catch {
      if (session === current) onState("retrying");
      current.failures++;
      next = Math.min(15000, 1000 * 2 ** Math.min(current.failures, 4));
      if (current.streaming) deferStream(current, next);
    } finally {
      clearTimeout(deadline);
      if (session === current && !document.hidden) timer = setTimeout(() => request(current), next);
    }
  }

  return { follow, stop, stopIfSourceChanged };
}
