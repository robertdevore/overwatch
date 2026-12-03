# Operational diagnostics

The command center displays accepted observations in the last minute for the selected live source and module. Expand **Workstation diagnostics** under **Collection modules** for rates, resource measurements, and local workflow and sensor status.

```sh
./overwatch diagnostics
./overwatch diagnostics sensor
./overwatch diagnostics router
./overwatch doctor
./overwatch brief diagnostics local
```

The rate counts retained accepted rows by ingestion time. It uses the recent 60- and 300-second windows ending at the response time. A successful multi-metric poll can accept several rows. Retried duplicate observations contribute one accepted row. The last observation time and last ingestion time indicate freshness. Average ingestion lag uses nonnegative differences between observation and ingestion times over five minutes. Source-clock discrepancies and time spent buffering can affect this estimate. Future measurement timestamps are counted separately. The command center presents these rates in a current live view, outside historical playback and synthetic replay.

The continuous collector samples workstation resources approximately once per minute on macOS and on the experimental Linux and Windows x64 builds. The resource display identifies missing fields and marks samples older than 180 seconds as stale. When the collector is unavailable, the dashboard can still report observation rates and database counters. The resource history retains up to 1,440 samples from the previous 24 hours. Its API returns the latest 12.

**Recent resource samples** stays open and keeps keyboard focus during successful refreshes. The diagnostics timestamp updates as ordinary text. The live status announces a failed request and the return of diagnostics.

**Platform capabilities** identifies the workstation operating system and architecture and lists the requirements for each feature. An authenticated Chromium check exercises the Windows x64 label in the read-only dashboard using the Windows capability response from a fixture.

| Metric | Measurement |
| --- | --- |
| Host CPU | Change in non-idle CPU ticks as a share of all CPU ticks over the interval |
| Collector CPU | User and system CPU time of the collector process divided by monotonic elapsed time. One fully busy core is 100%. |
| Collector memory | Resident bytes and physical footprint reported for the collector process |
| Host memory | Physical, available, wired, and compressed bytes where the operating system reports them |
| State volume | Capacity and bytes available to the workstation process for writes |
| Module poll timing | Count, mean, and maximum elapsed milliseconds for local Wi-Fi, Bluetooth, and Network polls completed in the sample window |
| Adapter call timing | Count, mean, and maximum elapsed milliseconds for bounded native calls made by those polls |
| Database growth | SQLite allocated and reusable pages against the configured page limit. Write headroom includes reusable pages and unallocated pages below the ceiling. Live diagnostics also reports the database, write-ahead log, shared-memory file, and their combined lengths in bytes. |

Poll timing uses a monotonic clock from a successful claim through its health update. It includes adapter work, observation processing and, for Network, any configured probes run during the poll. A poll that records an adapter failure still contributes its elapsed time. Adapter call timing starts before the bounded subprocess request and ends after handling its result. It excludes database work around the call but includes process setup, timeout cleanup and output validation. A poll that stops before starting the call only contributes to whole-poll timing. Older samples show whole-poll timing alone. Empty sample windows omit module rows. These timings describe the workstation independently of the selected observation source.

In a 76-second Intel macOS Network smoke test, the latest resource sample covered three polls. The native calls averaged 92.7 ms and the whole polls averaged 147.9 ms. The authenticated diagnostics endpoint reported both measurements and the supervisor shut down cleanly.

CPU percentages need two samples. The collector reports CPU time for its process. Host CPU also reflects activity from the dashboard, adapter subprocesses, and other software. Process restarts or invalid counter intervals suppress the affected deltas. The database page count covers the logical database. The native volume counters cover the state filesystem. See Apple's [process resource usage fields](https://developer.apple.com/documentation/kernel/rusage_info_v2) and [Mach host counters](https://github.com/apple-oss-distributions/xnu/blob/main/osfmk/mach/host_info.h).

