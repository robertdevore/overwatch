# Local live event feed

Use authenticated `GET /api/v1/capabilities` to discover the feed version. Read `GET /api/v1/events?source=local` with `X-Overwatch-Key`. The feed supports `local`, `synthetic`, `sensor` and `router`, with a separate cursor for each source. Each response uses standard `text/event-stream` framing and sends a bounded page before ending. Clients reconnect with the most recently processed `Last-Event-ID`. The dashboard uses authenticated fetch and reconnects while its live view is visible. After an event or a reset it schedules the next check one second later. Successive idle pages increase the delay to at most five seconds. Pages with a backlog drain at 150-millisecond intervals. See the [server-sent events wire format](https://html.spec.whatwg.org/multipage/server-sent-events.html).

| Frame | Meaning |
|---|---|
| `checkpoint` | Carries the resume cursor for the page. A first request starts at the current watermark. |
| `change` | A committed mutation after the supplied cursor, in sequence order. |
| `reset` | The server session changed, the cursor belongs to another source, or its position falls outside the retained journal. Refresh the view before resuming. |

The JSON `data` identifies `schema` (`overwatch.events/v1`), `source` and numeric `sequence`. Changes add `kind`, `module` and `recorded_at`. A module can be empty for registry and other operational operations. Checkpoints and resets include `more`, and resets include a `reason`. Treat the SSE ID as an opaque cursor. Advance it after processing the complete frame represented by that ID.

The feed records observation, finding, alert, review, hypothesis, baseline, topology, router snapshot, workflow and operational changes committed by the existing services. Frames omit readings, subjects, device identifiers, secrets and free text. Refresh the corresponding data query to obtain details. Schema 12 starts a new journal during migration. Older readings remain in the historical API.

Read at most 64 changes per response. Reconnect immediately at a paced rate while `more` is true. An idle page includes a checkpoint and a one-second retry hint. The server allows 40 requests per source in each five-second window and returns HTTP 429 with `Retry-After` when the budget is used. Journal pruning keeps the latest 4,096–4,223 events at capacity and also applies the raw retention period. Lagging clients resynchronize through ordinary reads after a reset. Requests use the same loopback, host and origin checks as the rest of the dashboard.

Kujo 1.10.0 builds a complete application-originated response body. The feed therefore releases each response after one page and leaves pacing and resumption to the client. The runtime's upstream response forwarding serves a separate use case. This implementation holds one page in memory and avoids a queue for each subscriber.

A Chromium probe of the visible synthetic view on Intel macOS recorded seven event-page requests. The observed intervals increased from 1.029 seconds to 5.014 seconds. The deterministic client test also covers backlog, error and stop behavior. [Dashboard event pacing receipt](../artifacts/dashboard-event-pacing.json)
