# Architecture and analytical method

## Process and extension boundaries

```mermaid
flowchart LR
    OS[macOS frameworks] --> Adapter[Bounded native adapter]
    Adapter --> Collector[Kujo collector]
    Collector --> Validation[Observation validation and scope gate]
    Validation --> Analytics[Kujo baseline and evidence]
    Analytics --> SQLite[(Private SQLite)]
    CLI[Kujo CLI] --> SQLite
    API[Kujo loopback API] --> SQLite
    UI[Command center] --> API
```

The macOS adapter owns framework access and bounded transport. Its process accepts one fixed module mode and emits a compact JSON envelope with a status and, for observation modes, up to four typed readings. The collector limits command execution time and output, accepts a fixed module set, and never evaluates collected text as a command. The same observation service validates values, enforces source and subject rules, and writes measurements and findings in one immediate transaction. SQLite WAL and a busy timeout support concurrent reads and writes. The schema version is in `PRAGMA user_version`.

An adapter extension should expose permissions and acquisition failure, pass measurements with explicit units, define a validation rule, and qualify both supported and unavailable cases on the target OS. Its service must retain source provenance. Define a different source or sensor identity before connecting a remote collector. A future sensor protocol should authenticate each installation, scope every capability, bound offline buffering, reject duplicates and validate clocks before ingest. No remote sensor endpoint is enabled by this release.

## Observations and findings

| Record | Meaning |
|---|---|
| Measurement | Normalized timestamp, module, metric, unit, value, quality, source, sensor and subject |
| Baseline | Up to 32 preceding good samples from the same series in the prior seven days, with five minimum |
| Finding | A deviation from that baseline, with a method version, magnitude, threshold, evidence digests and alternative explanations |
| Related deviation | A separate finding for the same subject, sensor and source in the previous 120 seconds, from a different module |
| Alert group | One unresolved in-app alert per series, counting repeated deviations and linking the most recent supporting finding |
| Review state | Operator-controlled open, acknowledged or resolved state with a SQLite audit receipt |

The rolling detector uses the sample mean and sample standard deviation with Bessel's correction. It finds an absolute deviation at or above the greater of three standard deviations and a unit-specific floor. Floors are 8 dBm, 25 ms or Mbps, and 1 for other tracked measurements. A prior flagged reading is skipped during baseline selection. Channel is categorical and omitted from this detector.

Findings use advisory severity and limited confidence. Sample quality, evidence completeness and operational impact all depend on the adapter and environment. Local Wi-Fi metrics are associated-link readings without a stable access point identity. Switching access points can change the series, so review the current link and compare with independent evidence. A coincident change may support an investigation. Establishing causation requires verification outside this engine. Synthetic test outcomes do not establish real-world sensitivity, specificity or false-positive rates.

Playback filters readings and findings by measurement timestamp. Finding dispositions and module state displayed alongside historical readings reflect the current database. A fully reconstructed as-of state requires a separate event-sourced projection. Baseline references can expire independently; the exact list of baseline digests and summary statistics remain in a finding while its primary observation is retained.

## Data lifecycle

Observations are deduplicated by SHA-256 of their normalized JSON bytes. Verification also compares the indexed fields to the payload. Digests are unkeyed integrity checks. They do not authenticate collection origin or prevent a writer with database access from replacing both payload and digest.

The collector deletes observations older than the configured ingestion age or outside a recent sequence window of about 100,000. The database targets a 16,384-page cap. Findings cascade with their primary observation. The audit table records module changes, registrations, finding review and alert changes. Retention also prunes old audit receipts and caps their recent sequence window at about 10,000. Historical aggregation tiers, backup rotation and encrypted remote replication need separate qualification before continuous production deployment.
