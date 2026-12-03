# Changelog

## Unreleased

- An explicitly enabled Radio dashboard can start a finite RTL-SDR power recording with a fixed gain and frame count.
- The writable Radio dashboard can delete retained spectrum history after confirmation and a check for concurrent changes.
- Radio reports compare the latest noise-floor estimates with eight preceding frames and cite the supporting measurements.
- Keyboard users can inspect a waterfall frequency and follow its measured power across retained frames.
- macOS and Linux operators can delete one managed backup by snapshot ID with explicit confirmation.
- Radio reports show observed power-threshold transitions and evidence for repeated activity, excluding comparisons across long gaps.
- A locally configured RTL-SDR driver can show a temporary, uncalibrated spectrum in the current dashboard without adding a capture or history frame.
- Availability history stays available during a failed findings read. Matrix updates apply once keyboard focus leaves the table.
- Opening a sensor still loads its recent observations if the dashboard panel briefly hides while the disclosure event is pending.
- Current alerts can be filtered by minimum priority and state. Alert history can be filtered by minimum priority and decision at the selected playback cutoff.
- Finding review shows earlier digest-verified findings connected through explicitly authorized registry evidence links at the selected cutoff.
- Baseline comparisons show median, percentiles, spread, and median trend for eligible readings, with links to retained sample evidence.
- Live workstation diagnostics show SQLite database, write-ahead log, and shared-memory file sizes alongside the logical page budget.
- Intelligence timeline filters use authorized asset evidence links, scopes, and tags at the selected playback cutoff.
- Intelligence timeline filters match event type, finding severity and confidence, sensor, subject, metric, and evidence digest before the 250-event limit.
- Radio can download portable spectrum evidence with the original capture or fixture bytes, source and time bounds, and offline digest verification.
- macOS can measure signal strength for one registered Bluetooth device on demand without adding the check to retained history.
- macOS can summarize nearby Wi-Fi channels from CoreWLAN’s cache in the dashboard and CLI, with an explicit one-shot scan available from the CLI.
- Standalone HTML reports include a print layout and a digest that matches the evidence bundle.
- The retention preview counts expiring raw observations and primary findings by source and module.
- The dashboard and CLI show effective per-module retention limits, including inherited workstation ceilings and disabled archives.
- DNS health shows the last successful result and its evidence when the configured probe fails to resolve an address.
- One-off receiver captures can return validated spectrum readings without saving them.
- Radio playback lists the frequencies that cross the selected power threshold and shows the readings from both frames.
- Finding review connects related observations and counterevidence in a keyboard-operable graph with links to the retained evidence.

