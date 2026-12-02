import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";

const requests = [];
const timers = new Map();
const document = { hidden: false };
let now = 10000;
const context = {
  document, AbortController, ReadableStream, TextDecoder,
  Date: { now: () => now },
  setTimeout(callback, delay) {
    const timer = Symbol();
    timers.set(timer, { callback, delay });
    return timer;
  },
  clearTimeout(timer) { timers.delete(timer); },
  fetch(path, options) {
    return new Promise((resolve, reject) => requests.push({ path, ...options, resolve, reject }));
  }
};
const source = readFileSync(new URL("../ui/event-feed.js", import.meta.url), "utf8");
const createEventFeed = runInNewContext(source + "\ncreateEventFeed", context);
let refreshes = 0;
const states = [];
const deliveries = [];
const feed = createEventFeed(() => refreshes++, (state, delivery) => {
  states.push(state);
  deliveries.push(delivery);
});

function frame(type, sequence, extra = {}) {
  const data = { schema: "overwatch.events/v1", source: "local", sequence, ...extra };
  return `id: event-${sequence}\nevent: ${type}\ndata: ${JSON.stringify(data)}\n\n`;
}

async function scheduleNext(nextDelay) {
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(timers.size, 1);
  const [id, timer] = timers.entries().next().value;
  assert.equal(timer.delay, nextDelay);
  timers.delete(id);
  now += timer.delay;
  timer.callback();
}

async function page(response, nextDelay) {
  assert.equal(requests.length, 1);
  const request = requests.shift();
  request.resolve(response);
  await scheduleNext(nextDelay);
  return request;
}

async function events(body, nextDelay) {
  return page(new Response(body, { headers: { "Content-Type": "text/event-stream" } }), nextDelay);
}

feed.follow("test", "local");
assert.equal((await events(frame("checkpoint", 1), 1000)).path, "/api/v1/events?source=local");
assert.equal(refreshes, 1);
assert.equal(deliveries.at(-1), "paged");
for (const delay of [2000, 3000, 4000, 5000, 5000]) {
  assert.equal((await events(frame("checkpoint", 1), delay)).headers["Last-Event-ID"], "event-1");
}
assert.equal(refreshes, 1);

await events(frame("change", 2) + frame("checkpoint", 2, { more: true }), 150);
assert.equal(refreshes, 2);
assert.equal((await events(frame("checkpoint", 2), 2000)).headers["Last-Event-ID"], "event-2");
await events(frame("reset", 3), 1000);
assert.equal(refreshes, 3);

await page(new Response(null, { status: 429, headers: { "Retry-After": "3" } }), 3000);
assert.equal(states.at(-1), "rate-limited");
await page(new Response(null, { status: 503 }), 2000);
assert.equal(states.at(-1), "retrying");
await events(frame("checkpoint", 3), 2000);
assert.equal(states.at(-1), "live");

const pending = requests.shift();
document.hidden = true;
feed.stop();
assert.equal(pending.signal.aborted, true);
pending.resolve(new Response(frame("checkpoint", 4)));
await new Promise(resolve => setImmediate(resolve));
assert.equal(timers.size, 0);
assert.equal(states.at(-1), "paused");
assert.equal(refreshes, 3);

document.hidden = false;
feed.follow("test", "local");
await page(new Response(frame("checkpoint", 5), {
  headers: { "Content-Type": "text/event-stream", "X-Overwatch-Event-Stream": "/api/v1/events/stream" }
}), 150);
const live = requests.shift();
assert.equal(live.path, "/api/v1/events/stream?source=local");
assert.equal(live.headers["Last-Event-ID"], "event-5");
const encoder = new TextEncoder();
let transport;
const stream = new ReadableStream({ start(controller) { transport = controller; } });
live.resolve(new Response(stream, { headers: { "Content-Type": "text/event-stream" } }));
transport.enqueue(encoder.encode(frame("change", 6).slice(0, 20)));
await new Promise(resolve => setImmediate(resolve));
assert.equal(refreshes, 4);
transport.enqueue(encoder.encode(frame("change", 6).slice(20) + frame("checkpoint", 7)));
await new Promise(resolve => setImmediate(resolve));
assert.equal(refreshes, 5);
assert.equal(states.at(-1), "live");
assert.equal(deliveries.at(-1), "stream");
transport.close();
await new Promise(resolve => setImmediate(resolve));
const [reconnectId, reconnect] = timers.entries().next().value;
assert.equal(reconnect.delay, 1000);
timers.delete(reconnectId);
reconnect.callback();
assert.equal(requests[0].headers["Last-Event-ID"], "event-7");
await page(new Response(null, { status: 429, headers: { "Retry-After": "1" } }), 1000);
assert.equal(states.at(-1), "rate-limited");
assert.equal(requests[0].path, "/api/v1/events?source=local");
assert.equal(requests[0].headers["Last-Event-ID"], "event-7");
feed.stop();

// A transport failure resumes at the last complete cursor and uses paging
// during the retry delay even when the server advertises streaming.
requests.shift().reject(new DOMException("Feed stopped", "AbortError"));
await new Promise(resolve => setImmediate(resolve));
assert.equal(timers.size, 0);
const advertised = body => new Response(body, {
  headers: { "Content-Type": "text/event-stream", "X-Overwatch-Event-Stream": "/api/v1/events/stream" }
});
feed.follow("test", "local");
await page(advertised(frame("checkpoint", 10)), 150);
const failed = requests.shift();
assert.equal(failed.path, "/api/v1/events/stream?source=local");
const interrupted = new ReadableStream({ start(controller) { transport = controller; } });
failed.resolve(new Response(interrupted, { headers: { "Content-Type": "text/event-stream" } }));
const refreshesBeforeDrop = refreshes;
transport.enqueue(encoder.encode(frame("change", 11)));
await new Promise(resolve => setImmediate(resolve));
assert.equal(refreshes, refreshesBeforeDrop);
transport.error(new TypeError("connection dropped"));
await scheduleNext(2000);
assert.equal(states.at(-1), "retrying");
assert.equal(requests[0].path, "/api/v1/events?source=local");
assert.equal(requests[0].headers["Last-Event-ID"], "event-10");
await page(advertised(frame("change", 11) + frame("checkpoint", 12)), 1000);
assert.equal(deliveries.at(-1), "paged");
assert.equal(requests[0].path, "/api/v1/events?source=local");
assert.equal(requests[0].headers["Last-Event-ID"], "event-12");
now += 5000;
await page(advertised(frame("checkpoint", 12)), 150);
assert.equal(requests[0].path, "/api/v1/events/stream?source=local");
assert.equal(requests[0].headers["Last-Event-ID"], "event-12");
await page(new Response(null, { status: 503 }), 1000);
await page(advertised(frame("checkpoint", 12)), 3000);
assert.equal(requests[0].path, "/api/v1/events?source=local");
feed.stop();
