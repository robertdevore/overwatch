# Thresholds and alert lifecycle

Overwatch groups baseline deviations and configured threshold crossings into in-app alerts. A finding can join an active upstream alert when same-source correlation associates it with shared infrastructure. Each group records its priority, current state, count and most recent evidence. macOS and Linux can also deliver selected alert events to an opt-in loopback webhook.

## Configure a rule

Run a synthetic rule against the network demo or use the source, module, sensor, subject, metric and unit shown by `overwatch observations SOURCE` to target another authorized series.

```sh
./overwatch threshold-add synthetic network local lab-gateway latency ms above 80 70 2
./overwatch thresholds synthetic
./overwatch demo
./overwatch alerts synthetic
./overwatch threshold-disable 1
```

An `above` rule trips at or above its trip boundary and rearms at or below its clear boundary. A `below` rule reverses both comparisons. Only good measurements with timestamps later than the rule's last processed sample can advance it. One rule can be active per exact series. A new rule applies to readings committed after registration. Replay verifies the retained comparison at the trip sample against the rule in force. Establishing the earlier latch state from independently retained samples is outside that replay. The store has a 1,024-version limit that includes disabled rules retained for evidence replay.

Priority ranks are 0 informational, 1 advisory, 2 elevated, 3 high and 4 critical. Threshold priority is chosen by the operator and confidence remains limited. Baseline-driven alerts start at advisory. A matching threshold finding takes precedence when the same observation also departs from its baseline.

## Control delivery

```sh
./overwatch alert-priority network 1 3
./overwatch alert-policy network enable 300
start=$(date +%s)
./overwatch alert-window synthetic network maintenance "$start" "$((start + 3600))"
./overwatch alert-windows synthetic
./overwatch alert-window-cancel 1
./overwatch alert-history synthetic
```

The priority command sets the minimum accepted rank and the repeat count for promotion by one rank, capped at critical. Set the count to zero to disable escalation. Cooldown starts at resolution and prevents immediate reopening of the same series. Suppression and maintenance windows accept Unix seconds and apply to a source and module, or to a source with module set to `all`. Overwatch applies a window at processing time, including when a reading was sampled earlier. Windows are limited to 31 days and 64 concurrent or pending entries.

Alert policy affects in-app alerts. The observations and linked findings remain available while priority, cooldown or windows suppress delivery. Use `alert ID acknowledged` or `alert ID resolved` to change state. The authenticated dashboard shows recent alert history at the selected source and playback cutoff. History uses decision time and reports opening, grouping, escalation, acknowledgment, resolution and suppression. For data migrated from schema 12, a checkpoint records the state present at migration. History retention follows the database time policy with periodic trimming to approximately 4,096 rows overall. Each query returns up to 250 recent rows.

## Filter the command center

In **Current alerts**, select a minimum priority and an alert state. The unresolved count reflects the displayed results. **Alert history** has its own minimum priority and decision filters, so you can review an escalation or suppression at the selected playback cutoff. Both panels honor the selected source and module and return the most recent 250 matching entries. Use **Informational**, **All states**, and **All decisions** to clear the panel filters.

## Monitor expected availability

Availability monitoring is opt-in for registered Bluetooth equipment, an enrolled sensor, or a named gateway on a configured router. The last argument selects alert rank.

```sh
./overwatch availability bluetooth beacon 3 2
./overwatch availability sensor remote-probe 180 3
./overwatch availability gateway branch WAN 2 3
./overwatch availability
./overwatch availability-disable gateway branch WAN
```

- **Bluetooth equipment.** After a confirmed detection, two to ten consecutive successful scans without a match can open an alert. A collector error or module disable interrupts an unfinished sequence. A later match closes the availability alert. Non-detection is limited evidence because advertisements can stop even when the equipment is working.
- **Enrolled sensors.** The collector checks elapsed receiver time since a sensor's last accepted message. Choose 60 to 86,400 seconds. An enrollment with no successful contact remains unknown. The sensor listener accepts recovery only through a new authenticated message. A sensor cannot submit outage measurements. A duplicate or denied message does not advance the contact clock. Run the collector through `overwatch start` or `overwatch collect` on the receiving host.
- **Gateway health.** One to ten consecutive successful router polls reporting delay, loss, forced-down, or down can open an alert. A missing gateway, unmonitored status or failed poll breaks an unfinished sequence. A monitored online result closes the alert. Router cache absence provides insufficient evidence of gateway or device availability.

Availability findings use the selected rank and limited confidence. Each evidence sample is inspectable in the dashboard and retained by digest in reproducible reports. Replay verifies the retained negative samples and the version of the configured rule. Recovery resolves an open availability alert in the same transaction as the verified recovery sample and records the reason in alert history. An acknowledged alert can also recover automatically. A continuing outage creates one finding until the monitored source recovers. A suppressed opening stays in decision history. Revoking a Bluetooth device or sensor retires its monitor and preserves previous findings.

