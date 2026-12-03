# Local interfaces

## Retained observations

Every observation includes `version`, `sensor`, `module`, `subject`, `metric`, `unit`, `ts`, `value`, `quality` and `source`. The database assigns a monotonically growing sequence and records ingestion time and payload digest. Times are Unix seconds. Sources are `local`, `router`, `sensor` and `synthetic`. Quality is `good` or `limited`. The registered local collector accepts only `workstation` as subject. A measurement more than 120 seconds ahead of the host clock is invalid. Source and metric bounds are enforced in Kujo. Receiver-generated `sensor_contact_age` records report elapsed seconds at a configured outage or zero when contact resumes. Authenticated remote messages cannot submit that metric. The configured router monitor records `gateway_health` states 0 online, 1 degraded and 2 down from a scoped poll.

Schema 41 writes [retained observation v2](../schemas/observation-v2.schema.json). Its digest covers the adapter identifier, collection method, authorization scope class, privacy classification, and effective module retention policy captured at ingestion. Adapter identifiers describe logical acquisition paths. The payload excludes underlying device identifiers and configured target addresses. An authenticated sensor observation identifies the receiver path, while the enrollment ID remains the sensor identity. A null retention value means the affected default could not be read when the record was stored. Current retention settings still govern expiration.

Older [v1 payloads](../schemas/observation.schema.json) keep their original bytes and digest. Re-ingesting the same normalized measurement preserves the first evidence record across versions and policy changes. The evidence API and CLI return the stored payload version. Other API envelopes and the sensor wire format retain their existing versions.

## Loopback HTTP v1

Requests must target `127.0.0.1:<port>`. Static UI files require the expected Host. Data routes also require `X-Overwatch-Key`. Requests with an Origin must have the exact loopback origin. POST requests use `application/json` and are preauthorized before spooling into private temporary storage. Dashboard layout updates allow 16 KiB. Asset revisions allow 8 KiB and the hypothesis route allows 2 KiB. Other routes allow up to 1 KiB.

The Windows preview serves the dashboard in read-only mode. Authenticated POST requests receive HTTP 405 before request spooling. The dashboard shows current settings and readings, and the PowerShell CLI handles supported Windows configuration.

A desktop host starts a private dashboard session with a fresh key and an IPv4 loopback port. To identify the newly started server before delivering the key to the view, the host sends a fresh 64-digit lowercase hexadecimal challenge to `GET /api/v1/desktop-proof?challenge=…` and verifies the HMAC-SHA256 of `overwatch-desktop/v1/` followed by the challenge. The ordinary headless session uses the private dashboard key file. On Windows, the desktop session uses a host-owned stop event and also stops when that host process exits.

