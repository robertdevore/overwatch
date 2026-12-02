# Local live event feed

Use authenticated `GET /api/v1/capabilities` to discover the feed version. When `events.stream_path` is present, `GET /api/v1/events/stream?source=local` keeps the response open and sends committed changes as they arrive. Use `X-Overwatch-Key` and resume from the last complete page with `Last-Event-ID`. The feed supports `local`, `synthetic`, `sensor` and `router`, with a separate cursor for each source. The dashboard uses authenticated fetch and reconnects while its live view is visible. See the [server-sent events wire format](https://html.spec.whatwg.org/multipage/server-sent-events.html).

| Frame | Meaning |
|---|---|
| `checkpoint` | Carries the resume cursor for the page. A first request starts at the current watermark. |
| `change` | A committed mutation after the supplied cursor, in sequence order. |
| `reset` | The server session changed, the cursor belongs to another source, or its position falls outside the retained journal. Refresh the view before resuming. |

The JSON `data` identifies `schema` (`overwatch.events/v1`), `source` and numeric `sequence`. Changes add `kind`, `module` and `recorded_at`. A module can be empty for registry and other operational operations. Checkpoints and resets include `more`, and resets include a `reason`. Treat the SSE ID as an opaque cursor. Advance it after processing the complete frame represented by that ID.

The feed records observation, finding, alert, review, hypothesis, baseline, topology, router snapshot, workflow and operational changes committed by the existing services. Frames omit readings, subjects, device identifiers, secrets and free text. Refresh the corresponding data query to obtain details. Schema 12 starts a new journal during migration. Older readings remain in the historical API.

Read at most 64 changes per response. Reconnect immediately at a paced rate while `more` is true. An idle page includes a checkpoint and a one-second retry hint. The server allows 40 requests per source in each five-second window and returns HTTP 429 with `Retry-After` when the budget is used. Journal pruning keeps the latest 4,096–4,223 events at capacity and also applies the raw retention period. Lagging clients resynchronize through ordinary reads after a reset. Requests use the same loopback, host and origin checks as the rest of the dashboard.

The event-feed regression test reads a page and then saves authenticated dashboard settings on the same running service.

Streaming leases last up to 60 seconds. The server checks for committed changes about once a second and sends a checkpoint at least every five seconds when idle. A live connection holds its own read-only SQLite handle and releases the read transaction before sending any page. The runtime pulls data as the client consumes it and reserves capacity for ordinary routes. Slow clients can close and resume. The streaming path and the existing page path share the same per-source admission budget and journal.

The compatibility path `GET /api/v1/events?source=local` sends one complete page. A capable runtime advertises the streaming path through the capabilities endpoint and the `X-Overwatch-Event-Stream` header on successful event pages. Stable runtimes without generated response support continue to serve the page path. While paging, the dashboard increases the delay between idle requests to five seconds and drains backlog at 150-millisecond intervals.

If the stream fails or becomes unavailable, the dashboard resumes paging from its last complete cursor. It waits at least five seconds before trying streaming again, and continues to use any newer cursor received while paging.

A Chromium probe of the visible synthetic view on Intel macOS recorded seven event-page requests. The observed intervals increased from 1.029 seconds to 5.014 seconds. The deterministic client test also covers backlog, error and stop behavior. [Dashboard event pacing receipt](../artifacts/dashboard-event-pacing.json)

The source-built runtime passed local stream qualification on Intel macOS. The API test checks commit delivery and cursor resumption on a running service. The Chromium test checks that a committed change refreshes dashboard data on the existing response. Platform release packages require their own qualification. [Live event qualification receipt](../artifacts/live-local-events.json)

A December 2 recheck on the Intel Mac repeated the authenticated Chromium mutation flow with the signed stream-capable runtime. The dashboard received the change and refreshed on the original open connection. This check used a private loopback service launched from source.
