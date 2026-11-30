# Thresholds and alert lifecycle

Overwatch groups baseline deviations and configured threshold crossings into in-app alerts. A finding can join an active upstream alert when same-source correlation associates it with shared infrastructure. Each group records its priority, current state, count and most recent evidence. External delivery has no configured transport.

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

The workstation exposes equipment and sensor health through its inventory and health views. Dedicated transition alerts for equipment availability and missing sensor contact remain open. Scheduled summaries use the existing local reporting workflow.