| Method | Path | Details |
|---|---|---|
| GET | `/api/v1/capabilities` | Versioned local API and event feed capabilities |
| GET | `/api/v1/diagnostic-events` | Redacted workstation health history. Use `level=debug\|info\|warn\|error` for the minimum severity. |
| GET | `/api/v1/diagnostics` | Current live `source` and optional `module`. Returns retained ingress windows and workstation resource, database (including `storage.write_headroom_pages`), sensor and workflow counters. `storage_footprint` reports `database_bytes`, `wal_bytes`, `shared_memory_bytes`, and `total_bytes` for the main database and sidecars. Resource samples may include `metrics.module_poll_timing`, keyed by local module with `count`, `mean_ms` and `max_ms`. See [diagnostics](diagnostics.md). |
| GET | `/api/v1/dashboard-layouts` | Current workstation layout revision and preferences. A new workspace has revision 0. |
| POST | `/api/v1/dashboard-layouts` | Save `revision` and `preferences` for the [command center](dashboard-layouts.md). Stale revisions return HTTP 409. |
| GET | `/api/v1/events` | Authenticated [resumable event feed](events.md). Use `source` and the `Last-Event-ID` header. |
| GET | `/api/v1/events/stream` | Authenticated [persistent event feed](events.md) on supporting runtimes. Use the same source and resume cursor. |
| GET | `/api/v1/modules` | Collection flags, interval and health |
| GET | `/api/v1/alerts` | Most recent 250 matching current alert groups with priority rank and delivery status. Optional filters include `module`, minimum rank `min_priority` (0–4), and `state` (`open`, `acknowledged`, or `resolved`). |
| GET | `/api/v1/alert-history` | `source` and optional Unix `until`. Returns up to 250 matching decision events with priority, finding ID, in-app delivery, and nullable `webhook_status` and `webhook_attempts` at the cutoff. Optional filters include `module`, `min_priority` (0–4), and `event` (`checkpoint`, `opened`, `grouped`, `escalated`, `acknowledged`, `resolved`, or `suppressed`). |
| GET | `/api/v1/alert-webhook` | Current local workstation view. Returns `enabled` and, when enabled, `port`, `path`, `source` and `min_rank`. Windows reports `supported: false` and `enabled: false`. |
| POST | `/api/v1/alert-webhook` | Current local workstation view. Enable or update with `enabled: true`, `port`, `path`, `source` and `min_rank`. Disable with `enabled: false`. The body’s `source` selects which alerts to send. The destination host is fixed to `127.0.0.1`. |
| GET | `/api/v1/radio/preview` | Current local workstation view. Returns `enabled` with no ticket. Pass `ticket` to receive HTTP 202 while pending, the bounded capture envelope once on success, or HTTP 404 after consumption or expiry. |
| POST | `/api/v1/radio/preview` | Starts an in-memory receive-only power preview when the local launcher enables it. Body fields are integer `device`, `low_hz`, `high_hz`, `max_bin_hz`, and string `gain`. Returns HTTP 202 with a ticket; busy or disabled previews return HTTP 409. The request accepts only receiver settings. |
| GET | `/api/v1/radio/replay` | Validated synthetic dBFS spectrum frames and bundled fixture SHA-256 |
| GET | `/api/v1/radio/capture` | Current local workstation view. Returns the latest explicit RTL-SDR capture as `overwatch.radio-capture/v1`, with exact `capture_json` bytes and SHA-256. The requested band, maximum bin width and gain describe the driver request. The frame’s `step_hz` describes the reported bin width. Returns 404 before capture and 503 for invalid saved data. |
| GET | `/api/v1/radio/history` | Current or time-filtered local workstation view. Accepts inclusive `since` and `until` Unix-second bounds. Returns `overwatch.radio-history/v1` with retained frames in ascending capture order, exact `capture_json` plus SHA-256 for each, and a digest for the nonempty result. Returns an empty list before recording and 503 for unreadable or invalid saved history. |
| GET | `/api/v1/radio/evidence` | Downloads `overwatch.radio-evidence/v1` with `evidence_json` and its SHA-256 digest. `source=local` includes exact retained capture bytes and per-capture digests, and `source=synthetic` includes the full original fixture bytes and fixture digest. Both honor the inclusive `since` and `until` window. Returns 404 for an empty window and 503 for unavailable or invalid stored evidence. |
| GET | `/api/v1/radio/receivers` | Authenticated current local workstation view. Runs the bounded native USB probe on request and returns its status, candidate counts when available, and `live_sampling: false`. |
| GET | `/api/v1/radio/status` | Current local workstation view. Returns `overwatch.radio-monitor-status/v1` with `status` (`idle`, `recording`, `stopping` or `expired`), `retained_frames`, and `latest_frame_at` as Unix seconds or null. `last_exit` is null or the last recorded terminal `code` and `finished_at` Unix timestamp. Returns 503 for unreadable monitor state. |
| GET | `/api/v1/radio/monitor` | Returns `enabled` for dashboard-initiated recording in the authenticated current local workstation view. |
| POST | `/api/v1/radio/monitor/start` | Starts a finite recording in the authenticated current writable workstation view when the launcher opts in. Send integer `device`, `low_hz`, `high_hz`, `max_bin_hz`, `interval_seconds` (10–120), and `frames` (2–60), plus fixed `gain` as a string. Returns 202 after claiming the recording lease or 409 if disabled or active. Poll Radio status for the terminal outcome, including `completed` after saving the requested frames. |
| POST | `/api/v1/radio/monitor` | Requests a cooperative stop in the current writable workstation view. Send `{"action":"stop"}` as JSON. Returns `{"status":"stopping"}` when a recording has an active lease or `{"status":"stopped"}` when no recording is active. Retained frames remain available. |
| POST | `/api/v1/radio/history/clear` | Deletes retained spectrum history in the authenticated current writable workstation view. Send `latest_digest` from the newest frame in the current history and `retained_frames` (1–60). Returns `{"status":"cleared"}` after deletion, or 409 when a recording is active or the selected history has changed. |
| GET | `/api/v1/assets` | Up to 250 local asset summaries with optional `scope` and Unix `until` |
| POST | `/api/v1/assets` | Register an asset using `id`, `label`, `category` and `scope`. Current local registry only. |
| GET | `/api/v1/asset` | Local `id` and optional `until`. Returns the profile, revisions and observation links. |
| POST | `/api/v1/asset` | Local `id` with a [revision patch](registry.md). Current view only. Stale revisions return HTTP 409. |
| POST | `/api/v1/asset-evidence` | Local `id` with `action` (link or unlink), `digest` and `reason`. Current view only. |
| GET | `/api/v1/bluetooth-equipment` | Optional `until`. Returns the owner-declared registry without platform UUIDs. Pass `id` and optionally `since` to read up to 300 evidence-linked observations for one device. The `detection_history` object summarizes recorded scan outcomes within those observations. It includes counts, the latest scan, and changes linked to both the preceding and changed scan. |
| GET | `/api/v1/bluetooth-connection` | Checks the CoreBluetooth connection state for one active registered `id` in the current local workstation view. Returns `status` and `connection`, with `connection` null when the check is unavailable or paused by policy. Reports `peripheral-not-known` when CoreBluetooth cannot match the identifier. |
| POST | `/api/v1/bluetooth-signal` | One-shot RSSI check in the current writable local view. Send `{"id":"REGISTERED_ID"}`. Returns `overwatch.bluetooth-signal/v1` with `status` and a `sample` containing `ts` and `rssi_dbm` when ready. Other outcomes have `sample: null`. The registered identity, module switch, observation allowlist and adapter limits govern the request. The response is ephemeral. |
| GET | `/api/v1/wifi-access-points` | Authorized local asset references and current capture status. Optional `until` for historical bindings. |
| GET | `/api/v1/wifi-survey` | Current local view only. Returns `overwatch.wifi-survey/v1` for the default interface’s CoreWLAN cache, including `status`, `mode`, `source`, `interface`, `read_at`, `discarded_records`, and ordered `channels` with `band`, `channel`, `primary_mhz`, and `records`. The response is ephemeral. Explicit scans and interface selection are CLI actions. |
| GET | `/api/v1/wifi` | Optional local `asset` selects an authorized access point. Otherwise use `source`, `sensor`, `subject`, optional `since`, `until` and `band` (0, 2, 5 or 6). Returns up to 200 good associated-link samples, per-channel counts, configuration changes with evidence digests, and current and preceding link quality with sample coverage. Access point views include `shared_network_name` with exact-name peers and both signal digests across bands for the selected time window. Owned access points include a channel review. The local workstation view includes retained association transitions across all bands and `association.repeated_interruptions` with the strongest qualifying 15-minute group and original audit IDs. |
| GET | `/api/v1/topology` | `view=registry` with optional authorized `scope`, or `view=router` with configured `router` and optional `snapshot` ID. Both accept `until`. Includes node health and evidence labels for relationships. |
| GET | `/api/v1/observations` | `source`, optional `module`, `sensor`, `subject`, `metric` and `digest`, plus `after` sequence, `since` and `until` timestamps and `latest=1` for the most recent page |
| POST | `/api/v1/module-intelligence` | Set `id` and `mode` in the current workstation view. Module status exposes the configured mode in `intelligence`. |
| POST | `/api/v1/module-log` | Set `id` and `level` in the current workstation view. Use `debug`, `info`, `warn`, `error` or `null` to inherit. Module status exposes the override as `log_level`. |
| POST | `/api/v1/network-configuration-history` | Set `id=network` and `mode` to `on` or `off` for current local interface configuration and routing change categories. |
| GET | `/api/v1/dns-configuration` | Read the bounded default, supplemental, interface-scoped, and service-specific resolver snapshot from the current local workstation. |
| GET | `/api/v1/dns-health` | Read the current local DNS probe settings, latest recorded state, and optional `last_resolved_at` and `last_resolved_digest` from the current probe's retained history. Returns `probe: null` when disabled. |
| POST | `/api/v1/dns-health` | Authorize a current local probe with a numeric unicast `address`, integer `port`, absolute `name`, `record_type` of `A` or `AAAA`, and `authorized: true`. Send `enabled: false` alone to remove the settings and stop probes. |
| GET | `/api/v1/icmp-health` | Read current ICMP settings and results from the latest retained batch. Returns `probe: null` and an empty `results` list when disabled. |
| POST | `/api/v1/icmp-health` | Authorize one current local ICMP target with a literal unicast `address`, integer `requests` from 3 to 5, and `authorized: true`. Send `enabled: false` alone to remove the settings and stop probes. |
| POST | `/api/v1/icmp-availability` | Set the interruption rule for the current opaque `series` with `required` consecutive missed batches from 2 to 10 and `priority` from 0 to 4. Send `series` and `enabled: false` to disable the rule. The current ICMP settings include `monitor` when a target is configured. |
| GET | `/api/v1/network-routes` | Read the current local IPv4 and IPv6 route table. The response includes `routes` and the `truncated` flag. |
| GET | `/api/v1/network-configuration` | Read current local IPv4/IPv6 interface configuration, default gateways and primary DNS settings. Linux reports main-table defaults and the resolver file view. Windows reports interface state, addresses, prefixes, default gateways and DNS settings for the preferred interfaces. Requires the current local view. |
| GET | `/api/v1/module-interfaces` | Discover local interface names for `id=wifi` or `id=network` in the current workstation view. |
| POST | `/api/v1/module-identity-policy` | Set the current workstation policy with `id` (`wifi` or `bluetooth`) and `policy` (`authorized` or `aggregate-only`). The modules response returns the active `identity_policy`. |
| POST | `/api/v1/module-interface` | Set `id` and `interface` for Wi-Fi or network. Use `null` for automatic selection. |
| POST | `/api/v1/module-poll-limits` | Set `id`, `timeout_ms` and `output_bytes` for a native module in the current workstation view. Use `null` to inherit. Module status exposes overrides and supported bounds. |
| GET | `/api/v1/module-observations` | List installed metric IDs and the active allowlist for each module in the current workstation view. |
| POST | `/api/v1/module-observations` | Set `id` and `metrics`. Use a list of installed metric IDs, `[]` to store none, or `null` to follow the installed catalog. |
| GET | `/api/v1/module-retention` | List module storage overrides in the current workstation view. Add `effective=1` for the workstation ceilings and each module's effective limits. The response gives `workstation: null` when the retention environment settings are invalid. |
| POST | `/api/v1/module-retention` | Set `id`, `raw_days`, `raw_rows`, `hourly_days`, and `daily_days` together. Send `null` to inherit the workstation limit. |
| GET | `/api/v1/availability-history` | Use `source`, optional `module`, `since`, `until`, `sensor`, and `subject` for the [availability matrix](dashboard-layouts.md#availability-history). |
| GET | `/api/v1/findings` | `source`, `module`, `sensor`, `subject`, `severity`, `confidence`, `after` ID, `since`, `until`, and `latest=1`. Disposition is projected at the cutoff. Use `summary=1` for counts in place of the evidence string. Use `id` to select a single match within the same filters. A detail selected by ID includes the recorded measurement value, unit and quality. The response is always an array. |
| GET | `/api/v1/timeline` | Most recent 250 matching events in the requested `source`, `module`, and inclusive `since`–`until` range. Optional exact filters include `kind` (`finding`, `review`, `operational`, `baseline`, `hypothesis`), `severity`, `confidence`, `sensor`, `subject`, `metric`, `digest` (lowercase SHA-256), `asset`, `scope`, and `tag`. Registry filters use the asset revision and authorized evidence link at `until`. A scope-only sensor query also matches that enrollment’s scoped events. Finding severity and confidence also apply to its reviews and hypothesis revisions. A review that links evidence uses the linked digest. |
| GET | `/api/v1/finding-reviews` | `source`, finding `id`, `until`, and `after` review sequence |
| GET | `/api/v1/baseline` | Series fields `source`, `module`, `sensor`, `subject`, `metric`. Optional `at` selects the observation clock and `until` the policy and ingestion cutoff. Returns maturity, current and previous policies, and up to 64 versions. Each mature same-unit comparison includes `statistics` with the median, percentiles, spread, median trend, sample bounds, and evidence digests. |
| POST | `/api/v1/baseline` | Same series query fields. JSON action `approve`, `freeze` or `reset` and current `version`. Approval also requires integers `hours`, `minimum` and string `calendar`. Stale versions return HTTP 409. |
| GET | `/api/v1/hypotheses` | `source`, finding `id`, and optional `until`. Returns the recorded correlation, competing explanations, their revision history, and eligible verified asset relationships at the cutoff. |
| POST | `/api/v1/hypotheses` | `source` and finding `id` with a [hypothesis revision body](correlation.md). Current view only. Stale revisions return HTTP 409. |
| GET | `/api/v1/finding-replay` | `source`, finding `id`, and optional `until`. Recompute the detector against retained observations and the applicable baseline, threshold or availability rule. Returns `evidence_completeness` and, if the primary observation verifies, its `measurement_quality`. Use `samples=1` to include the verified target and baseline points for a successfully reproduced rolling-deviation finding. |
| GET | `/api/v1/evidence` | `digest`, `source`, and optional `until`. A verified observation with an authorized registry link at the cutoff includes `linked_asset` with its ID, label, and operational importance. |
| POST | `/api/v1/modules` | Body with `id`, integer `enabled` (0 or 1) and integer `interval_s` |
| POST | `/api/v1/alerts` | Body with integer `id` and `state` (acknowledged or resolved). An optional `source` query parameter scopes the update. Requires a current view. |
| POST | `/api/v1/findings` | Legacy disposition endpoint with integer `id` and `state` |
| POST | `/api/v1/finding-reviews` | `source` plus body with integer `id`, `action` (state, note, or link), and string `value`. This endpoint requires a current view. |

Cursor queries return at most 250 results in ascending sequence order. Advance the cursor to the last returned sequence or ID. The browser follows the event feed while visible and refreshes the relevant data views when changes arrive. A periodic refresh also checks aging health states. Ordinary requests expire locally after eight seconds. Live event reads allow up to twelve seconds between chunks. The browser avoids concurrent refresh cycles.

## Citadel exchange

See the [authenticated file exchange specification](citadel.md) for the seven payload types and local validation workflow.

### Legacy summary exchange v1

`overwatch exchange local` or `overwatch exchange synthetic` explicitly creates a local envelope. It declares `overwatch.environment-summary/v1`, producer version, digest algorithm, digest and the exact UTF-8 `payload_json` string. The digest is SHA-256 of those payload bytes. Receiver validation checks the envelope, type, digest, whitelisted measurement series and aggregate consistency. The recipient can run `overwatch exchange-verify PATH` without importing any data. The schema has no identifiers, precise timestamps, notes, credentials, raw source data or findings. Sample counts and extrema still disclose aggregate operating conditions, so review exports before sharing. The included fixture is synthetic. No integration endpoint, automatic delivery or Citadel installation is required.

## Reports and workflows

Require the dashboard key on every route.

| Method | Path | Details |
|---|---|---|
| GET | `/api/v1/report-types` | Report identifier, title, standard interval and coverage family |
| GET | `/api/v1/reports` | `kind`, `source`, `since`, exclusive `until`, and optional `format` and `snapshot`. Pass the JSON preview's `X-Overwatch-Report-Snapshot` value as `snapshot` to export the same base report and generation time. If report data changed, the service returns HTTP 412. Evidence bundles can add verified observations to the matched base report. |
| GET | `/api/v1/jobs` | Workflow definitions, execution scope and status. An inventory schedule includes its authorized `scan_scope`. Supply `name` for recent run history. |
| GET | `/api/v1/job-result` | Completed run `id` and optional `format`. Verification, backup, compaction, retention, sensor diagnostic, baseline evaluation, asset availability, notification digest, and inventory scan results use JSON only. |

See [reports and local workflows](reporting.md) for report coverage, formats, schedule controls and result retention.

## Distributed sensor intake

`GET /api/v1/sensors` lists enrolled sensor status in the authenticated loopback API. It excludes authentication material. Use `source=sensor` for observations, findings, evidence, timeline and manual report queries. Intake uses the separately configured [TLS sensor protocol](sensors.md).

## Archived measurement query

Use authenticated `GET /api/v1/rollups` with `source`, `tier` (`hourly` or `daily`), optional `module`, and inclusive-start/exclusive-end `since` and `until` in Unix seconds. It returns up to 250 most recent bucket records across the selected scope. The archive aggregates expired raw observations. Subject and sensor identifiers are omitted. See [storage maintenance](storage.md) for configured windows and workflow presets.

## Router telemetry

Authenticated `GET /api/v1/routers` lists registered router profiles, health and the active `neighbor_policy`. Authenticated `POST /api/v1/router-neighbor-policy` accepts `id` and `policy` (`gateway-only` or `scoped-neighbors`) in current workstation or router views. Authenticated `GET /api/v1/router-history?id=ID` lists recent digest-checked snapshots. Observe router-derived measurements, timeline and findings with `source=router`. Router polling is an explicit local CLI action. See [router configuration](routers.md).

## Availability history v1

The authenticated endpoint returns an `overwatch.availability-history/v1` object with `source`, the inclusive Unix-second `since` and `until`, `bucket_seconds`, `bucket_count`, `rows`, `truncated`, and `range_limited`. Without a start time the response covers up to six hours ending at the requested cutoff or current time. Longer requests show at most the latest 31 days. Future cutoffs and inverted ranges return HTTP 400. The server returns at most 50 rows and 12 buckets.

For each row, `sensor` and `subject` identify the registered series and `label` is its authorized display label. `retired` applies at the cutoff. Nonempty `cells` carry the zero-based `bucket` index, the latest retained sample's `state`, `quality`, `ts`, `observed_at`, `digest`, and the number of retained `samples` in that bucket. Buckets use measurement time for Bluetooth and gateways and ingestion time for sensor contact evidence. The digest opens the corresponding observation from the same source. Every sample must have been ingested by the cutoff.

Use `local` for registered Bluetooth detection, `sensor` for enrolled sensor contact, and `router` for monitored gateway states. A module filter can restrict the matrix to Bluetooth or network respectively. Synthetic data yields an empty matrix. A registered Bluetooth device or sensor can appear with no retained cells. Live router history can include a configured gateway with no retained samples, while cutoff playback includes gateway rows only when retained samples establish they were known then.

## Platform capabilities

`GET /api/v1/diagnostics` includes a `platform` object sampled when the dashboard service starts. Restart the service after changing the installed adapter or platform utilities. `./overwatch capabilities` and CLI diagnostics probe the platform on demand. Each feature identifies whether the adapter supports it, requires compatible hardware, remains experimental, or reports it as unsupported. Device-specific collection modes still report their own live health and availability.
