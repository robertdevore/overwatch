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

The supervised collector samples workstation resources approximately once per minute on macOS. The resource display identifies missing fields and marks samples older than 180 seconds as stale. When the collector is disabled or unavailable, observation rates and database counters can still be reported by the dashboard. The resource history retains up to 1,440 samples from the previous 24 hours. Its API returns the latest 12.

| Metric | Measurement |
| --- | --- |
| Host CPU | Change in non-idle CPU ticks as a share of all CPU ticks over the interval |
| Collector CPU | User and system CPU time of the collector process divided by monotonic elapsed time. One fully busy core is 100%. |
| Collector memory | Resident bytes and physical footprint reported for the collector process |
| Host memory | Physical, wired, and compressed bytes as separate counters |
| State volume | Capacity and bytes available to the workstation process for writes |
| Database growth | SQLite allocated and reusable pages against the configured page limit |

CPU percentages need two samples. The collector reports CPU time for its process. Host CPU also reflects activity from the dashboard, adapter subprocesses, and other software. Process restarts or invalid counter intervals suppress the affected deltas. The database page count covers the logical database. The native volume counters cover the state filesystem. See Apple's [process resource usage fields](https://developer.apple.com/documentation/kernel/rusage_info_v2) and [Mach host counters](https://github.com/apple-oss-distributions/xnu/blob/main/osfmk/mach/host_info.h).

The workstation summary shows current sensor contact and the most recent reported queue depths of connected sensors. Workflow counts include active runs within their deadline and failures or interruptions in the last day. The browser tracks event-feed states independently of the data API. Use `doctor` for SQLite's explicit integrity check. The diagnostics report includes the latest retained resource sample and its timestamp. It reflects the state at report generation.