- External AI execution can be enabled for one approved request at a time on macOS and Linux.
- External AI request review shows the destination, redacted JSON, and exact approval digest. Approval is recorded locally.
- Local AI requests can use smaller context and output budgets. The approval digest binds both values.
- Workstation Wi-Fi history highlights repeated observed interruptions and lists the recorded times.
- macOS can check the CoreBluetooth connection state of an explicitly registered peripheral on request.
- Registered Bluetooth equipment shows recorded detection changes with evidence links to the scans on both sides.
- Authorized Wi-Fi access point views show peers with the same reported network name and link to each signal observation.
- Managed workstation backups preserve validated receiver snapshots and radio history. Restored history starts idle.
- The Radio view shows the requested band, maximum bin width, and tuner gain for the selected receiver frame alongside the driver’s reported bin width.
- The current writable Radio view can stop an active spectrum recording while preserving its retained frames.
- The Radio view can check macOS and Linux workstations for RTL-SDR and Airspy USB receiver candidates.
- Scheduled reports can use retained router telemetry, including monthly network health assessments.
- Manual report downloads preserve the preview's contents and generation time. If the underlying data changes, the dashboard asks the operator to generate a new preview.
- macOS and Linux desktop windows open a system Save dialog for authenticated report exports.
- The evidence dialog announces digest verification, summarizes verified measurements and exposes the complete JSON through a keyboard control.
- Diagnostics refreshes keep the resource history open and preserve keyboard focus. Request failures and recovery are announced.
- Radio playback continues as same-grid frames arrive and stops at the newest frame that was available when playback began.
- Sensor senders can inspect private queue depth, sequence bounds and the next sample time with `sensor-outbox-status`.
- The Radio view and CLI show whether the monitor is recording, stopping or idle, plus the last recording outcome.
- Radio reports summarize retained band noise and occupancy. They can cite nearby verified Network findings and linked equipment within the same observation source.
- Changing dashboard filters or leaving historical playback cancels obsolete reads so the current view can load immediately.
- Export briefing review packs for offline PackWrite validation. Exports from saved runs include the matching evidence bundle digest.
- Workstation diagnostics show the count, mean and maximum elapsed time for recent local module polls.
- Radio waterfalls show UTC and frequency axes. Selecting a cell pauses playback and shows its exact timestamp, frequency and power.
- Dashboard launchers support a configurable concurrent request limit of 8–32. The default is 12.
- macOS can replace an unresponsive Bluetooth manager once before sampling and records successful startup recoveries.
- macOS packaging validates system-only runtime linkage and supports a persistent WebKit event stream smoke check.
- Stream authenticated local event pages over a persistent response on runtimes that support generated HTTP bodies.
- The collector and scheduler stay available through failed writes when the state volume fills, then resume as space returns.
- New retained observations bind acquisition, authorization, privacy classification and ingestion-time retention settings into their evidence digest.
- macOS Bluetooth records specific readiness failures and retains measurements only from a complete observation window.
- macOS and Linux can schedule passive inventory of an explicitly authorized private IPv4 prefix with local workflow receipts.
- Explicitly authorized macOS and Linux notification workflows can send scoped alert counts to a configured local webhook.
- Scheduled asset availability checks record freshness and status for configured monitors.
- Scheduled baseline evaluations record bounded comparisons against current policies for a selected source.
- Scheduled sensor diagnostics record retained contact and delivery health in private workflow history.
- Sensor supervision on macOS and Linux reports the underlying exit status. Mixed workload tests keep a bounded log tail even when temporary log files are unavailable.
- Owner-managed retention schedules record the applied workstation policy and the number of expired observations in workflow history.
- The workflow dashboard shows schedule parameters and retained run history, including completed results from before a later failure.
- The sensor dashboard shows authorized and reported capabilities, delivery health, and recent evidence for each enrolled sensor.
- Sensor agents and receivers negotiate delivery-time queue depth reporting while preserving queued payloads and legacy v1 compatibility.
- Headless workstations can shut down cooperatively from a second terminal using `overwatch stop [PID]`.
- Workstation configuration preflight reports effective numeric limits and logging settings, with redacted errors for invalid values.
- macOS and Linux can acquire an explicit RTL-SDR spectrum snapshot and show uncalibrated receiver power in the local Radio view.
- An opt-in RTL-SDR monitor retains a bounded history for the local waterfall, frequency occupancy and noise-floor charts.
- The current workstation dashboard can enable, edit or disable the local alert webhook.
- Alert history shows webhook status and attempts in live and historical dashboard views.
- macOS and Linux collectors can deliver scoped alert metadata to an opt-in local webhook and retain delivery status.
- Managed backups recover after an interrupted SQLite writer leaves a rollback journal in private staging.
- macOS and Linux restore verify the database in private staging before making it available to the workstation.
- Windows x64 bundles include opt-in Task Scheduler setup for the enrolled Network agent and TLS receiver.
- macOS bundles include a LaunchAgent installer for enrolled sensors and the TLS receiver.
- Windows x64 supports enrolled Network sensor agents and the pinned TLS receiver, with an owner-only credential generator.
- The Linux sensor service installer also supports running the TLS receiver under systemd.
- Linux bundles include a systemd user service installer for enrolled Network sensors.
- Linux sensor agents advertise their native adapter, enforce Network scope and can deliver buffered observations to an enrolled receiver over private TLS.
- Linux desktop installations can register Overwatch in the current user's application menu.
- Linux x86-64 and ARM64 bundles can open the private command center in a GTK desktop window.
- Linux x86-64 and ARM64 archives include a per-user installer with file verification, upgrade and rollback.
- Increased dashboard control contrast, named the collection module groups, and added a numbered, timestamped radio replay position.
- The macOS and Windows desktop windows hand keyboard focus to the embedded command center.
- Windows initializes its database before launching the dashboard and collector together.
- Keyboard focus follows dashboard unlock and panel navigation. A skip link reaches the observation filters, and the evidence dialog has an accessible name.
- Windows x64 supports per-user desktop installation, upgrade and rollback with package checksum verification.
- Windows x64 can open the read-only command center in a native WebView2 window.

