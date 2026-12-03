# Storage maintenance and recovery

## Retention and archival

The collector applies retention at startup and about hourly. Run `overwatch retain DAYS` for an immediate pass. Raw retention uses ingestion time. The raw sequence-span limit also bounds retained detail when records arrive faster than the age policy removes them. During deletion, SQLite adds each expiring observation to both enabled aggregate tiers in the same transaction. A retry after interruption either sees the original rows or the committed aggregate, so the same observation is counted once.

The [retention writer termination check](verification.md#retention-writer-termination-checkpoint) verifies both sides of the WAL commit and a retry after the writer stops before returning a receipt.

| Settings | Default | Allowed range |
|---|---:|---:|
| `OVERWATCH_RETENTION_DAYS` | 30 days | 1–365 days |
| `OVERWATCH_RAW_MAX_ROWS` | 100,000 sequences | 1,000–100,000 sequences |
| `OVERWATCH_HOURLY_DAYS` | 90 days | 0–180 days |
| `OVERWATCH_DAILY_DAYS` | 365 days | 0–1,095 days |
| `OVERWATCH_DB_MAX_PAGES` | 16,384 pages | 1,024–65,536 pages |

Archive windows use the measurement timestamp and UTC hour or day boundaries. The archive retains counts, summed values, minima, maxima, first and last measurement times, and counts of findings present when the raw rows expired. Sources, modules, metrics and units stay distinct. Subject identifiers, raw values, and observation digests are omitted from aggregates. Channel groups have no mean. Set an archive window to zero and run retention to remove that tier. Existing SQLite files may require compaction before the effective page ceiling can be reduced.

The database page ceiling covers the main database. **Workstation diagnostics** separately reports the file sizes of the database, write-ahead log, and shared-memory sidecar. A reader holding an older snapshot can delay checkpoint progress and let the write-ahead log grow. The [concurrent storage check](verification.md#concurrent-storage-growth-checkpoint) measures growth with a held reader and verifies log truncation after the reader closes.

Run `overwatch retain-preview DAYS` on macOS or Linux before an immediate retention pass. The preview reads a snapshot of the existing current-schema database, applies the same raw age and sequence limits, and reports counts of expiring raw observations and their primary findings by source and module. The command writes no retained data. It covers raw observation expiry. The retention pass also manages archive tiers and operational history. New observations or policy changes can alter the counts between preview and execution.

### Scheduled retention

```sh
./overwatch schedule enforce-retention retain 1440
./overwatch job-runs enforce-retention
./overwatch job-result RUN_ID
```

The owner can register one retention schedule with an interval of at least 60 minutes. The schedule adds an auditable pass alongside the collector’s startup and hourly retention. It uses the workstation settings and any stricter per-module limits when the job runs. Its JSON receipt records the effective workstation limits and how many raw observations the committed pass expired. An unsuccessful pass appears in workflow history with a failure status. See the [scheduled retention verification](../artifacts/scheduled-retention.json).

### Retention by module

Set optional raw age, raw row count, hourly archive and daily archive overrides independently for each installed collection module. A blank dashboard field or CLI `inherit` uses the workstation ceiling. The shorter of the workstation and module limits applies. An archive override of zero removes that module's retained buckets in the named tier on the next pass. The raw row limit uses the newest sequences within the module across all sources. The workstation sequence-span limit also applies across the database.

```sh
./overwatch module-retention
./overwatch module-retention --effective
./overwatch module-retention wifi 7 10000 14 90
./overwatch module-retention wifi inherit inherit inherit inherit
```

In the live workstation dashboard, open **Collection modules → Retention by module**. Saving updates policy and records it in the local timeline. Apply it immediately with `overwatch retain DAYS`, or let the collector apply it at its next retention pass. A policy can govern rows from the workstation, enrolled sensors, authorized routers or synthetic replay for that module. Existing backups retain the state they captured. Widening a limit applies to future passes and can retain surviving records for longer.

The panel and `module-retention --effective` show the environment-derived limits used by the running process. The workstation sequence window spans all modules. The module row cap appears when it is stricter than the workstation window. Archive tiers display as off when their effective limit is zero. A manual `retain DAYS` uses the specified raw age for that pass. Receiver snapshots and monitor frames have their own [Radio retention controls](radio.md#record-rolling-rtl-sdr-power-history).

Read up to 250 buckets through **Archived measurements** in the dashboard or with `overwatch rollups SOURCE hourly|daily SINCE UNTIL`. Timestamps refer to bucket start, with an inclusive beginning and exclusive end. The archive displays current retained summaries within the measurement range. Reports show whole-day archive statistics separately from raw totals and comparisons. A bucket can contain only the expired portion of a period while other readings in the same period are still retained. Finding counts preserve aggregate context. Individual findings and their review history expire with their primary observation.

## Managed backups

```sh
./overwatch schedule nightly-backup backup 1440
./overwatch schedule weekly-compaction compact 10080
./overwatch backup-list
./overwatch job-runs nightly-backup
```

Creating a schedule is an explicit owner operation. Backup and compaction each allow one registered schedule and an interval of at least 60 minutes. The scheduler serializes backup, compaction, and retention claims. The worker invokes only a fixed local command with a 35-second subprocess budget. The managed pool lives under the owner-only state directory in `backups/`. No remote copy is created.

SQLite writes the snapshot into a private staging directory. If a receiver capture or retained radio history exists, the worker verifies its evidence and embeds a copy in the snapshot database. It takes a consistent SQLite copy of the radio history and drops the active monitor’s lease from that copy. The worker checks SQLite structure, records the byte count and SHA-256 digest of the complete snapshot, and publishes the database and receipt together by renaming the directory. A successful creation retains the three most recent snapshots subject to age. The default per-file limit is 32 MiB and can be set between 1 and 64 MiB through `OVERWATCH_BACKUP_MAX_BYTES`. Allow disk space for an additional staging snapshot and SQLite overhead. `OVERWATCH_BACKUP_DAYS` defaults to 30 and accepts 1–365. The collector prunes aged snapshots and abandoned staging directories during maintenance. Preserve any separately required copy outside the managed pool.

If a backup writer stops abruptly, its unpublished staging directory may contain a partial database and a SQLite rollback journal. Maintenance removes recognized staging files after the grace period. If the backup volume runs out of space, the job reports failure. After freeing space, let the next scheduled backup run and use `overwatch backup-verify` to check its snapshot.

Managed rotation may remove a snapshot while its receipt remains in workflow history. `backup-list` lists currently available snapshots. Inspect a current directory and restore it into new private state.

On macOS or Linux, remove an individual managed backup with `overwatch backup-delete SNAPSHOT_ID --confirm`. Use the numeric suffix shown by `backup-list`. The command returns `deleted` after removing that snapshot's database and receipt, or `absent` if the ID is already missing from the pool. It removes the snapshot from the list in one filesystem rename. If the process stops before unlinking both files, maintenance removes the private remainder after the grace period. The matching workflow history, live database, other snapshots, and separately exported copies remain available. Filesystem snapshots, external copies and readers that already opened the file follow their own retention.

```sh
./overwatch backup-verify /path/to/snapshot-123
OVERWATCH_STATE="$HOME/overwatch-recovered" ./overwatch restore /path/to/snapshot-123
```

Restore copies the snapshot into a private staging directory beside the requested state. It validates the managed receipt, checks SQLite, and verifies observation and completed workflow result integrity. It also verifies and extracts any embedded radio evidence before publishing the restored files into a new mode-700 state directory on the same filesystem. The filesystem must support hard links. An existing destination wins over a concurrent restore and its database is preserved. A restored radio history starts idle.

A failed copy or verification leaves the destination available for a retry. Forced termination can leave a private `.overwatch-restore.*` staging directory beside the destination. Remove a staging directory only after confirming that its restore process has ended. If an interruption occurs during publication, use `overwatch verify` on a destination that contains a database. An empty destination directory can be removed before retrying.

Plain SQLite snapshots produced by `overwatch backup FILE` remain supported and contain the main workstation database. Receipts check for file changes and provide no signer identity. Only restore backups from trusted provenance.

Snapshots contain private measurements, reports and server-side sensor credential proofs. They omit separate dashboard key files, sensor agent outboxes, TLS keys and other backup artifacts. Store or copy snapshots only on storage appropriate for the data. Review restored sensor authorization, schedules and collection settings before restarting services.

Use `overwatch compact` for an on-demand SQLite checkpoint and vacuum. The operation reports before and after page counts. Active readers and writers can delay maintenance. A failed run remains inspectable in workflow history.