Scheduled summaries use the existing local reporting workflow.

## Schedule an availability check

```sh
./overwatch schedule monitored-assets asset-availability sensor 15
./overwatch job-runs monitored-assets
./overwatch job-result RUN_ID
```

Choose `local` for Bluetooth and ICMP rules, `sensor` for enrolled sensor contact, or `router` for configured gateway rules. The workflow evaluates active, owner-configured monitors using authorized evidence already in the workstation database. It records a private JSON receipt in **Reports and workflows**.

Sensor checks compare the last authenticated contact with the rule deadline. Bluetooth and ICMP checks use twice the configured poll interval with a 30-second minimum. Gateway checks use twice the workflow interval. The receipt distinguishes confirmed availability, unavailable assets, missing or stale evidence, unavailable collection, and monitors paused by settings or policy. It counts every active rule in the selected source and shows up to 96 details, with non-confirmed states first.

Collection, policy changes, and alert delivery use their existing controls. The availability check only reads monitor state and writes workflow history. [Scheduled availability verification](../artifacts/scheduled-asset-availability.json)

## Deliver alert events to a local webhook

Start a trusted local HTTP receiver, then opt in to one source and minimum alert rank. In the current local workstation view, open **Current alerts → Local alert webhook** to enable, edit or disable delivery. The dashboard and CLI share the same setting. Run the regular collector with `overwatch start` or `overwatch collect` to deliver the queue.

```sh
./overwatch alert-webhook enable 18726 /alerts local 2
./overwatch alert-webhook
./overwatch alert-deliveries
./overwatch alert-webhook disable
```

The destination is `127.0.0.1` on the configured port. The path accepts letters, digits, underscores, hyphens and slashes. Delivery uses a POST with `Content-Type: application/json`. An explicit source can be `local`, `sensor`, `router` or `synthetic`. New opening, escalation and resolution decisions at or above the minimum rank are eligible. The queue starts when the hook is enabled. Earlier, grouped and suppressed decisions stay in alert history.

The body contains `schema` (`overwatch.alert-webhook/v1`), `event_id`, `alert_id`, `recorded_at` (Unix seconds), `source`, `module`, `event` and `priority`. Measurement values, asset identifiers and evidence stay in Overwatch. The collector treats a 2xx status as success, uses a two-second request deadline and ignores redirects. Use `event_id` to deduplicate retries for one Overwatch state. At most one request starts every five seconds. Failures retry up to twice, after at least 10 and 30 seconds. Pending events expire after five minutes and delivery status is bounded to 256 rows, favoring newer pending events. Changing or disabling the destination cancels the queued requests. A request already started may finish. Review this configuration before starting a collector with restored state.

Open **Alert history** in the command center to see webhook status and attempts alongside the alert decision. Live changes trigger an alert event and refresh the panel. Historical playback shows the last recorded delivery state at the selected time. Status is available for retained delivery records. An upgrade from schema 33 records each existing delivery state at migration time, so earlier playback shows the alert decision alone.

## Schedule an authorized notification digest

On macOS or Linux, configure the local receiver and then explicitly authorize a digest for the same source.

```sh
./overwatch alert-webhook enable 18726 /alerts local 2
./overwatch schedule alert-digest notification-digest local 15
./overwatch job-runs alert-digest
```

The receiver continues to get individually queued alert events through the existing webhook. The scheduled workflow sends a separate aggregate after its due time. It uses the webhook’s source and minimum rank, and counts opening, escalation, and resolution decisions recorded after workflow authorization and within the most recent interval. Choose a cadence from 5 minutes to 30 days. A missed interval coalesces into one current window. An empty window records a receipt without a POST.

The receiver gets `overwatch.alert-digest/v1` with `run_id`, `source`, `since`, `until_exclusive`, and `counts` for `opened`, `escalated`, and `resolved`. Each run makes at most one POST attempt, using the loopback-only destination, two-second request deadline, and 2xx success rule. A failed request appears in workflow history. The authenticated dashboard shows the result in **Reports and workflows**.

Changing the endpoint, source, or minimum rank, or disabling the webhook, pauses associated digest schedules. To authorize the current configuration for a paused schedule with a matching source, run `./overwatch job-enable alert-digest on`. This starts a fresh history boundary. A POST already selected under the previous permission may finish at its original destination. [Notification digest verification](../artifacts/scheduled-notification-digest.json)

## Monitor an ICMP path

Authorize a target in **Network → Local network configuration → Latency and packet loss**, then choose **Save interruption alert**. Set the consecutive missed-batch count and alert severity. A received echo reply resolves an open interruption. Use the opaque `series` from `./overwatch icmp-health` for the equivalent CLI control.

```sh
./overwatch availability icmp SERIES 2 3
./overwatch availability
./overwatch availability-disable icmp SERIES
```