- The Windows dashboard shows read-only settings and probe results, with a PowerShell notice for Network configuration.
- Windows x64 can measure DNS resolution state and response time for one explicitly authorized resolver, port, name and record type.
- Windows x64 can measure ICMP latency and loss for one explicitly authorized target and configure interruption alerts through the CLI.
- Windows x64 workstation diagnostics show CPU, memory, and state-volume usage from the continuous collector.
- Windows x64 can start the dashboard and opt-in passive Network collector together and stop them from the same terminal.
- Windows x64 supports opt-in passive interface state and throughput collection.

- Windows x64 shows preferred default gateways and per-interface DNS settings in the local Network view and CLI.

- Windows x64 shows the current IPv4 and IPv6 routing table in the Network view and CLI.

- Windows x64 now shows native interface state and IPv4 and IPv6 addresses in the local Network view.

- Added an experimental Windows x64 headless package with private state, a read-only dashboard, and synthetic replay.

- Linux Network diagnostics support opt-in DNS resolution, ICMP latency, packet loss, and interruption alerts.

- Linux Network diagnostics now show main-table default gateways and resolver file settings.

- Linux Network diagnostics now show an experimental read-only IPv4 and IPv6 main routing table.

- Linux diagnostics now report host and collector CPU, memory, and state filesystem capacity.

- Added hosted Apple Silicon desktop and Linux ARM64 headless qualification with native distribution archives.

- Added an experimental Linux x86-64 headless bundle with passive network monitoring and a workstation capability registry.

- Network availability history distinguishes missing, inactive, and active selected interfaces.

- Schema 32 adds optional ICMP interruption alerts with recovery and playback, plus a local network availability matrix.

- Schema 31 adds opt-in IPv4 and IPv6 ICMP latency and packet-loss history for an explicitly authorized target.

- Schema 30 adds opt-in DNS resolution health and latency history for an explicitly authorized resolver and test name.

- Opt-in local network configuration history now records routing changes in the Network timeline.

- Added a scoped view of the current default, supplemental, interface-scoped, and service-specific macOS DNS resolvers.

- Added an authenticated on-demand IPv4 and IPv6 routing table for the local macOS workstation.

- Schema 29 adds opt-in local network configuration history with redacted change categories.

- Added on-demand macOS interface addresses, prefix lengths, link flags, default gateways, and primary DNS settings.

- Keep the collector and dashboard available when native adapter input spooling fails.

- Schema 28 adds passive receive and transmit throughput from 64-bit macOS interface counters.

- Schema 27 defaults new router profiles to gateway-only collection and lets operators opt in to scoped neighbor snapshots.

- Schema 26 adds independent aggregate-only identity policies for Wi-Fi and Bluetooth collection.

- Schema 25 adds local Wi-Fi and network interface selection with separate name-scoped observation series.

- Standalone and supervised dashboard shutdown reaps the listener after native adapter discovery, including when the collector stop file cannot be created.

- Schema 24 adds per-module deadlines and output limits for native adapter polls, with distinct health codes for each limit.

- Schema 23 adds per-module allowlists for new normalized observations, with dashboard and CLI controls.

- Schema 22 adds per-module structured log thresholds with CLI and dashboard controls.

- Schema 21 adds independent module intelligence modes for full analysis, baseline deviations, and configured rules.

- Schema 20 adds per-module raw retention and archive limits with authenticated dashboard and CLI controls.

- Finding review plots verified baseline deviation and correlation timing, with evidence links and retained-evidence availability at playback cutoffs.