The database file sizes describe the main SQLite database and its sidecars at the time they are read. Missing sidecars count as zero. File sizes can change during writes or checkpoints. Paths are omitted. The page ceiling applies to the logical database. Use the file sizes to see how much the write-ahead log adds during concurrent activity. [Measured storage growth](verification.md#concurrent-storage-growth-checkpoint)

Linux reads aggregate CPU ticks and physical and available memory from the kernel. It treats I/O wait and stolen time as non-busy time, and uses the collector process's user and system ticks and resident pages for process metrics. The state filesystem supplies total and writable bytes. Linux omits the macOS wired, compressed, and physical-footprint counters. [Linux kernel proc filesystem](https://docs.kernel.org/filesystems/proc.html)

Windows reports physical and available memory, state-volume capacity and writable space, and the collector’s working set and interval CPU. Host CPU uses user and non-idle kernel time. Windows with more than one processor group leaves host CPU unavailable because the API reads one group. Wired memory, compressed memory and collector physical footprint are unavailable. [Windows CPU counters](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-getsystemtimes) · [Windows process memory](https://learn.microsoft.com/en-us/windows/win32/psapi/process-memory-usage-information)

The workstation summary shows current sensor contact and the most recent reported queue depths of connected sensors. Workflow counts include active runs within their deadline and failures or interruptions in the last day. The browser tracks event-feed states independently of the data API. The diagnostics report includes the latest retained resource sample and its timestamp. It reflects the state at report generation.


The dashboard probes installed platform capabilities once at service startup. CLI diagnostics still probe on demand. In an isolated ten-request comparison with a controlled 200 ms adapter delay, the dashboard made one adapter probe instead of ten, and median response time fell from 288.8 ms to 41.2 ms. Restarting the dashboard refreshed the capability snapshot. This comparison isolates the cost of probing and leaves the cause of the endurance timeout open.

## Check database integrity

Run `overwatch doctor` on a workstation database, or `pwsh -File ./overwatch.ps1 doctor` on Windows. It opens the existing database in SQLite read-only mode, includes committed WAL pages, and runs `PRAGMA quick_check(1)`. It reports the observed schema, when available, and returns zero when the check and current schema pass. For an older supported schema it returns `upgrade-required` without migrating. Other nonzero outcomes distinguish missing, unreadable, unsupported, or structurally invalid storage. The report omits raw SQLite errors and internal details from failed checks.

The dashboard and diagnostics reports use inexpensive page counters. Free space on the state volume is a separate resource measurement. Run `verify` to validate normalized evidence digests and indexed values. [Storage health verification](../artifacts/storage-health.json)

## Health history and recovery

Expand **Workstation health history** to view stable event codes and recovery guidance. Choose the minimum severity to display. The CLI and authenticated API expose the same history.

```sh
./overwatch diagnostic-events warn
OVERWATCH_LOG_LEVEL=debug ./overwatch start
```

Set `OVERWATCH_LOG_LEVEL` to `debug`, `info`, `warn`, or `error` before starting Overwatch. The default is `info`. This level controls recording. The display filter selects among events that were recorded. Each entry uses a fixed event code, component and severity. Collector events may include the module category. Record counts coalesce repeats by code and module within a wall-clock minute. Console output uses the JSON schema `overwatch.operational-log/v1`. The workstation database retains up to 1,024 event groups and the API reports up to 100 from the previous seven days. The diagnostics report includes the latest warnings and errors with their recovery guidance.

Set a module's recording threshold in **Collection modules → Log level**, or use `overwatch module-log MODULE inherit|debug|info|warn|error`. An explicit setting takes precedence for that module's structured operational events. **Workstation default** inherits `OVERWATCH_LOG_LEVEL`. Service-wide events continue to use the workstation threshold. Changes take effect for subsequent events and appear in the module's operational timeline. The health history severity filter can reveal only entries that were recorded at the time.


The supervisor restarts collection after eligible fatal signals, up to twice per invocation. It waits two seconds for the first restart and four for the second. The dashboard stays on its original listener during collector recovery. Each restart uses the same private database, and the existing workflow lease handles interrupted work. Exhausted retries end the supervisor and shut down the dashboard. Collector configuration failures and dashboard failures end the supervised run. A sensor agent pauses on blocked enrollment, scope or trust and preserves queued observations.

A foreground workstation also accepts a cooperative stop request through its private run directory. On shutdown the supervisor gives the collector up to ten seconds to stop cooperatively. If it cannot create the stop file, it terminates the collector immediately. The dashboard receives a termination signal, with a three-second bounded wait once collector shutdown finishes.

If the state volume fills, a failed collection poll, resource sample or workflow write can roll back without ending the workstation. Committed evidence remains available through read-only dashboard requests. Polls retry on the normal collector cadence. A workflow whose claim was rolled back remains due. When the operational log cannot persist an entry, the collector emits `OW-LOG-STORAGE` to the console. See the [storage pressure qualification](verification.md#workstation-storage-pressure-checkpoint).

If the native runtime cannot create temporary input for an adapter, the collector reports the affected poll as unavailable and continues serving the dashboard. The recovery fixture uses a non-directory temporary path and checks that the collector reports both an unavailable registered Bluetooth adapter and an unavailable resource sample.

The operational log records stable categories and timestamps. Command arguments, credentials, remote addresses, identifiers from observations, and raw adapter error text are omitted. A standalone sensor uses redacted console events and its existing outbox. When workstation storage is unavailable, startup and supervisor failures still include a fixed identifier in console output.
