# Overwatch acceptance

The private Intel macOS preview is qualified for local evaluation within the scope below. The full workstation release candidate remains open. See [platform and receiver coverage](compatibility.md) for the distinction between measurements from native hardware, loopback integration, and synthetic replay.

## Engineering directive coverage

| Directive sections | Current evidence | Remaining qualification or implementation |
|---|---|---|
| 1–3, mission and Kujo implementation | Local-first application, [ecosystem audit](ecosystem-audit.md), [implementation report](kujo-implementation.md) and measured [source counts](../artifacts/source-composition.json). | Extend the audit before adopting further ecosystem components or native dependencies. |
| 4–5, platforms and modules | Intel macOS adapter and desktop, separately enabled collectors, [module and API contracts](contracts.md), bounded background service, collector recovery, [per-module intelligence modes](architecture.md#module-intelligence-modes) and [per-module storage budgets and archive horizons](storage.md#retention-by-module). | Apple Silicon, Linux and Windows qualification. Per-module resource, logging, hardware selection, privacy and observation-type controls remain open. |
| 6, Wi-Fi | [Associated-link metrics and link-quality analysis](wifi.md) measured on 5 GHz. Authorized access point history, 2.4 GHz and 6 GHz mappings exercised with fixtures. | Supported environmental scanning, on-device AP attribution, live 2.4 GHz and 6 GHz measurements, and airtime. |
| 7, Bluetooth | Live aggregate discovery callbacks and native non-detection. [Registered equipment](bluetooth.md) match and availability transitions exercised with fixtures. | Live positive match, sustained equipment availability, pairing and connection qualification. |
| 8, network | Live host interfaces and scoped local cache. [Router snapshot ingestion](routers.md) and [topology](topology.md) exercised with authenticated HTTPS fixtures. | Live appliance qualification, additional router families and broader reachability measurements. |
| 9, radio | [Native USB candidate probe and synthetic spectral replay](radio.md), including reproducible numerical band and peak results. | Receiver-backed samples, driver and device selection, receiver controls, and live calibration. |
| 10–11, registry and observation model | [Authorized registry](registry.md), [observation schema](../schemas/observation.schema.json), provenance, source isolation and historical revisions. | Some collection method, authorization scope and retention metadata lives in source-specific state or policy. The normalized payload has no per-record adapter ID or privacy classification. Validate each new adapter against its hardware and authorization boundary. |
| 12–14, intelligence and alerts | [Baseline policies](baselines.md), [correlation and hypotheses](correlation.md), scored findings, [thresholds and availability](alerts.md), alert decision history, replay and suppression. | Live detector calibration, evidence from verified dependency relationships, and additional alert delivery channels. |
| 15–17, history, storage and evidence | Cutoff-aware observations and reviews, archives, [verified backup and restore](storage.md), and [detector reproduction](architecture.md). | Longer retention and recovery drills, including interrupted backups and multi-day growth under concurrent activity. |
| 18–20, command center and analysis | [Saved layouts and responsive navigation](dashboard-layouts.md), [time series, area, distribution, paired scatter and heatmap](dashboard-layouts.md#measurement-history-charts), radial link indicator, optional observation activity rings, asset availability matrices, topology, spectrum and waterfall replay, historical comparison, [baseline deviation plot](baselines.md#finding-deviation-plot), [correlation timeline](correlation.md) and analyst review controls. | Broader visualization coverage, assistive-technology review and live receiver displays. |
| 21–23, reports, sensors and automation | [Twelve report types and scheduled local jobs](reporting.md), [authenticated receiver and buffered sensor agent](sensors.md), scoped automation audit records. | Physically separate sensor hosts, additional sensor platforms and broader scheduled workflows. |
| 24–26, interfaces and security | [CLI operations](operations.md), [authenticated loopback API](contracts.md), [resumable event pages](events.md) and [security assessment](../SECURITY.md). | Long-lived streaming support beyond bounded resumable responses, plus platform and deployment security qualification. |
| 27, optional AI | [Local Ollama interpretation](local-ai.md) qualified with one installed model. Explicit source, scope and evidence remain visible. | Broader model qualification. External provider integration remains unavailable. |
| 28–29, performance and operations | [Measured native and synthetic results](verification.md), [resource telemetry, diagnostic events and bounded restart](diagnostics.md). | Multi-day unattended soak, disk pressure and degraded dependency scenarios, idle power and modest-hardware benchmarks. |
| 30–31, Citadel and extensions | [Versioned Citadel contract](citadel.md) with scoped validation evidence and [adapter extension boundaries](architecture.md). | Future deployment profiles need their own platform or hardware verification. |
| 32–33, tests and evaluations | [Automated test suites](../tests), [synthetic replay fixtures](../fixtures), [intelligence evaluation](../tests/eval.json) and [qualification receipts](../artifacts). | Real-world detector accuracy, additional platform and long-duration tests, and assistive-technology verification. |
| 34–38, repository, packaging, demo and phases | Reviewed source, [operation and installation](../README.md), [local Intel macOS distribution](desktop.md), isolated synthetic replay and phase evidence in [release notes](../CHANGELOG.md). | Developer ID distribution, notarization and the other platform installers. Supporting gaps listed above remain open across phases. |
| 39–41, release and deliverables | Evidence for the 25 deliverables is indexed below. A release candidate requires the outstanding qualification and functionality identified here. | Verify directly with supported platforms, receivers and an authorized environment before closing production acceptance. |

## Deliverable index

| Deliverables | Repository evidence |
|---|---|
| 1–4. Source, application, Kujo backend and native adapters | [Application source](../src), [adapter source](../adapters), [build and run instructions](../README.md), [language and native boundary report](kujo-implementation.md). |
| 5–8. Desktop, CLI, API, schemas and migration | [Desktop source](../desktop), [CLI entry point](../overwatch), [API contracts](contracts.md), [record schemas](../schemas), [database initialization and migrations](../src/store.kujo). |
| 9–14. Intelligence, workflows, tests, Eval, fixtures and demonstration | [Analytical method](architecture.md), [workflows](reporting.md), [tests](../tests), [evaluation suite](../tests/eval.json), [fixtures](../fixtures) and [demo setup](../README.md#install-and-start). |
| 15–20. Installation, documentation, security, performance, hardware and platform matrices | [Installation](desktop.md), [documentation index](../README.md#reference), [security assessment](../SECURITY.md), [measured performance](verification.md#measured-performance) and [compatibility matrix](compatibility.md). |
| 21–25. Evidence, Citadel, release notes, known limits and expansion | [Verification receipts](../artifacts), [Citadel specification](citadel.md), [release notes](../CHANGELOG.md), [known limits](compatibility.md) and the priorities below. |

## Expansion priorities

1. Qualify the native adapters on Apple Silicon and an independent Intel host. Record the OS permission paths, live authorized access point attribution, positive Bluetooth device match, and separate-host sensor delivery.
2. Bring up a supported radio receiver and an authorized managed router. Verify actual sample provenance, device availability transitions and spectral measurements before calibrating detectors on those sources.
3. Close remaining command center and module-control coverage. Qualify keyboard and screen-reader workflows on macOS and measure responsiveness with representative live and archived data.
4. Measure multi-day operation with workflow overlap, connector outages, retention and storage pressure. Repeat on a modest workstation before setting broader operational targets.
5. Add individually qualified Linux and Windows adapters and packaging. Review the published Citadel contract with a separate consumer before extending it.