- Measurement history area, distribution, paired scatter and heatmap views with quality filters, time zoom and evidence inspection.

- Source-scoped availability history for registered Bluetooth equipment, enrolled sensors and monitored gateways, with time buckets and inspectable evidence.

- Optional observation activity rings with source and time filters, reduced motion, and keyboard-accessible evidence and registry links.

- Ten-minute native Wi-Fi, Bluetooth, network and TLS sensor qualification with concurrent API reads, scheduled jobs and verified restore.

- Structured redacted health history, severity filtering, recovery guidance, and bounded collector restart after fatal signals.

- Live ingress rates, local CPU and memory diagnostics, database and volume budgets, and event-feed status in the command center.

- Six command center presets, keyboard panel reordering, wide and collapsed panels, named layouts, display density, and reduced motion.

- Reproducible Wi-Fi link quality scoring, observed association interruptions and channel validation candidates for owned access points.

- Opt-in access point identity for associated Wi-Fi history, evidence-linked changes, and comparison across authorized access points.

- Authorized asset profiles, revision history, manual evidence links, revocation, and cutoff-aware dashboard and topology views.

- In-app availability alerts for opt-in Bluetooth equipment, enrolled sensor contact and configured router gateways, with evidence-linked recovery.

- Source-scoped alert history, numeric thresholds with hysteresis, processing-time maintenance windows and group escalation.

- Synthetic spectrum and waterfall controls with selected-band comparison, noise-floor and occupancy charts, and labeled PNG export.

- Opt-in Ollama interpretation with a local payload preview, approval digest, scoped evidence references and provider timing.

- Authenticated, resumable live event feed with source-scoped cursors and bounded SSE pages.

- Authenticated local Citadel exchange for findings, measurements, reports, evidence, events, selected assets, and system health.

- Explicitly registered Bluetooth equipment with detection and signal history, advertisement connectability, and revocation.

- Associated Wi-Fi band, width, PHY and security context with per-band channel counts, signal comparison and evidence-linked configuration changes.

- Interactive network topology with historical dependencies, sensor contact status, and scoped router snapshot inspection.

- Weighted dependency and timing correlations, shared upstream alert grouping, and revisable competing hypotheses in finding review.

- Versioned environmental baselines with explicit approval, UTC grouping, sample freezing, reset, comparison and finding reproduction.

- Read-only OPNsense gateway history and scoped neighbor-cache snapshots through the CLI, API and command center.

- Native macOS command center bundle with an embedded Kujo runtime and local install and upgrade workflows.

- Hourly and daily archive tiers, checked local backup rotation, and scheduled SQLite compaction.

- Explicit sensor enrollment, TLS 1.3 intake, durable retry buffering, source-isolated history and credential rotation and revocation.

- Twelve deterministic report types with JSON, CSV, Markdown, HTML and evidence bundle exports.
- Explicit local report and evidence verification schedules with bounded, digest-checked run history.

- Historical playback projects dispositions at the selected cutoff and includes an intelligence and configuration timeline.
- Analysts can annotate, link evidence, dismiss, mark false positives, acknowledge, resolve and reopen findings. Schema 3 preserves retained legacy dispositions.
- Reproduce detector results from retained baseline readings through the dashboard, CLI or local API.

## 0.1.0 workstation preview

- Kujo CLI, authenticated loopback dashboard and bounded macOS collector.
- Real associated Wi-Fi metrics, aggregate Bluetooth activity and host interface health. Explicit private-scope IPv4 neighbor-cache inventory.
- SQLite-backed observations, registry, findings and review history.
- Deterministic baseline deviations, related evidence, synthetic replay, in-app alert grouping and cooldown, retention, backup and redacted summary exchange.
- Radio candidate hardware probe and synthetic spectrum and waterfall. Receiver-backed RF collection remains unqualified.

Production qualification remains open. Priority order is receiver-backed RF, hardware and platform fixtures, independently identifiable authorized device series, alert throttling and lifecycle, secure distributed sensing, and release packaging. The full specification also calls for richer radio and topology displays, additional report types and formats, provider integrations, and automation controls.
