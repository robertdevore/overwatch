# Workstation verification

Qualification ran on a 2019 Intel MacBook Pro, model MacBookPro16,1, with 16 GiB RAM, macOS 26.6.2 and Kujo 1.10.0. The native adapter built with the local SDK and warnings treated as errors.

## Run the checks

```sh
for source in src/*.kujo tests/*.kujo; do kujo check "$source" || exit; done
python3 tests/check.py
OVERWATCH_BROWSER='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome' python3 tests/check.py
python3 tests/native.py
python3 tests/soak.py
python3 tests/mixed_soak.py --seconds 600
python3 tests/idle_benchmark.py
./scripts/benchmark
```

The native test expects working local Wi-Fi, a Bluetooth-enabled workstation and appropriate OS permission. The test prints only metric names and adapter health. The optional browser check uses Chromium DevTools with a temporary profile and requires Node 22 or newer. It exercises the authenticated UI, source isolation, chart, waveform bands, evidence inspection, mobile layout and locking. The interface also exposes ordinary keyboard-accessible controls and an observation table with exact samples. A complete accessibility and screen-reader review remains open.

The workstation Eval runs the source launcher. Build the native adapter first on macOS or Linux so the DNS case can verify ordinary network observations alongside its authorized probes. Set `OVERWATCH_BROWSER` to include Chromium coverage.

```sh
./scripts/build-native
../spec/scripts/spec validate overwatch.spec.yml
kujo run --isolated-imports ../eval/main.kujo -- run tests/eval.json --output-dir .build/eval --json
```

The Eval result reports a gate verdict, executed check count and pass/fail outcome. The workstation gate includes fixture checks for explicit external AI approval, one-off radio capture privacy, and bounded receiver history and shutdown. For stream qualification, use the stream-capable runtime, set `OVERWATCH_REQUIRE_LIVE_EVENTS=1` and `OVERWATCH_BROWSER`, and run both `tests/eval.json` and `tests/intelligence-eval.json` with `--artifact-checksums`. Use Eval's `verify-manifest` against each output directory. The synthetic intelligence suite exercises insufficient measurements, changing values, evidence integrity, related deviations, alert grouping, threshold behavior and replay. Real-world detector accuracy and performance under hostile input require separate evidence.

## Measured performance

The benchmark stored 4,000 synthetic observations in a new database, including transactional validation and rolling analysis. It then executed 100 bounded queries for the latest 250 observations.

| Metric | Observed |
|---|---:|
| Ingestion wall time | 6.275 s |
| Ingestion throughput | 637.45 observations/s |
| Mean bounded history query | 3.161 ms |
| Whole benchmark wall time | 6.65 s |
| Maximum process RSS | 17,752,064 bytes |
| SQLite file after process exit | 2,129,920 bytes |

A separate 67.0-second supervised run completed 32 authenticated health requests, retained five native network samples, and shut down the loopback listener and collector. The first shutdown attempt exposed Kujo subprocess signal behavior. The supervisor now signals collector shutdown via a private stop file and uses a bounded fallback. This is a short smoke soak. The mixed native workload below extends this check. Lifetime storage growth, idle power and multi-day stability remain open.

See the redacted [verification receipt](../artifacts/verification.json) and [measured source composition](../artifacts/source-composition.json).

## Idle workstation checkpoint

The benchmark starts the normal supervisor against fresh private state on the Intel Mac. Every collection module stays disabled. The benchmark checks the authenticated dashboard before and after sampling and sends no requests during the interval. It observes cumulative CPU time and resident memory for the supervisor, collector, and dashboard every five seconds. Summed resident memory can count shared pages more than once. Short-lived subprocesses, other host activity, and browser rendering are outside these measurements.

| Idle sample | Combined CPU of one core | Collector CPU of one core | Peak combined RSS | Authenticated API ready | Shutdown |
|---|---:|---:|---:|---:|---:|
| 120.047 s | 0.292% | 0.100% | 40.45 MiB | 0.471 s | 2.271 s |
| 60.035 s | 0.366% | 0.133% | 41.25 MiB | 0.591 s | 1.291 s |

Both runs released their listener after shutdown and recorded no warnings. For this workload and development machine, compare future runs against 1% of one core for the three processes combined, 0.5% for the collector, 64 MiB of combined sampled RSS, and 2 seconds to authenticated API readiness. Energy draw and battery impact remain unmeasured. [Idle workstation benchmark receipt](../artifacts/idle-workstation-benchmark.json)

## Capability command startup

The POSIX launcher uses a small Kujo entry point for `capabilities`. On the Intel development workstation, seven interleaved calls per path measured a median of 281 ms through the launcher and 1,056 ms through the previous general CLI entry point. Independent verification workloads were active during the measurement. Both paths returned identical JSON. The new path rejected symlinked state and invalid arguments. A rebuilt signed Intel bundle also returned adapter capability data using its embedded runtime, without creating a database. [Capability startup receipt](../artifacts/cli-capabilities-startup.json)

Network configuration, route inspection, and DNS configuration now share the small POSIX entry point. In a separate five-call comparison per path, median wall times were 457 ms for configuration, 765 ms for routes, and 467 ms for DNS, versus 1,874 ms, 1,557 ms, and 1,260 ms through the general CLI. Each paired invocation returned the same JSON and exit status. The no-adapter and authenticated network checks passed.

The POSIX `init` command uses the existing Kujo storage initializer through a smaller entry point. Five interleaved cold starts per path measured 470 ms median through the launcher and 1,080 ms through the general CLI. Two simultaneous launches upgraded an actual schema 40 fixture to schema 41 and preserved all 36 observation digests. The command refused a newer schema. [Initialization measurements](../artifacts/cli-capabilities-startup.json)

The demo loader validates its fixture before writing the replay in one SQLite transaction. An induced storage error rolled back the entire replay. Five interleaved cold starts on the Intel Mac measured 1,001 ms median with the transaction and 1,065 ms before it. Both paths produced the same 36 observation digests, six findings and three alerts. Repeated and concurrent loads retained exactly 36 observations. The updated loader is still unqualified on ARM64. [Demo load measurements](../artifacts/cli-capabilities-startup.json)

The POSIX demo command now uses a smaller Kujo entry point with the same loader. A separate five-call comparison measured 859 ms median through the new path and 1,295 ms through the general CLI. The two paths produced identical findings, alerts and observation digests, and rejected the same malformed fixture. The launcher rejected writable-by-others and symlinked state before opening a database. [Demo command measurements](../artifacts/cli-capabilities-startup.json)

The POSIX `status` and `doctor` commands now share a smaller Kujo entry point. Five interleaved calls per path measured a median of 299 ms for `status` and 224 ms for `doctor`, compared with 1,309 ms and 890 ms through the general CLI. Standard output, standard error and exit status matched across current, missing, newly initialized, future-schema and damaged database fixtures. `doctor` left the missing database absent. [Workstation health startup receipt](../artifacts/cli-capabilities-startup.json)

The POSIX `backup`, `backup-limited`, and `compact` commands share a smaller Kujo entry point. Five interleaved runs per command measured median wall times of 252 ms, 360 ms, and 250 ms, compared with 2,013 ms, 2,637 ms, and 1,183 ms through the previous launcher. All snapshots passed SQLite integrity and matched the source schema and all 36 observations and their digests. The paths agreed on argument errors and refused an existing destination without modifying it. [Storage startup receipt](../artifacts/cli-capabilities-startup.json)

The nine POSIX module settings commands now use a smaller entry point and share command handling with the general CLI. Across five interleaved calls per build, median wall time fell from 2,549 to 612 ms for `module`, from 2,229 to 810 ms for `module-observations`, and from 2,719 to 793 ms for `module-retention`. Twenty command cases matched stdout, stderr and exit status, and the final module rows matched. The native interface listing used a deterministic adapter fixture. [Module settings startup receipt](../artifacts/cli-capabilities-startup.json)

POSIX workflow registration and enablement now share a smaller entry point. Across five interleaved calls per build, median wall time fell from 1,979 to 318 ms for scheduling a report, from 1,492 to 297 ms for scheduling baseline evaluation, and from 2,679 to 354 ms for changing an enablement setting. Twenty-five command cases matched outputs and status, and both builds produced identical job fields apart from timing. The comparison covered duplicate handling, source validation and notification authorization. [Workflow scheduling startup receipt](../artifacts/cli-capabilities-startup.json)

## Synthetic Radio dashboard timing

On the Intel development Mac, Chromium measured 224.9 ms to show the first synthetic Radio chart. Six returns to Radio after the browser cached the fixture had a 63.0 ms median and an 89.3 ms maximum. Timing starts at the dashboard filter change and ends on the animation frame after the spectrum canvas becomes visible. It includes loopback data loading, dashboard rendering and animation frame scheduling. The first measurement switches from local measurements to Synthetic replay. Later measurements keep Synthetic replay selected and switch between All modules and Radio.

For this fixture on the development Mac, compare future runs against 500 ms for the first entry and a 200 ms median for warm entries. One headless browser run establishes no production latency distribution. Independent ARM64 emulation and endurance checks were active during this measurement. [Timing receipt](../artifacts/radio-dashboard-timing.json)

To reproduce, use a separate private loopback dashboard with the synthetic demo loaded. Set `OVERWATCH_BROWSER` to a Chromium executable, and provide the demo URL and path to its dashboard key.

```sh
node tests/browser.mjs http://127.0.0.1:8765/ "$OVERWATCH_STATE/dashboard-key" radio-timing
```

## Release gate

Five workstation checks that timed out in the December 2 serialized Eval all passed when timed individually on the Intel Mac. They took 27 seconds for local network configuration, 29 for sensor TLS and scope, 31 for Citadel exchange, 65 for storage maintenance, and 207 for the end-to-end workstation check. The suite now gives those checks 60, 60, 60, 120, and 420 seconds respectively. See the [timing receipt](../artifacts/verification.json).

A full rerun with the new limits passed seven checks, timed out on four, and failed two fixtures while the host was also running the ARM64 GTK guest. The router fixture's three-second wait elapsed before it saw a request, and a Citadel fixture registration exceeded its 30-second command limit. All eight Eval artifacts verified after export. Full qualification remains inconclusive. [Rerun receipt](../artifacts/verification.json)

The router fixture now starts its control process before the timed TLS request, with an explicit module root under isolated Eval. A focused rerun passed in 57 seconds and verified all eight artifacts. The case has a 120-second suite deadline. [Router fixture follow-up](../artifacts/verification.json)

The next full Eval ran after ARM64 guest shutdown. It passed 12 of 13 checks with no suite timeouts and verified all eight artifacts. The Chromium flow timed out waiting for the synthetic Radio panel after leaving historical playback. The release gate remains open. [Full Eval receipt](../artifacts/verification.json)

A focused Chromium regression held a historical observations request in flight, then selected Radio and returned to live playback. The previous dashboard did not show Radio within the check budget. The updated dashboard canceled that request and rendered the synthetic spectrum without a connection error. The regression is part of the browser-enabled workstation suite.

The next full Eval again passed 12 of 13 checks and verified all eight artifacts. The browser focus test referenced a dashboard variable removed by the cancellation fix. The revised test waits for the refreshed sensor label and verifies that its open details retain focus. This focused test passed. The full workstation case remains open. [Eval receipt](../artifacts/verification.json)

The isolated rerun of the workstation case reached its 420-second deadline. Eval verified eight output artifacts. The suite now optionally writes phase names and elapsed times to a private file through `OVERWATCH_CHECK_PROGRESS_FILE`. That file identifies the last phase entered if a rerun reaches the deadline.

An Intel integration run reached the return from historical playback to Radio and reported HTTP 503 while parallel dashboard reads were active. A focused Chromium fixture reproduced the missing Radio panel by returning one HTTP 503 with `Retry-After: 1` from the replay GET. The updated dashboard waited one second, retried once within its original request deadline, and rendered the replay. The focused HTTP 408 retry also passed. The overload retry requires a `Retry-After` hint and applies only to reads.

One of three Chromium startup probes timed out before the first loopback connection completed. The browser also attempted external connections despite its background-networking setting. With external DNS resolution disabled for the browser test profile, all eight startup probes loaded the dashboard and attempted only loopback connections. The next full run reached a reload whose document returned HTTP 200 while eight script requests returned HTTP 503. The dashboard now serves its scripts through one same-origin request. A direct HTTP check verified source inclusion, content type, security headers and JavaScript syntax. On Intel macOS, the complete integration test at `1cf59fe` passed in 117.15 seconds, including Radio, PackWrite, layout restoration, mobile reflow and locking. The local run disabled Chromium crash reporting to accommodate limited disk space. [Phased workstation evidence](../artifacts/workstation-phased-eval.json)

The macOS Chromium test now places its singleton socket on the same volume as the test profile. With only `TMPDIR` set, Chromium failed to create the socket directory on a nearly full host. Two probes using `MAC_CHROMIUM_TMPDIR` opened DevTools with the socket on the dedicated RAM volume. The full workstation Eval at `808ec76` passed all 13 checks in 302.25 seconds, including Chromium in 117.053 seconds. The separate manifest check verified all eight artifacts. [Chromium's macOS temporary directory implementation](https://chromium.googlesource.com/chromium/src/+/689912289c/base/files/file_util_mac.mm) · [Phased workstation evidence](../artifacts/workstation-phased-eval.json)

The workstation Eval at `7f4e818` passed all 14 checks in 304.062 seconds and verified eight manifest artifacts. The added demonstration check verified private state and key isolation, synthetic measurements, playback and evidence, topology, sensor enrollment, alert resolution, completed workflows, and module controls. Chromium opened the labeled demo, rendered the waterfall and showed the fixture sensor awaiting first contact. [Demonstration qualification](../artifacts/workstation-phased-eval.json)

The later Intel workstation Eval at `b202803` passed 13 of 14 checks and verified all eight manifest artifacts. The full Chromium flow timed out waiting for the empty observation status of an enrolled sensor that had never connected. The earlier Chromium download flow passed with the new observation-bearing bundle. The test now waits through the bounded request deadline and records the panel status when the wait fails. The focused retry at `b701030` passed the end-to-end case in 212.659 seconds and verified all eight artifacts from that retry. [Current source qualification](../artifacts/workstation-phased-eval.json)

The full Intel Eval at `72f7cab` passed all 14 checks in 521.012 seconds and verified all eight manifest artifacts. It included Chromium, persistent event delivery, the isolated demo, and portable evidence replay for the baseline, threshold, sensor contact and gateway fixtures. [Portable replay qualification](../artifacts/workstation-phased-eval.json)

The Intel Eval at `9b51198` passed 6 of 14 checks. Eight reached their execution deadlines, including the full workstation case during Chromium report downloads. The native soak and periods of high host load overlapped this run. Eval marked it inconclusive and all eight artifact hashes verified. [Current Intel Eval receipt](../artifacts/workstation-phased-eval.json)

The post-reboot Intel Eval at `4c74330` passed all 14 checks in 328.482 seconds, with zero execution timeouts. The Chromium-enabled end-to-end case completed in 122.118 seconds. The isolated demonstration and persistent event delivery passed, and all eight manifest hashes verified. The native endurance trial continued independently. [Post-reboot Intel Eval receipt](../artifacts/workstation-phased-eval.json)

The Intel Eval at `67a4755` passed all 14 workstation checks in 398.883 seconds, including Chromium and required persistent event delivery. The separate intelligence suite passed all five checks in 39.473 seconds. Both eight-artifact manifests verified again after copying the evidence to persistent storage. The release Spec also passed validation. [Workstation Eval receipt](../artifacts/workstation-phased-eval.json) · [Intelligence Eval receipt](../artifacts/intelligence-evaluation.json)

The Intel qualification at `295b2cb` passed all 14 workstation checks in 388.980 seconds and all five intelligence checks in 27.896 seconds. The workstation run included the complete Chromium flow and required persistent event delivery. Both SHA-256 manifests verified all eight artifacts in persistent storage. [Workstation Eval receipt](../artifacts/workstation-phased-eval.json) · [Intelligence Eval receipt](../artifacts/intelligence-evaluation.json)

The Intel qualification at `af83fc6` passed all 14 workstation checks in 333.352 seconds and all five intelligence checks in 28.688 seconds. The workstation run included the complete Chromium flow and required persistent event delivery with cursor resumption. The release Spec validated, and both SHA-256 manifests verified their eight artifacts. The separate 48-hour native soak continued on its pinned source. [Workstation Eval receipt](../artifacts/workstation-phased-eval.json) · [Intelligence Eval receipt](../artifacts/intelligence-evaluation.json)

The Intel source checkout at `43c0727` passed the full workstation integration test with Chromium in 110.38 seconds. The test exercised manual and saved report downloads and the authenticated dashboard flow. The separate event test required persistent delivery, verified cursor resumption and passed in 13.31 seconds. [Current integration and event receipt](../artifacts/workstation-phased-eval.json)

The Intel release gates at `4c64ebd` passed all 14 workstation checks in 298.944 seconds and all five intelligence checks in 21.859 seconds. The workstation gate ran the complete Chromium flow, the scoped router TLS and report fixture, and required persistent event delivery. Each Eval SHA-256 manifest verified eight artifacts. [Workstation Eval](../artifacts/workstation-phased-eval.json) · [Intelligence Eval](../artifacts/intelligence-evaluation.json)

The Intel release gates at `b2bc1c1` passed all 14 workstation checks in 302.659 seconds and all five intelligence checks in 25.411 seconds. The workstation run included Chromium and required persistent event delivery. The release Spec validated, and all eight artifacts in each SHA-256 manifest verified after copying to persistent storage. [Workstation Eval](../artifacts/workstation-phased-eval.json) · [Intelligence Eval](../artifacts/intelligence-evaluation.json)

The Intel source at `18b305e` passed 16 workstation Eval checks in 430.787 seconds and five intelligence Eval checks in 26.173 seconds. The workstation gate required persistent event delivery and exercised the full Chromium flow. Eight files in each SHA-256 manifest verified again after copying the evidence to persistent storage. The native probe observed a 5 GHz Wi-Fi link and Bluetooth discovery callbacks and found zero known SDR USB receiver IDs. [Workstation Eval receipt](../artifacts/workstation-phased-eval.json) · [Intelligence Eval receipt](../artifacts/intelligence-evaluation.json)

| Area | Preview result | Outstanding production evidence |
|---|---|---|
| Core, storage and CLI | Local and synthetic suites pass | Extended retention, corruption, multi-day soak, resource and upgrade coverage |
| Wireless collection | Associated link metrics and Bluetooth callback count measured | Environmental scans, AP history keyed by authorized identity, live per-device availability and RF receiver |
| Network | Live interface health, scoped cache, read-only router snapshots and topology inspection | Live managed router qualification, stronger reachability and device availability |
| Intelligence | Approved baselines, dependency-aware evidence, grouped alerts and competing hypotheses | Real-world detector and dependency correlation calibration |
| Command center | Chromium passed in the full Intel workstation Eval, and installed Intel WebKit passed authenticated streaming | Assistive-technology review and additional distribution targets |
| Advanced modules | Authenticated sensor intake, scheduled workflows, local AI and Citadel exchange | Multi-host qualification, external provider policy and broader workflow coverage |

The current code is suitable for private workstation evaluation. The release candidate criteria in the original implementation directive remain open.

## Historical intelligence checkpoint

### Dedicated intelligence evaluation

Run the deterministic intelligence suite from the Overwatch repository with Kujo 1.10.0 and Python 3 available.

```sh
kujo run --isolated-imports ../eval/main.kujo -- run tests/intelligence-eval.json --output-dir .build/intelligence-eval --artifact-checksums --json
kujo run --isolated-imports ../eval/main.kujo -- verify-manifest --output-dir .build/intelligence-eval --json
```

The labeled fixture uses eight synthetic Wi-Fi series. Three represent anomalies, three are within the baseline, and two require no decision because history or measurement quality is insufficient. False-positive and false-negative rates use only the classifiable cases. The run compares two independent replays, including the digests and recomputed statistics. Separate checks cover baseline policy stability, competing explanations, contradictory and expired evidence, alert grouping, and the cost of a 4,000-reading workload. Benchmark timings describe the host and workload. They are measured without a wall-time performance target.

The fixture exercises one measurement family around engineered boundaries. It provides no estimate of field accuracy or statistical confidence calibration. It contains no authorized field captures or model inference. The local provider policy fixture runs separately with `python3 tests/local_ai.py`. See the [intelligence evaluation receipt](../artifacts/intelligence-evaluation.json).

All five dedicated intelligence checks passed at `8916e94` on the Intel development Mac, and the manifest verified eight artifacts. The 4,000-reading synthetic workload measured 187.57 readings per second and a mean of 6.09 ms across 100 bounded history queries while the separate native soak was running. [Current intelligence evaluation receipt](../artifacts/intelligence-evaluation.json)

An additional read-only check evaluates a private capture of six to 64 good RSSI readings from one authorized workstation association. Collect into fresh state with Wi-Fi in aggregate-only mode, full intelligence, the default baseline, and all other collectors disabled. The check rejects captures with other series or configured rules. Supply the absolute path to the capture database from the repository root.

```sh
kujo run --untrusted --allow-clock --allow-env-read --allow-fs-read --allow-database tests/intelligence_capture.kujo -- /absolute/path/to/overwatch.sqlite
```

Eight live signal readings collected over 121 seconds gave five cases with insufficient history and three within the baseline. All 64 aggregate observations in the capture passed digest verification. Repeating the read-only check produced identical results. The short unlabelled capture tests acquisition and decision consistency. The receipt contains aggregate counts, and the raw readings stay in private state. [Authorized capture results](../artifacts/intelligence-evaluation.json)

The installed Intel package at `20f3132` captured 12 usable signal readings over 180 seconds in separate aggregate-only state. It verified the digests of all 95 retained Wi-Fi observations. Repeated read-only evaluation produced identical results and left the database file unchanged. Five decisions abstained for insufficient history, and the remaining seven were within the baseline. The raw capture stays in private state. [Packaged authorized capture results](../artifacts/intelligence-evaluation.json)

Schema 3 verification exercised legacy disposition migration, current and historical review transcripts, sequence-bounded history, same-source evidence links, detector reproduction, expired evidence, and detection of changed stored score inputs. The Chromium flow saved an analyst note, reproduced a finding, and confirmed that replay hides controls and reviews added after the cutoff. The native test again observed Wi-Fi, Bluetooth and host network metrics. No compatible RTL USB candidate was detected.

The [historical intelligence receipt](../artifacts/historical-intelligence.json) records the repeated synthetic microbenchmark. This run observed 441.27 ingested rows/s and 5.499 ms averaged over 100 bounded history queries. The initial workstation and schema 3 benchmarks ran separately on the same host. These runs do not isolate the cause of their performance difference.

## Reporting and workflow checkpoint

Schema 4 tests exercised all 12 report types, report window boundaries, previous-window comparison, detector reproduction in report evidence, HTML and CSV escaping, and detection of tampered bundles. Two concurrent workers competed for one eligible job and produced a single completed run. A supervised collector marked an expired verification claim interrupted and completed the newly due job. Restore preserved schema 3 finding reviews and rejected an altered stored report.

The reported 15.03-second wall time covers the complete local integration suite with the Chromium workflow. See the [reporting and workflows receipt](../artifacts/reporting-workflows.json).

## Distributed sensor checkpoint

The schema 5 receiver and macOS agent passed qualification over local TLS. Tests used temporary credentials, an isolated trust root and a native interface measurement. They verified TLS 1.3 enforcement, certificate pin rejection before sending credentials, credential rotation and revocation, subject and module scope enforcement, clock rejection, retry deduplication, ordering and atomic batch rollback. An offline agent persisted a native sample in its outbox; a new invocation delivered it and cleared the acknowledged batch. The Chromium integration verified the enrolled-sensor status panel.

The native-inclusive sensor suite ran in 3.64 seconds on the development Mac. Check the [distributed sensor receipt](../artifacts/distributed-sensors.json) for the measured suite and Eval result. Qualification covers loopback and the Intel macOS host. Physically separate hosts and additional sensor platforms remain open.

The sensor dashboard regression fixture temporarily hides the panel while the native disclosure event is pending. The previous implementation left the opened row blank. The current implementation loads the authenticated empty state and also preserves keyboard focus through metadata refresh. The sensor roster remained available during a separate history request failure. [Sensor dashboard inspection receipt](../artifacts/sensor-dashboard-inspection.json)

The browser gate also exercises a six-second `Retry-After` response when opening an enrolled sensor with no retained observations. The previous test stopped while the dashboard still displayed its loading state. The updated test waits through the dashboard’s eight-second read budget and checks that precisely one retry loads the empty state. The earlier intermittent timeouts have no confirmed cause. [Sensor dashboard inspection receipt](../artifacts/sensor-dashboard-inspection.json)

## Storage maintenance checkpoint

Schema 6 tests exercised local backup claim rules, private publication, receipt verification, rotation, age-based cleanup and stale staging cleanup. A quota failure preserved existing snapshots. Restore rejected altered snapshots and existing destination state. Scheduled compaction reclaimed pages while preserving all fixture observations. Migration preserved the job-run sequence high-water mark.

Retention verification aged synthetic measurements in isolated state, checked that both archive tiers received the expiring data once, and confirmed source isolation and explicit tier removal. The dashboard and API checked the archived-measurement view and its empty state. The dedicated maintenance suite took 4.51 seconds on the development Mac. See the [storage maintenance receipt](../artifacts/storage-maintenance.json).

## macOS desktop distribution checkpoint

The Intel macOS test built and verified ad-hoc signatures for the app, bundled Kujo executable, and native adapter. The installer copied the bundle into an isolated Applications directory and preserved the previous copy on upgrade. The installed CLI used the packaged runtime with system-only PATH. The native WebKit smoke test opened an authenticated 36-observation synthetic replay and a fresh private workstation. It also rejected a state directory with public permissions and confirmed service shutdown left no collector control directory.

Installation and launch qualification took 13.42 seconds. The compressed local archive was compared against the verified bundle file by file, including executable permissions, before the expanded copy was removed. The [macOS desktop receipt](../artifacts/macos-desktop.json) records the result and archive hash. Developer ID signing, notarization, Apple Silicon, and Finder-launched hardware prompts remain unqualified.

## Router integration checkpoint

Schema 7 qualification used an isolated HTTPS fixture for the documented OPNsense gateway and ARP endpoints. The suite checked private credentials, certificate trust, redirect rejection, request throttling, disabling a poll in flight, IPv4 scope filtering, per-source analysis and reporting, event history, and snapshot integrity during restore. Chromium also exercised the authenticated router panel.

The router suite took 2.96 seconds. The [router integration receipt](../artifacts/router-integration.json) records the result. Live OPNsense firmware and the remaining router families still require qualification.

## Environmental baseline checkpoint

Schema 8 checks exercised operator approval, stale-version rejection, UTC time grouping, source and sensor isolation, fixed frozen membership, reset, and maturity recovery. When frozen inputs expired, the detector reported insufficient data and finding reproduction reported unavailable evidence. Reproduction rejected a substituted policy version. A schema 7 backup upgraded with its legacy findings still reproducible.

Chromium exercised approval and historical read-only comparison. The integration suite took 16.53 seconds. The 4,000-row synthetic benchmark measured 679.16 ingested rows per second and 2.669 ms per bounded history query. These measurements do not calibrate the detector in a live environment. See the [baseline qualification receipt](../artifacts/environmental-baselines.json).

## Dependency correlation and hypotheses checkpoint

Schema 9 fixtures exercised explicit same-scope dependencies, cycle rejection, the configured lookback, chronological pairs, compatible degradation, upstream alert grouping, and a zero-loss sample that preserved a downstream alert as a separate issue. A change to the policy or dependency left prior correlations intact. Tests also verified evidence scope, stale revision rejection, missing retained observations, historical revisions, and a schema 8 upgrade.

The authenticated Chromium flow opened linked evidence and created an analyst hypothesis that was hidden before its creation time in playback. The integration suite took 15.55 seconds. The [correlation and hypotheses receipt](../artifacts/event-correlation.json) records the result. Live dependency and detector calibration remain unverified.

The subsequent registry correlation fixture used observation subjects that differ from asset IDs. Historical review returned three digest-verified matches after explicit evidence linking. The tests exercised direct upstream, shared upstream, and same-asset matches, earlier cutoffs, cross-scope exclusion, tampering, and revocation. The installed Intel CLI and authenticated API agreed, and Chromium opened and verified an associated observation. The detector evidence remained byte-identical in classification and replay. [Verified registry correlation receipt](../artifacts/verified-registry-correlation.json)

## Network topology checkpoint

Schema 10 migration captured the existing registry as the first dependency checkpoint. Tests verified same-scope graph projection, dependency removal and historical playback, registered equipment and enrolled-sensor presentation, and rejection of router snapshots with invalid integrity or out-of-scope addresses. The HTTPS fixture exercised projection from the actual adapter output.

Chromium drew the connectors, activated a gateway from the keyboard, opened its confirmed dependency, and selected a prior router snapshot before inspecting an inferred link. The integration suite took 26.92 seconds. A current Intel macOS build passed installation and embedded WebKit smoke tests in 35.36 seconds. See the [topology qualification receipt](../artifacts/network-topology.json).

## Associated Wi-Fi diagnostics checkpoint

A focused Chromium run loaded the authenticated Wi-Fi panel and displayed the two expected primary centers in authorized access-point replay. A separate 340-pixel fixture exercised overlapping, touching and separated intervals, separate band axes, and omission when frequency metadata was unavailable.

The Intel macOS workstation provided all eight bounded adapter metrics on a 5 GHz association. The local collector persisted the poll at one timestamp, and the read API derived same-poll SNR. Fixtures checked invalid-batch rollback, legacy readings without band metadata, frequency mapping, configuration change evidence, historical comparison and source isolation. The sensor and summary exchange contracts still accept their original data.

Chromium exercised the diagnostic panel, filter and accessible signal indicator using legacy replay. The integration suite took 16.73 seconds and the live adapter suite took 6.38 seconds. See the [Wi-Fi qualification receipt](../artifacts/wifi-diagnostics.json). Live 2.4 and 6 GHz measurements, access point attribution and airtime measurements remain unqualified.

## Registered Bluetooth equipment checkpoint

Schema 11 migration preserved the existing workstation observations. Fixtures exercised a validated match, RSSI and advertised connectability, non-detection, rejection of unknown equipment, in-flight revocation, and redaction from the API, timeline and summary exchange. Chromium exercised the authenticated registry view and adapter health. The integration suite took 14.90 seconds.

The Intel macOS adapter measured aggregate advertisement activity and a non-detection for a supplied fixture UUID in 6.43 seconds. A live positive match and paired-device diagnostics remain unqualified. See the [Bluetooth qualification receipt](../artifacts/bluetooth-equipment.json).

The detection-history fixture counted recorded matches and non-matches, skipped repeated outcomes as changes, and applied the playback cutoff. Chromium opened the changed scan’s original evidence and the API tests verified both neighboring digests. An Intel macOS native probe returned ready with aggregate advertisement measurements. [Detection history receipt](../artifacts/bluetooth-equipment.json)

The Intel macOS CoreBluetooth lookup returned `peripheral-not-known` for an explicitly registered fixture identifier through the source CLI, authenticated dashboard and packaged CLI. Scope tests rejected anonymous, historical, synthetic and revoked lookups. Aggregate-only mode paused equipment checks. State projection fixtures covered a reported connection, and a positive connection from real equipment remains unverified. [Connection state receipt](../artifacts/bluetooth-equipment.json)

## Citadel file exchange checkpoint

The independent Python signer checked the digest and HMAC for all seven payload kinds. Fixtures exercised redaction, stable keyed references, source and cutoff selection, private key file permissions, invalid fields, recomputed digests without a valid MAC, duplicate JSON keys, and validation without a state directory. The exchange suite took 5.50 seconds. The [qualification receipt](../artifacts/citadel-exchange.json) records the Eval result.

## Authenticated event feed checkpoint

Schema 12 fixtures verified authentication, origin and cursor validation, uncommitted changes staying invisible, source isolation, ordered pagination without duplicates, stale-cursor reset, the retention cap, and HTTP 429 with a retry hint. Chromium observed an independently committed CLI change through the live feed. The feed suite took 1.07 seconds and the full Chromium integration suite took 21.91 seconds.

The 4,000-row synthetic benchmark measured 587.69 ingested rows per second and 2.796 ms per bounded history query. The feed sends complete bounded SSE pages through Kujo 1.10.0. Persistent application-generated response bodies remain a runtime follow-up. See the [event feed qualification receipt](../artifacts/event-feed.json).

## Opt-in local AI checkpoint

The loopback fixture verified offline preview, exact approval, rejection before inference when the payload changes, installed model discovery, remote-alias exclusion, redirect rejection, timeout and Ctrl+C transport cancellation. It also rejected unapproved evidence references and tool calls. This isolated suite took 7.20 seconds.

An installed Qwen2.5-Coder model on Ollama 0.40.17 returned one structured statement with a matching retained synthetic observation. The complete approved CLI request took 12.68 seconds. The result qualifies one model on this Intel macOS workstation. External providers remain disabled. See the [qualification receipt](../artifacts/local-ai.json).

The configurable budget checks preserved the default payload bytes and approval digest, rejected budget changes before provider access, and rejected exhausted or over-budget responses. The installed Qwen2.5-Coder model ran with a 2,048-token context and a 256-token output limit. It reported 218 prompt tokens and 67 output tokens for one validated statement about synthetic evidence. [Local AI budget receipt](../artifacts/local-ai.json)

The offline external AI fixtures checked exact payload and destination review, synthetic and local aggregate policies, redaction, approval mismatch handling, and idempotent audit recording. Both commands completed with network and process execution permissions disabled. [External AI review receipt](../artifacts/local-ai.json)

External AI execution fixtures checked the default-off gate, credential permissions, one dispatch per approval under concurrent attempts, and rejection of invalid or unavailable responses. A local HTTP fixture received the exact reviewed payload and fixture bearer header from curl over standard input. The source and installed-package AI fixtures passed with Kujo 1.10.0 on a Debian 12 x86-64 guest. Each test namespace exposed only loopback and had no IPv4 or IPv6 routes. The archive also passed manifest, install, upgrade, rollback, authenticated replay, and native Network and resource checks. Live OpenAI execution remains unqualified. [External AI execution receipt](../artifacts/local-ai.json)

## Radio replay and receiver probe checkpoint

The validated fixture remained labeled synthetic through the authenticated API, CLI, canvases and PNG download. Chromium exercised frequency cropping, pan, intensity controls, noise-floor and occupancy reference values, historical bounds, playback, PNG encoding and narrow-screen layout. The full integration run took 29.70 seconds.

The native Intel probe found zero recognized RTL-SDR or Airspy USB candidates. This run qualifies candidate enumeration and the synthetic analyzer. Live receiver sampling and calibration remain open. The rebuilt Intel macOS archive matched the verified installed bundle by file, mode and code seal. See the [radio replay receipt](../artifacts/radio-replay.json).

## Alert lifecycle checkpoint

Schema 13 fixtures tested exact-series threshold selection, high and low boundaries, hysteresis, stale samples, replay of a disabled rule, and report generation. They also tested severity filtering, maintenance, resolution cooldown, group escalation, source-scoped actions, and migration of schema 12 alerts into a bounded decision history. The Chromium flow displayed current alert history and checked that later alert decisions were absent from historical playback.

All eight Eval checks passed, including the Chromium integration in 32.149 seconds. Sequential 4,000-row synthetic runs measured 425 observations/s on the parent and 437 observations/s on the implementation with no rules configured. Mean bounded history queries took 3.71 ms and 3.65 ms respectively. These are two same-host runs. See the [alert qualification receipt](../artifacts/alert-controls.json).

The alert filter fixture inserted 250 newer advisory entries so an older high-priority alert and escalation fell outside their unfiltered pages. The filtered queries returned both older matches and honored the source, module, alert state, decision and playback cutoff. The installed Intel package served both authenticated filter endpoints. [Alert filter receipt](../artifacts/alert-filters.json)

## Availability alerts checkpoint

Schema 14 evaluation exercised consecutive Bluetooth non-detections and recovery in an authorized fixture, sensor absence and authenticated contact recovery over TLS, and gateway degradation, unknown states and recovery through the HTTPS router fixture. Chromium inspected a source-scoped sensor availability finding and its supporting sample. The integration also verified that a schema 13 database kept its existing alert history after migration.

All eight Eval checks passed. The native sensor test included the Intel workstation adapter and took 5.42 seconds. The ad-hoc-signed Intel desktop package passed installation and WebKit checks in 12.82 seconds. The local archive was extracted, its code seal verified, and all 58 files were compared against the signed bundle. Physical Bluetooth availability and live managed gateway alerting still require field verification. See the [availability qualification receipt](../artifacts/availability-alerts.json).

## Authorized asset registry checkpoint

Schema 15 tests exercised expanded asset categories, scoped sensor associations, concurrent revision protection, verified observation links, rejection of synthetic identity evidence and duplicate active digests, corrections and revocation. Playback kept earlier profiles, links and topology while current revocation retired dependencies. A schema 14 fixture preserved its original registration in history, and raw observation expiry preserved the link record with unavailable evidence.

All eight Eval checks passed, including the authenticated Chromium flow that inspected and corrected a profile. The Intel desktop installation and WebKit suite took 12.62 seconds. The extracted archive passed code signature verification, matched the signed bundle in 59 files, and ran the registry CLI using the bundled runtime. See the [registry qualification receipt](../artifacts/asset-registry.json).

## Authorized Wi-Fi access point checkpoint

Schema 16 fixtures tested exact owner-registered bindings, isolated histories for two access points reporting the same network name, configuration changes, retry deduplication, revocation during collection, and expiry with raw evidence. Chromium inspected the signal history and compared both access points through the authenticated dashboard. All eight Eval checks passed.

Three live Intel adapter probes collected eight general associated-link metrics and returned `identifier-unavailable`. The probes establish that generic sampling continues under this condition. Positive live attribution remains unqualified. The Intel desktop installation and WebKit suite took 13.39 seconds. The extracted archive matched the signed bundle in 61 files and registered a fixture access point through the bundled CLI. See the [access point qualification receipt](../artifacts/wifi-access-points.json).

The shared-name fixture matched the latest eligible polls for two authorized bindings and linked the original signal readings. It excluded different capitalization, missing names, stale names, post-cutoff ingestion and revoked peers. Chromium opened the peer signal evidence and cleared the match after unbinding. A separate native Intel sample reported eight associated-link metrics on 5 GHz. [Shared-name evidence receipt](../artifacts/wifi-access-points.json)

## Wi-Fi quality and channel advice checkpoint

Fixtures verified score clipping and evidence coverage, abstention when either channel lacks three pairs, and comparison within the same owned binding, band and 20 MHz width. Workstation health tests verified that only observed association signal interruptions contribute to the event count. Chromium displayed the score and a prior-channel validation candidate for an owned fixture. All eight Eval checks passed.

Three native 5 GHz workstation polls scored 100/100 with all three signal and noise pairs available. That short run measured link quality under the documented heuristic. Live owned access point advice and airtime remain unqualified. The Intel installation and WebKit suite took 11.52 seconds. The extracted archive matched the signed bundle in 62 files and returned the quality fields through its bundled CLI. See the [Wi-Fi link quality receipt](../artifacts/wifi-link-quality.json).

The repeated-interruption fixture included a 900-second group, excluded one spanning 901 seconds, and broke the comparison on interface changes and adapter failures. Chromium updated the association history after a new audit event with no new measurement and displayed all three retained timestamps. [Repeated interruption receipt](../artifacts/wifi-link-quality.json)

## Command center layout checkpoint

Schema 17 tests verified authenticated preferences, six built-in presets, layout validation and stale-write rejection. Chromium moved a panel by keyboard, changed its width and expansion, saved compact density and reduced motion, and restored the settings on reload. Navigation revealed a hidden panel for the visit, and the mobile viewport showed no horizontal overflow. All eight Eval checks passed.

The Intel installation and WebKit suite took 19.52 seconds. The extracted archive matched the signed bundle in 64 files. Its bundled dashboard read the same named layout after restarting on a new loopback port and after recovering the database from backup. See the [dashboard layout qualification receipt](../artifacts/dashboard-layouts.json).

## Operational diagnostics checkpoint

Schema 18 checks covered source-scoped ingress rates, resource counter deltas, missing and stale measurements, and migration from schema 17. Chromium displayed the diagnostics and active event-feed status, and removed the live rate during synthetic replay. All eight Eval checks passed. A supervised native sensor delivered its first two readings 17 seconds apart and shut down cleanly.

The first short soaks measured the collector's two-millisecond polling delay. Kujo's sleep function takes milliseconds. The collector and sensor-agent polling delays now use 2,000 milliseconds.

| Workload | Collector CPU before | Collector CPU after | Native observations after |
| --- | ---: | ---: | ---: |
| Idle collection | 21.16% of one core | 0.06% of one core | 0 |
| Network collection at 15-second intervals | 23.85% of one core | 0.10% of one core | 5 |

Each soak lasted about 71 seconds, including shutdown. The reported CPU percentages use one interval of about 60 seconds per run. The active runs both accepted four retained rows in the last minute. The figures apply to the collector process on the development Mac. Longer runs, more modules, and other platforms require separate measurements.

The Intel installation and WebKit suite took 21.89 seconds. The extracted archive matched the signed bundle in 67 files. Its bundled native probe and diagnostics CLI passed. See the [operational diagnostics receipt](../artifacts/operational-diagnostics.json).

## Supervised recovery and health history checkpoint

Schema 19 checks verified bounded retention, minute-level coalescing, severity filters, authenticated log access, and fixed recovery guidance. Chromium opened health history and changed its severity filter. The recovery fixture terminated only its own collector processes. The supervisor restarted the collector twice while keeping the same dashboard listener, then shut down both services after the next crash. An invalid retention setting recorded a configuration error and ended the supervised run.

All nine Eval checks passed, including the 12.512-second recovery test. The Intel installation and WebKit suite took 18.40 seconds. The extracted archive passed signature verification, matched the signed bundle in 68 files, and returned redacted structured events through its bundled CLI. See the [supervised recovery receipt](../artifacts/operational-recovery.json).

## Mixed native workload

The ten-minute check runs authorized associated Wi-Fi, aggregate Bluetooth and host network sampling every 15 seconds. A native sensor agent sends interface observations to a separate process over loopback TLS, also every 15 seconds. Every five seconds a client requests the module list, diagnostics, two observation pages, a finding page and a resumable event page. Report, verification and backup schedules run alongside collection. The test uses a fresh private database with a 4,096-page cap. It verifies every retained observation, restores a backup into fresh state, and compares restored observation coverage by source and module.

These comparison targets apply to the development Intel Mac, a fresh database and the specified local workload. The latency target time includes loopback HTTP and response decoding. Rendering, energy use, and sustained concurrency with multiple browser clients are separate measurements.

| Metric | Development target |
|---|---:|
| [Idle workstation CPU and memory](#idle-workstation-checkpoint) | ≤1% of one core across supervised processes, ≤0.5% for the collector, and ≤64 MiB combined RSS |
| Mean collector CPU and peak sampled RSS under mixed load | ≤2% of one core and ≤64 MiB |
| Authenticated dashboard API readiness | ≤2 s |
| Mixed loopback requests per-route P95 | ≤100 ms |
| Synthetic 4,000-row ingest throughput | ≥400 observations/s |
| Mean bounded history query in the synthetic benchmark | ≤10 ms |
| Main SQLite file through shutdown within the mixed load test budget | ≤16 MiB |
| Mixed workload completion | ≥600 seconds, successful authenticated requests and scheduled jobs, and a verified restore |

The table sets comparison targets for repeating qualification. Collector measurements exclude the dashboard, sensor, adapter subprocesses and operating system frameworks. File sizes are observed at five-second intervals and are reported separately for the SQLite file and WAL. A ten-minute run cannot establish multi-day stability or retention growth.

The mixed run completed 600.005 seconds with 720 successful authenticated requests and no recorded warnings or errors. It retained 304 Wi-Fi measurements, 39 aggregate Bluetooth samples, 38 local network samples and 38 network samples from the TLS sensor. Two reports, two verifications and one scheduled backup completed. All 419 observations passed verification after restoring a separate final backup.

| Metric | Observed |
|---|---:|
| Authenticated dashboard startup | 450.791 ms |
| Loopback P95 range across six routes | 9.278–19.052 ms |
| Mean and peak collector CPU over nine intervals | 0.303% and 0.440% of one core |
| Peak sampled collector RSS | 17.30 MiB |
| SQLite file before startup and after shutdown | 360,448 and 638,976 bytes |
| Peak sampled WAL | 4,161,232 bytes |
| Final probes and supervised stop | 7.25 s |
| Synthetic ingestion throughput | 710.55 observations/s |
| Synthetic mean bounded history query | 1.970 ms |

The [mixed workload receipt](../artifacts/mixed-soak.json) records each route, the archive verification and the separate synthetic benchmark. All nine Eval checks passed after the workload. The workload exercised aggregate Bluetooth and associated Wi-Fi without device identity. The sensor ran on the same host as the receiver.

A 300.026-second sample from the running native soak measured all six long-lived processes every five seconds. They used 16.012% of one CPU core combined and peaked at 214.55 MiB summed RSS. The dashboard used 12.422% and the collector used 2.650%. The window included one report and one verification and recorded zero warnings. The sample reused the idle benchmark's `ps` counters, with the sensor receiver and sender added to the workstation processes. Summed RSS can count shared pages more than once. Short-lived native adapters, rendering and the workload driver are outside these counts.

The older fresh-database mixed run measured the collector at 0.303% of one core. The longer-running workload and source revision differ. [Active process sample](../artifacts/mixed-soak.json)

In a separate loopback comparison, the dashboard read two private copies of the same history. The retained copy had 8,283 local and 707 sensor observations. The reduced copy kept the latest 250 of each, and both returned identical latest observation IDs and digests. With the existing ingestion-time index selected for diagnostics, mean dashboard CPU per diagnostics request fell from 33.333 to 16.250 ms on the retained copy. A fixed-cutoff SQL comparison verified equal rows and measured 8.4811 ms before and 0.3007 ms after the change.

The local findings endpoint still exceeded its 100 ms comparison target on the retained copy. Its two P95 measurements after the diagnostics fix were 267.094 and 309.941 ms. The retained page contained 250 findings and about 1.46 million evidence characters. The reduced copy returned 41 findings and about 240,000 evidence characters. These requests ran in sequential batches against the dashboard alone. [Retained-history route comparison](../artifacts/mixed-soak.json)

A follow-up used one retained snapshot with 8,643 local and 739 sensor observations. SQLite encoded the bounded findings page, and the dashboard applied its response headers in a single operation. Mean dashboard CPU fell from 245.833 to 77.583 ms per request across two 60-request batches per build. Baseline P95s were 262.020 and 290.570 ms, and candidate P95s were 101.683 and 104.691 ms. Both candidate batches were above the 100 ms target. Five query variants returned identical decoded rows and order, and five response headers matched. [Findings serialization comparison](../artifacts/mixed-soak.json)

The dashboard now refreshes a 250-finding summary and retrieves the exact finding when the operator opens Analysis or Review. A retained snapshot with 8,978 local and 768 sensor observations returned 108,985 bytes for the summary and 1,681,996 bytes for the full page. All 250 summaries matched their full rows and evidence counts. Across two 60-request batches per route, summary P95 was 86.450 and 89.366 ms, and single-finding detail P95 was 18.619 and 83.959 ms. The full page measured 120.584 and 139.606 ms and remained above target. This is a dashboard-only request comparison. [Findings summary and detail comparison](../artifacts/mixed-soak.json)

The retained refresh benchmark copied a workstation snapshot with 9,455 local and 809 sensor observations and added 59 synthetic observations through Kujo during the run. It alternated 30 dashboard refreshes per mode, issuing the six initial reads in parallel. All 360 requests succeeded and the copied database passed observation verification. With the full findings page, refresh P95 was 180.943 ms. With the current summary page, refresh P95 was 163.100 ms. In the summary mode, findings, observations and timeline exceeded the 100 ms per-route target at 162.325, 143.826 and 114.750 ms respectively. The workload used sequential refresh cycles and synthetic writes on the test copy. [Concurrent retained refresh comparison](../artifacts/mixed-soak.json)

Repeat with `python3 tests/retained_refresh.py /absolute/path/to/overwatch.sqlite` and the Kujo runtime on `PATH`. Choose a retained workstation database whose local history fills a 250-finding page. The harness opens the source read-only, benchmarks a private temporary copy and emits aggregate timings and status counts.

The retained refresh benchmark now checks the observation and finding counts on every refresh. An HTTP 200 response with a short page fails the check. On Intel macOS, each of 60 refreshes against a copy of the endurance database returned 250 observations and 162 native findings. On a separate copy seeded with synthetic threshold findings, each of 20 refreshes returned 250 observations and 250 findings. All 460 HTTP requests succeeded, and observation digest verification passed on both copies. A full page of native findings remains unmeasured on this build. [Per-refresh page-size receipt](../artifacts/retained-refresh-page-size.json)

The current Intel benchmark copied 4,827 local and 411 sensor observations from the running native soak, then added 59 synthetic observations to the private copy during the test. Each refresh returned 250 observations and 116 findings. All 360 HTTP requests succeeded, and digest verification passed for all 5,297 observations. Across 30 refreshes per mode, the six-request refresh P95 was 44.577 ms with summary findings and 49.421 ms with full findings. Use `--min-findings 75` to benchmark a retained snapshot before its findings page fills. This run measured a partial findings page. [Retained native snapshot receipt](../artifacts/mixed-soak.json)

To fill the findings page, the Intel benchmark copied 4,959 local and 422 sensor observations and generated synthetic threshold findings through Kujo on the private copy. The observations and findings routes each returned 250 rows on every measured refresh. All 300 HTTP requests succeeded, and all 6,000 observation digests verified after the concurrent writes. Across 30 refreshes per mode, five-route P95 was 37.303 ms with summary findings and 35.789 ms with full findings. Run `tests/retained_refresh.py` with `--full-synthetic-page` to repeat this profile. The live workstation's full native findings page remains to be measured on this build. [Full synthetic findings-page receipt](../artifacts/mixed-soak.json)

The timeline query now starts from findings and uses primary-key lookups for their observations. At a fixed cutoff on the same retained snapshot, the old query used 61.406–66.924 ms of SQLite process CPU and the new query, including JSON encoding, used 13.666–13.714 ms. Both returned the same 250 rows in order. Thirteen HTTP query variants across all four sources matched their decoded rows and five headers. Both mixed-load trials returned all 360 requests successfully, but host pressure rose during the second trial and latency increased across unrelated routes. The HTTP latency comparison remains inconclusive. [Timeline comparison](../artifacts/mixed-soak.json)

The dashboard now gives observations, findings and timeline separate read-only SQLite connections. An interleaved comparison on an Intel Mac used 2,772 synthetic observations and 252 findings. Across 20 refreshes per build with five concurrent reads, all 200 requests succeeded. Refresh P95 fell from 97.639 to 77.051 ms. Responses matched, and the findings and timeline reads both reflected a committed review. The candidate dashboard used 4.51 MiB more sampled RSS after the workload and 0.23 seconds more CPU across its batches. Concurrent native-load performance remains open. [Dashboard reader comparison](../artifacts/mixed-soak.json)

The observations HTTP route now encodes the bounded page in SQLite and preserves full double precision. An interleaved Intel comparison used private copies of one snapshot containing 899 local and 76 sensor observations. Both copies included the same fractional precision fixture in one row. Fifteen query variants matched decoded rows in order, status and five response headers. Across 30 six-request refreshes per build, observations P95 fell from 43.981 to 37.620 ms and refresh P95 fell from 46.686 to 40.449 ms. These copies received no writes during sampling. An active collector, a full findings page and archived-data refreshes still need a combined qualification. [Observation response comparison](../artifacts/mixed-soak.json)

The Intel mixed-history benchmark used a read-only snapshot of 2,025 native observations. On a private copy, ordinary retention archived 1,025 of them into both tiers. A separate workstation collected six new local Network observations while the benchmark ran. Each of the 40 batches issued the six dashboard reads and one alternating hourly or daily archive read in parallel. All 280 requests succeeded. Batch P95 was 35.324 ms, hourly archive P95 was 25.036 ms, and daily archive P95 was 22.433 ms. A final backup and restore verified 1,006 raw observations and matched 26 hourly and 13 daily rows exactly. The test returned 66 findings per batch. Full-page findings under concurrent collection and browser rendering latency remain open. [Native mixed-history benchmark](../artifacts/mixed-soak.json)

The current Intel archive test used a private copy of 8,087 local and 689 sensor observations from the running native soak. A CLI retention pass moved 4,776 raw observations into each archive tier. Nine native Network observations arrived during 40 refreshes. All 280 requests passed. Refresh P95 alongside the archive read was 36.409 ms. Hourly and daily archive P95 were 25.247 ms and 23.469 ms. A backup restored all 4,009 retained observation digests and matched all 52 aggregate rows exactly. The observed findings pages contained 36 entries. [Current native archive and restore receipt](../artifacts/mixed-soak.json)

Chromium measured unlock, daily archive expansion and hourly archive selection on private copies of the same native history with ongoing Network collection. The live view rendered 250 observations and 70 findings, with 12 daily and 24 hourly archive rows. At eight HTTP workers, 18 sampled requests received HTTP 503 and retried. At 12 workers, none did. In the comparison, unlock P95 fell from 1,091.2 to 106.0 ms and daily archive P95 from 1,087.5 to 120.0 ms. Retesting the new launcher default with no override yielded 150.4 ms for unlock and 165.8 ms for the daily archive, with zero sampled HTTP 503 responses. Each action has 12 samples per run. Timing began at the interaction on an already loaded page and ended after the expected DOM appeared and the browser had a frame opportunity. Full-finding-page and Windows qualification for this change remain open. [Native browser rendering benchmark](../artifacts/mixed-soak.json)

The source switch now stops the previous event feed and waits for the selected view to render before connecting its feed. Chromium tested 12 switches per build to a synthetic page with 250 observations and 250 threshold findings. Both builds used private copies of one snapshot with live native Network collection. Source-switch P95 fell from 1,206.4 to 266.4 ms, while the median rose from 217.4 to 244.0 ms. Two baseline timeline requests returned HTTP 503 and retried. The revised run recorded zero sampled HTTP 503 responses. Both archive tiers rendered and all 3,129 retained observations verified. The native subset held 91 retained findings. [Full synthetic findings benchmark](../artifacts/mixed-soak.json)

Run the same workload for up to 48 hours on the development Mac with `python3 tests/mixed_soak.py --seconds 172800 --progress-file .build/mixed-48h.jsonl`. Use a new progress path for each run. The harness writes one private JSON record per minute with observed SQLite size, work-volume free bytes, observation freshness, completed workflows, archive counts and warning codes. The final result checks the full observation span across retention passes and restores a new backup. Runs longer than one day use an 8,000-sequence detail limit and a one-day raw retention window to exercise rollups. They stop if sampled free disk space drops below 128 MiB. If a child exits unexpectedly, the harness reports its role, exit status and up to the last 4 KiB of its output. The log tail is drained into memory and remains available when a temporary log file cannot be created. The macOS and Linux sensor supervisor writes a redacted event with the underlying status as `exit_status`. A failed dashboard probe records its route, HTTP status when available, request duration, and scheduling lag before the workload stops. The loopback fixture uses its own ports and state. [Sensor exit diagnostics verification](../artifacts/sensor-exit-diagnostics.json)

The final restore check compares each hourly and daily archive row against the source, including sample count, value sum, low and high, time range and finding count. Runs longer than one day require rows in both tiers. The maintenance fixture exercises a real backup and restore after retention, then confirms that changing one daily aggregate fails the comparison.

An extended run reached a healthy checkpoint at 90 minutes before the sensor agent exited with status 1 and no captured output. Free disk space fell below the harness reserve around the same time. The cause remains undetermined. The replacement uses an isolated APFS RAM volume to measure workload endurance independently of host disk pressure. [Interrupted soak receipt](../artifacts/mixed-soak-sensor-exit.json)

The RAM-backed extended run completed its 80-minute checkpoint before an authenticated dashboard request returned HTTP 408. A later schema 38 run hit a socket connection timeout after its two-minute checkpoint. The originating failure and the relationship between those observations remain open. The instrumented 90-second workload subsequently completed 108 requests and restored 76 verified observations. [Dashboard timeout evidence](../artifacts/mixed-soak-dashboard-timeout.json)

The next 48-hour trial passed its 27-minute checkpoint with fresh observations from all four sources and no operational warnings. It then stopped when the authenticated diagnostics request returned HTTP 408. The test did not produce a completed workload report. The source revision predates the request timing instrumentation, so this incident did not establish the timing or cause of the timeout. The probe records the HTTP status and declared response length with the timing. In the pinned Kujo runtime, the request-header parser emits an empty HTTP 408 response, while the body reader emits a text response. The probe records no response body.

The instrumented 48-hour retry reached its one-hour checkpoint without a recorded dashboard probe error. It recorded one Bluetooth initialization timeout and a Wi-Fi adapter timeout 15 seconds later. Four observation sources were still fresh within 15 seconds at the one-hour checkpoint. The run continued for stability evidence after failing the zero-warning requirement. Bluetooth returned to ready in 28 seconds and Wi-Fi in 14 seconds. The resource sample covering both warnings reported 88.22% host CPU and a 9.138-second maximum Wi-Fi poll. The poll time includes the database work before and after the adapter process. The two timeouts’ relationship is undetermined. [First-hour receipt](../artifacts/instrumented-endurance-first-hour.json)

The same retry stopped at 69 minutes 51 seconds when the client waited 5.363 seconds without receiving the diagnostics response status line. It received no HTTP status. The sensor agent and workstation supervisor also exceeded their cleanup waits. The run exited with status 1 before producing a completed report. [Timeout receipt](../artifacts/mixed-soak-dashboard-timeout.json)
 The soak harness now gives each test service its own process group, stops the group on cleanup, and preserves the original probe exception when cleanup also times out. A fixture checked both exception preservation and descendant shutdown.

A later run with persistent evidence recorded a Bluetooth degradation after 25 minutes. The module reported ready again after 31 seconds, and all four observation series continued advancing. The adapter grouped controller availability and permission states in its status, so the cause remains open. The warning precludes a pass under the zero-warning gate. [Bluetooth degradation evidence](../artifacts/mixed-soak-bluetooth-degradation.json)

The replacement Bluetooth adapter allows a bounded readiness wait, measures four uninterrupted seconds, and reports specific CoreBluetooth outcomes without emitting partial observations. The Intel mixed-workload smoke passed. The disqualified extended run stopped after its 41-minute checkpoint, and a fresh 48-hour trial started with pinned adapter and runtime binaries. [Bluetooth readiness checks](../artifacts/bluetooth-readiness.json)

The Intel local dashboard moved from schema 38 to 40 after verification on a separate loopback listener. The cutover preserved observation digests, policy, and the dashboard key, and retained a private rollback snapshot. [Local preview cutover](../artifacts/local-preview-schema40.json)

The running Intel preview has since moved to schema 41. The isolated preflight preserved the complete database contents and verified a dashboard write after a paged event read. The live cutover preserved the existing key and 36 observations, passed SQLite integrity checks, and delivered three authenticated persistent checkpoints at the existing address. [Schema 41 cutover receipt](../artifacts/local-preview-schema41.json)

The local preview at port 8767 now serves the Radio receiver discovery endpoint. The dashboard authenticated with the existing key, verified a persistent event checkpoint and preserved all 36 prior observation digests. Launchd accepted the replacement after the previous service finished unloading. The development Mac reported zero known receiver USB identifiers. [Radio preview refresh receipt](../artifacts/local-preview-schema41.json)

The replacement trial reported a Bluetooth initialization timeout and recovered on the next poll, 19 seconds later. The two Bluetooth warnings occurred at nearly the same time relative to their respective supervisor starts. The macOS log recorded rescan timer resets near both transitions. Overwatch’s audit confirms the startup timeout. The cause and the relationship to those timer resets remain unconfirmed. [Bluetooth initialization evidence](../artifacts/mixed-soak-bluetooth-initialization.json)

A subsequent trial used the one-retry Bluetooth adapter. It recorded a successful startup retry before two initialization timeouts appeared around 85 minutes. Bluetooth returned to ready after 52 and 34 seconds, and all four observation series advanced at the next measured checkpoint. The trial failed the zero-warning gate. A verified snapshot preserves the failure evidence. [Bluetooth retry recurrence receipt](../artifacts/mixed-soak-bluetooth-retry-recurrence.json)

The next adapter gives the replacement CoreBluetooth manager up to 1.25 seconds to become ready inside the 2.5-second startup limit. The existing four-second observation and seven-second process limit still apply. The boundary fixture and Intel native probe passed. A 90-second mixed workload completed 108 dashboard requests without warnings and restored 77 verified observations. A new 48-hour run with those pinned hashes reported another Bluetooth initialization timeout by the two-minute checkpoint. Bluetooth recovered after 18 seconds, and all four observation series advanced. The trial failed the zero-warning gate and later exited after its 50-minute checkpoint without a final workload result. The cause of that exit remains undetermined. [Bluetooth retry grace receipt](../artifacts/bluetooth-retry-grace.json)

The next unattended run reached a clean 39-minute checkpoint before its launch agent exited with status 1. The result log was empty and the exit file was missing while the Mac data volume returned `ENOSPC` on other writes. The workload failure remains undetermined. For the replacement trial, temporary state, checkpoint JSON, result output and the exit file all use the same dedicated RAM volume. Chromium still uses host storage for some startup operations even when its profile and temporary directory use RAM.

The replacement run reached one hour with zero warnings, fresh observations from all four sources, twelve completed reports, twelve verification jobs and one backup. The native soak is still in progress. [One-hour checkpoint](../artifacts/workstation-phased-eval.json)

The same run reached two hours with zero warnings, fresh observations from all four sources, 24 reports, 24 verifications and two backups. [Two-hour checkpoint](../artifacts/workstation-phased-eval.json)

At three hours, all four sources remained fresh with zero warnings. The same run had completed 36 reports, 36 verifications and three backups. [Three-hour checkpoint](../artifacts/workstation-phased-eval.json)

At the 3-hour 53-minute checkpoint, the same run recorded one Bluetooth adapter timeout and failed the zero-warning gate. Bluetooth reported ready 13 seconds later, and all four observation series remained fresh at the next checkpoint. The resource sample at the timeout recorded 61.62% host CPU and a 7.447-second maximum Bluetooth adapter call. The following sample recorded 88.53% host CPU. The resource sample establishes timing and does not establish the cause. The run continued to collect stability evidence. [Bluetooth timeout receipt](../artifacts/mixed-soak.json)

The trial stopped after its last recorded checkpoint at 3 hours 55 minutes. The supervisor restarted the command with the same progress path, and the harness refused to overwrite that file. The captured result log contains the restart failure. The original exit cause remains unknown. The retrying job was unloaded and the progress file retained. [Terminal supervisor evidence](../artifacts/mixed-soak.json)

For an unattended macOS trial, build the native adapter with `scripts/build-native`, put the intended Kujo runtime on `PATH`, and run `python3 tests/run_native_soak.py /absolute/path/to/work-volume` from the checkout being qualified. Leave that checkout and its binaries in place for the run. The launcher prints a unique private directory with the source commit, runtime and adapter digests, launchd job target, and the original run's progress, output and exit status. Launchd starts the job once. The launcher inhibits idle sleep and requests a system sleep assertion on AC power while the workload runs. Use `launchctl print` with the target in `run.json` to inspect the job and `launchctl bootout` with that target to cancel it or unload a finished job.

When the work volume is RAM-backed, pass `--receipt-dir /absolute/path/to/existing/persistent-directory` to keep the logs, checkpoints and any available exit status on the persistent volume. The launcher creates a unique private subdirectory and records its path as `receipt_directory` in both copies of `run.json`. A reboot can interrupt the test before it writes an exit status. The last stored checkpoint still identifies how far the trial got.

Run `python3 tests/run_native_soak.py --verify RECEIPT_DIRECTORY` to check a saved receipt. The verifier exits 0 for a successful terminal result, 1 for a failed or malformed receipt, and 2 while a terminal status is missing. Its verdict covers the duration recorded in the receipt. Use `launchctl print` with the target in `run.json` to distinguish a live job from an interrupted one.

The Mac rebooted while the previous trial used volatile storage. Its final result could not be recovered. A launcher fixture verified that the checkpoint, original output and exit status remained readable on a separate filesystem after removing access to the original work path. A new 48-hour trial started with disposable state on RAM and receipts on persistent storage. [Post-reboot endurance receipt](../artifacts/mixed-soak.json)

A deliberate failure retained its original output and exit status 23. Launchd still reported one attempt 12 seconds later. The native workload then completed 90.142 seconds with zero warnings and restored 76 verified observations. Its dashboard startup measured 2.096 seconds and five of six routes exceeded 100 ms P95. A new 48-hour trial started with the same app commit, runtime and adapter digests from a detached checkout. [One-shot launcher verification](../artifacts/mixed-soak.json)

The new trial recorded a Bluetooth initialization timeout at the seven-minute checkpoint. Bluetooth returned to ready 16 seconds after the event, and all four observation streams remained fresh. The zero-warning gate failed, and the trial continued for stability evidence. [Replacement trial warning](../artifacts/mixed-soak.json)

The next Bluetooth retry keeps the original CoreBluetooth manager alive while an alternate starts. Fixtures verified that either manager can win, at most one begins scanning, the startup deadline still applies, and authorization failures prevent scanning. The disqualified trial was stopped after its 13-minute checkpoint to avoid overlapping Bluetooth polls. The revised native smoke completed 90.148 seconds without warnings and restored 77 verified observations. It did not exercise the alternate on hardware. A fresh 48-hour trial started with the revised adapter. [Bluetooth retry verification](../artifacts/mixed-soak.json)

The revised trial recorded a Bluetooth initialization timeout by the 485.5-second checkpoint and a Bluetooth adapter timeout by the 543.9-second checkpoint. It missed the zero-warning gate. Resource samples around the warnings measured 84.54% and 96.28% host CPU. Those measurements do not establish why the adapter timed out. The same trial continued to collect stability evidence. [Revised trial warnings](../artifacts/mixed-soak.json)

The next adapter allows five seconds for Bluetooth readiness before the existing four-second scan. The inherited poll limit is ten seconds, and explicitly configured limits still apply. The collector and sensor agent honor a stop request before starting another poll. Boundary and cooperative-stop fixtures passed. The Intel smoke ran for 90.147 seconds with zero warnings, recorded one successful startup retry, and restored 77 verified observations. Dashboard startup and all six request P95s exceeded their comparison targets. The previous trial was stopped after its 36-minute checkpoint and a fresh 48-hour trial started with the new budget. [Bluetooth budget verification](../artifacts/mixed-soak.json)

The replacement 48-hour trial reached the two-hour checkpoint with no warnings, fresh observations from all four series, 24 completed reports, 24 verification jobs and two backups. The trial continued running. [Two-hour checkpoint](../artifacts/mixed-soak.json)

At three hours, the replacement trial still had zero warnings and fresh observations in all four series. It had completed 36 reports, 36 verification jobs and three backups. [Three-hour checkpoint](../artifacts/mixed-soak.json)

The first native retention checkpoint at 3 hours 1 minute contained 1,038 archived observations. A read-only SQLite query confirmed that both archive tiers accounted for all 957 workstation and 81 sensor observations. Scheduled verification completed at the following checkpoint, with all four sources still fresh and zero warnings. [First archival checkpoint](../artifacts/mixed-soak.json)

The managed backup published by the same live trial restored in 12.509 seconds. SQLite passed its check, all 8,009 retained digests verified, and 39 rollup rows and 19 completed workflow results matched the backup exactly. A copy with a changed database byte was rejected before any restore state was published. [Managed endurance backup receipt](../artifacts/mixed-soak.json)

The trial passed four hours with 241 checkpoints and zero warnings. The longest checkpoint gap was 60.27 seconds. After the first minute, the oldest sampled observation across the four series was 17 seconds. The four-hour checkpoint recorded 48 reports, 48 verifications and four backups. In a separate five-minute process sample around that checkpoint, the six long-lived processes used 7.06% of one core and peaked at 187.36 MiB summed RSS. The collector used 1.45% of one core. One report, one verification and one scheduled backup completed during the sample. These counters exclude short-lived adapters and browser rendering, and shared pages can contribute to RSS for multiple processes. [Four-hour endurance and process sample](../artifacts/mixed-soak.json)

The pinned trial reached six hours with 361 checkpoints, zero warnings, 72 completed reports, 72 verification jobs and 6 backups. The longest checkpoint gap was 60.27 seconds. After the first minute, the oldest sampled observation across the four series was 18.97 seconds. The workload was still running. [Six-hour checkpoint](../artifacts/mixed-soak.json)

The host rebooted after the `5a296e5` trial's 6-hour 22-minute checkpoint and again after the first minute of its `3e74383` replacement. Both stopped with zero recorded warnings and no terminal result. A fresh 48-hour trial on `3e74383` has its working state and receipts on persistent storage. It reached its first complete checkpoint with all four series. The macOS power log reported SMC shutdown code 3 for both reboots, labeled a power-button press longer than four seconds. The underlying trigger remains unknown. [Interrupted runs and replacement](../artifacts/mixed-soak.json) [Current Intel release checks](../artifacts/workstation-phased-eval.json)

The replacement on persistent storage published a managed backup. An isolated copy passed receipt verification and restored all 11 original observation digests and sequences. SQLite passed its integrity check. The active workload continued. [Persistent trial backup proof](../artifacts/mixed-soak.json)

The replacement passed its first hour with zero recorded warnings and fresh observations in all four series. At the 61-minute checkpoint, 13 reports, 13 verification jobs and two backups had completed. The second backup's isolated restore verified 3,064 observation digests and matched 17 completed workflow result digests. Free space briefly fell to 182 MiB at the 49-minute checkpoint and recovered to 798 MiB at 61 minutes. [First-hour endurance and restore proof](../artifacts/mixed-soak.json)

The persistent trial stopped after 87 minutes when the dashboard returned an empty HTTP 408 for `GET /api/v1/modules`. The workstation had 793 MiB free at the last checkpoint, and its power log recorded sleep ten seconds after the workload exited. The pinned HTTP implementation emits an empty 408 when request-head reading times out. The reason this local request reached that deadline remains unknown. The dashboard request-read budget is now four seconds, within the soak client's five-second read timeout. The soak still stops on a failed dashboard request. [Terminal dashboard timeout](../artifacts/mixed-soak-dashboard-timeout.json)

The four-second read budget passed authenticated event delivery with cursor resumption and a native 90.072-second smoke. The smoke completed with zero warnings and restored 76 verified observations. A new 48-hour trial started with the same pinned source and binaries. [Replacement trial preflight](../artifacts/mixed-soak-dashboard-timeout.json)

The replacement with the four-second budget reached 90 minutes, past the previous 87-minute stop. It recorded 91 warning-free checkpoints, 18 completed reports, 18 verification jobs and two backups. The workload was still running. [Ninety-minute replacement checkpoint](../artifacts/mixed-soak-dashboard-timeout.json)

The same trial reached its first retention pass at 3 hours 1 minute. Both the hourly and daily rollups accounted for all 977 archived observations, including 902 workstation and 75 sensor observations. The next checkpoint recorded a completed verification job and zero warnings. [First retention pass on the replacement](../artifacts/mixed-soak.json)

The fourth scheduled backup restored from a private copy in 11.909 seconds. The restored database matched all 26 hourly and 13 daily rollup rows, with 977 archived observations represented in each tier. All 8,000 retained observation digests and 19 completed workflow result digests matched. The live trial continued. [Post-retention restore proof](../artifacts/mixed-soak.json)

The owner ended the current endurance trial at the 3-hour 14-minute checkpoint and waived the remaining duration for this run. All 195 checkpoints recorded zero warnings. The last checkpoint recorded 39 reports, 39 verification jobs and four backups. The runner recorded cancellation. The configured 48-hour run and its terminal restore were incomplete. [Owner-accepted stopping point](../artifacts/mixed-soak.json)

## Observation activity checkpoint

Chromium rendered the rings with data, opened measurement evidence from the keyboard and inspected a linked registry asset. It also checked source isolation, playback, module selection, the five-minute window, the mobile layout and clearing data on lock. The full integration run took 35.31 seconds. A separate Chromium DevTools probe counted 53 canvas paints with motion enabled and 1 paint with reduced motion. The animated view stopped repainting after the pulse.

The Intel installation and embedded WebKit check took 15.49 seconds and rendered the synthetic activity summary. The extracted signed archive matched the tested bundle in 69 files. All nine Eval checks passed. See the [observation activity receipt](../artifacts/observation-activity.json).

## Availability history checkpoint

Fixtures verified the newest evidence in each time bucket, empty intervals, ingestion cutoffs, retirement, raw retention, identifier filters and the 50-row cap. Chromium used the authenticated matrix, opened a sensor outage observation from the keyboard and checked synthetic isolation, mobile table scrolling and lock. The Chromium integration completed in 34.54 seconds. The local HTTPS router fixture recorded down and online states and exposed four retained gateway samples without returning router addresses.

All nine Eval checks passed. The Intel desktop installation and WebKit suite took 14.61 seconds, including the empty matrix in a fresh workstation. The extracted signed archive matched 71 files in the tested bundle. The hardware and network sources in this checkpoint used controlled fixtures. See the [availability history receipt](../artifacts/availability-matrix.json).

The matrix remained available while a controlled findings request returned HTTP 503. Chromium opened an overdue sensor cell and verified its digest. A separate test held a matrix response while keyboard focus was on a cell and verified that the update appeared after focus moved. An authenticated loopback fixture also returned the overdue cell in 100 concurrent history requests across roster and module filters. [Availability history receipt](../artifacts/availability-matrix.json)

## Measurement history charts checkpoint

Chromium exercised numeric and categorical chart modes, quality and time filters, heatmap hover, exact-timestamp scatter pairing and keyboard inspection of a paired observation. It checked that locking clears the chart and picker. The end-to-end suite ran in 41.31 seconds. All nine Eval checks passed.

A separate headless Chromium probe timed 25 redraws per mode on a 250-reading synthetic series. Synchronous handler P95 was 10.5 ms for time series, 8.6 ms for area, 11.4 ms for distribution and 34.1 ms for the heatmap. The probe timed the input handler, canvas drawing calls and DOM updates. Browser presentation time and paired scatter performance remain unmeasured.

The Intel desktop installation and WebKit suite took 14.90 seconds and rendered the synthetic area chart. The extracted signed archive matched the tested bundle in 72 files. See the [measurement history receipt](../artifacts/history-charts.json).

## Finding evidence plots checkpoint

The replay test checked that the authenticated sample response carries the same digests, mean and target delta as the verified analysis. Expired baseline inputs left the reproduction status available and withheld plotting samples. Correlation fixtures checked the stored lookback, observations with both evidence roles, and availability after retention removes a linked observation.

Chromium checked rendered baseline and correlation marks, playback labels, keyboard evidence inspection and clearing the plots on lock. The integration suite took 29.15 seconds. All nine Eval checks passed. Intel installation and embedded WebKit exercised both plots with synthetic replay in 13.41 seconds. The extracted signed archive matched 73 files. See the [finding evidence plots receipt](../artifacts/finding-visuals.json).

The relationship graph passed the authenticated Chromium integration on Intel macOS. The test inspected a related record by keyboard, compared the verified record in historical playback, and confirmed the graph cleared on lock. The Kujo correlation fixture covered counterevidence and evidence expiration. [Relationship graph receipt](../artifacts/finding-visuals.json)

## Module retention checkpoint

The schema 19 upgrade preserved 36 fixture observations and initialized all four modules to inherit workstation limits. The retention fixtures exercised independent age and row caps, disabled archive tiers, workspace ceilings and rollback after an injected delete error. Repeated retention counted each expiring sample once. Backup and restore preserved the configured policy, and restore rejected a future schema. Chromium saved and reloaded settings and checked that replay hides the editor.

On the Intel host, a separate synthetic probe retained 1,000 of 4,000 Wi-Fi readings and archived the other 3,000 in the daily tier. The first CLI pass took 285.991 ms and a repeat took 260.265 ms. These are wall times including CLI startup for this fixture.

All nine Eval checks passed. Intel installation and embedded WebKit exercised the settings form in 22.65 seconds. The extracted signed archive matched 74 files. See the [module retention receipt](../artifacts/module-retention.json).

## Module intelligence checkpoint

Schema 21 upgrades default every module to full analysis. Fixtures checked independent baseline findings, peer exclusion from new correlations, configured threshold and availability rules, and historical replay after changing mode. Backup and restore preserved both the new mode and module retention settings. Chromium exercised the authenticated module controls. All nine Eval checks passed.

Two fresh 4,000-reading synthetic runs per mode measured 554.00–641.31 readings/s in full mode and 990.95–1018.36 in rules mode. The runs used a single near-constant Wi-Fi series. The probe measures this ingest fixture's workload, including writes and the configured analysis, without exercising a sustained stream of detected events.

Intel installation and embedded WebKit exercised the module controls in 16.62 seconds. The extracted signed archive matched 74 files. See the [module intelligence receipt](../artifacts/module-intelligence.json).

## Module log threshold checkpoint

Schema 22 upgrades preserved intelligence settings and retained observations, and initialized module log levels to inherit the workstation threshold. Fixtures exercised module-specific debug and error thresholds, inheritance, service-wide events, previously retained logs, and restored settings. Chromium saved and reset an override.

Two isolated native network polls each retained one observation. With the workstation threshold set to error, only the run with a network override of info emitted and stored the ready event. Its console JSON contained the fixed event schema, level, code, time, component and module fields.

All nine Eval checks passed. Intel installation and embedded WebKit rendered the new module selector in 15.12 seconds. The extracted signed archive matched 74 files. See the [module log threshold receipt](../artifacts/module-log.json).

## Module observation policy checkpoint

Schema 23 upgrades retain earlier observations and default each module to all installed types. Fixtures covered selective Wi-Fi persistence, Bluetooth monitor pause and resumption, and router measurement filtering with separate authorized snapshots. The TLS sensor fixture acknowledged filtered measurements with a zero stored count and recognized a retry. The native sensor agent also passed.

Two isolated network polls both reached ready state. The empty policy retained zero observations and the interface-count policy retained one. Authenticated controls, audit history, backup and restore, and Chromium checks passed. Intel installation and embedded WebKit displayed the controls in 15.35 seconds. All nine Eval checks passed. The extracted signed archive matched 75 files. See the [observation policy receipt](../artifacts/module-observations.json).

## Native adapter poll limit checkpoint

Schema 24 upgrades preserve prior observations and inherit the built-in budgets. A temporary application copy used a slow Wi-Fi fixture, an oversized Bluetooth fixture and a healthy network fixture in the same collector cycle. It verified timeout and output-limit warnings, one retained network observation, and no writes from either failed adapter. Backup and restore preserved the overrides, and the authenticated dashboard saved and reset them.

The real Intel Wi-Fi adapter produced an output-limit state and zero retained records at 256 bytes. It retained eight observations and reported ready at 4,096 bytes. The network adapter retained one observation under a 3,000 ms and 1,024-byte budget. Neither test recorded network identifiers in the receipt.

The initial Eval integration reached its 60-second deadline. The same Chromium integration finished independently in 76.41 seconds. After extending its deadline to 120 seconds, it passed in 69.97 seconds with the same assertions. All ten Eval checks passed. Intel installation and embedded WebKit passed in 19.11 seconds. The extracted signed archive matched 76 files. See the [native adapter poll limit receipt](../artifacts/module-poll-limits.json).

## Native interface selection checkpoint

Schema 25 preserves existing observations and defaults Wi-Fi and network collection to automatic selection. Fixtures exercised the named-interface response, rejection of mismatched responses, separation of named and automatic measurements, authenticated controls and audit history, and backup and restore of the selection.

On the Intel host, discovery returned one Wi-Fi and 17 network interface names. Selecting a real interface retained eight associated Wi-Fi measurements and one network measurement. Selecting an unavailable interface returned a distinct health state and retained no measurements. Intel installation and embedded WebKit passed in 27.46 seconds. The extracted signed archive matched all 77 nondirectory entries in the tested bundle.

The first Eval run stopped when the workspace volume filled. The next runs exposed a dashboard child that survived termination after discovery and a timing race in the TLS fixture. The recovery fixture removed the supervisor control directory and suspended the dashboard process before signaling the supervisor. It verified that both service children exited. A standalone dashboard that had completed native discovery was reaped in 3.061 seconds. The TLS fixture now waits until the clock advances beyond the receiver's stored contact time. All ten Eval checks passed on the final run, including Chromium integration in 96.32 seconds. See the [native interface selection receipt](../artifacts/module-interface.json).

## Wireless identity collection checkpoint

Schema 26 upgrades preserved existing observations and left both wireless modules in authorized-device mode. Wi-Fi and Bluetooth fixtures verified that aggregate-only collection omits the adapter allowlist, drops identity from in-flight results, and retains aggregate measurements. Returning to authorized collection reuses the existing bindings. Bluetooth availability reports the deliberate pause. Authenticated controls, the module audit record and backup and restore were exercised.

An isolated native Intel poll in aggregate-only mode retained eight associated Wi-Fi link readings and one Bluetooth advertisement count. Both modules reported ready. Intel installation and embedded WebKit passed in 20.13 seconds. The extracted signed archive matched 77 files. All ten Eval checks passed, including Chromium in 76.06 seconds. See the [wireless identity collection receipt](../artifacts/wireless-identity-policy.json).

## Router neighbor collection checkpoint

Schema 27 upgrades preserved scoped collection for existing router profiles. The authenticated HTTPS fixture verified that a new gateway-only profile sends one gateway request and leaves neighbor history empty. Opting in sends the scoped neighbor request. Changing policy during an ARP response discarded the in-flight snapshot and its observations. The setting preserved the poll rate limit and survived backup and restore. Older snapshots remained navigable with the collection policy they used.

All ten Eval checks passed. Chromium saved and reloaded the router policy and inspected older snapshots in 99.24 seconds. Intel installation and embedded WebKit passed in 22.48 seconds. The extracted signed archive matched 77 files. The router collector ran against the loopback HTTPS fixture. See the [router neighbor policy receipt](../artifacts/router-neighbor-policy.json).

## Passive network throughput checkpoint

Schema 28 adds a singleton counter cursor and preserves existing measurement history. Fixtures exercised 64-bit arithmetic, first-sample handling, counter decreases, boot changes, interface replacement and membership changes, selection changes, long gaps, an older adapter response, and clearing the cursor when both rate metrics are excluded.

Two isolated native polls produced 0.324 Mbps receive and 0.244 Mbps transmit averaged over 16.40 seconds across ten active interfaces. A selected interface yielded 0.296 Mbps receive and 0.207 Mbps transmit over 16.14 seconds. These were passive samples of regular host traffic. Each series verified all four stored records.

The initial evaluation stopped when the volume filled. A subsequent run reported SQLite I/O errors. After reclaiming space, all ten Eval checks passed, including Chromium integration in 76.75 seconds. Intel installation and WebKit passed in 18.73 seconds. The extracted signed archive matched all 78 files. See the [network throughput receipt](../artifacts/network-throughput.json).

## Local network configuration checkpoint

The Intel adapter reported 17 interfaces, two IPv4 and 16 IPv6 addresses with prefix lengths, configured defaults for both families, two primary DNS servers, and one search domain. The native probe recorded counts and address families. The CLI did not initialize a database.

An isolated adapter and dashboard fixture exercised authorization, current-view restrictions, malformed fields and prefixes, output limits, and the absence of retained observations and audit entries. Chromium opened and cleared the panel. The development host exposed compact IPv4 netmasks, and the final adapter read their prefix lengths after expanding the zero-padded mask bytes.

All 18 reported prefixes matched the independent `ifconfig` query. All 11 Eval checks passed, including Chromium integration in 107.00 seconds. The local Intel install and embedded WebKit took 32.47 seconds and rendered the local configuration panel. The signed bundle matched all 79 entries in the compressed archive. See the [local network configuration receipt](../artifacts/network-configuration.json).

The host volume temporarily filled during archive creation, and the running collector exited when the Kujo runtime could not create the resource adapter's temporary input file. A separate fixture reproduced the runtime error with a non-directory temporary path. The collector now reports the affected resource and registered device polls as unavailable. The recovery fixture kept the dashboard reachable and observed both diagnostics.
 A subsequent suite touched the full disk in a SQLite migration fixture. With temporary fixtures isolated on a 192 MiB RAM-backed volume, all 11 checks passed on the recovery revision, including Chromium in 116.06 seconds.

## Network configuration change history checkpoint

Schema 29 migrated existing installations with collection of configuration history off. The supervised fixture verified all five change categories, no events for reordered interface addresses or truncated results, reseeding after opt-out, source isolation, and the absence of raw values in audit rows. Backup and restore preserved the opted-in setting. Twenty native adapter calls on Intel took a median 30.13 ms and a maximum 33.09 ms, including process startup and output capture.

The first suite exposed a browser fixture timestamp incompatibility. The next run exposed a focused module control disappearing on save, and two fixture deadlines. The final run used a bound fixture timestamp, kept controls visible during saves, and passed all 11 Eval checks. Chromium verified changing the setting and reading the timeline in 162.34 seconds. The Intel desktop install and WebKit checks passed in 39.61 seconds. The extracted signed archive matched all 80 entries. See the [network configuration change history receipt](../artifacts/network-configuration-history.json).

## Local routing table checkpoint

The Intel adapter returned 63 routes, including 15 IPv4 and 48 IPv6 entries. An independent `netstat -rn` comparison matched all eight default routes by address family, IP next hop, interface, and interface scope. The CLI read did not initialize a database.

The bounded fixture verified use of the authenticated current view, separate IPv4 and IPv6 handling, omitted gateway values, invalid prefixes, mismatched next-hop families, typed scope markers, truncation reporting, and rejection of oversized native responses. The read left the observation store, audit history, and event feed empty.

All 11 Eval checks passed, including Chromium integration in 93.74 seconds. Intel installation and embedded WebKit rendered the routing table in 30.39 seconds. The extracted signed archive matched all 80 files. See the [local routing table receipt](../artifacts/network-routes.json).

## Local DNS resolver checkpoint

The Intel CLI returned ten resolver records. An independent comparison matched one default, seven supplemental, and two interface-scoped records against `scutil --dns`, including six multicast entries. A fixture exercised the service-specific group and a nonstandard port. The CLI did not initialize a database.

The fixtures exercised response caps, malformed DNS addresses and domains, unknown sections, authenticated current-view restrictions, and the absence of observation, audit, or event records. The dashboard view clears its data on collapse.

All 11 Eval checks passed, including Chromium integration in 89.58 seconds. Intel installation and embedded WebKit passed in 25.98 seconds. The signed archive matched all 81 bundle entries and the extracted CLI read ten resolver records. The first archive copy encountered a full volume. The retry succeeded after an older expanded Radio build was matched to its archive and removed. See the [local DNS resolver receipt](../artifacts/dns-configuration.json).

## Local routing change history checkpoint

The supervised fixture verified that route history runs only after opt-in, ignores reordered route rows, preserves the previous comparison after failed or truncated reads, and detects a route state change and removal. Configuration and routes can each produce a change when the other read is unavailable. A complete poll can record both categories together. Opting out and back in reset both comparisons. The audit and authenticated timeline contain the category and time without raw route details. Synthetic views exclude these events.

All 11 Eval checks passed, including the Chromium timeline in the 119.39-second workstation integration check. Intel desktop installation and WebKit checks passed in 38.21 seconds. The extracted signed archive matched all 81 bundle entries. See the [local routing change history receipt](../artifacts/network-route-history.json).

## DNS resolution health checkpoint

The Intel macOS adapter sent DNS queries to controlled IPv4 and IPv6 loopback servers. The fixture exercised positive A and AAAA answers, CNAME resolution, unrelated answers, NXDOMAIN, empty replies, refusal, and silence. It confirmed that authorization and observation policy gate traffic, target changes create separate historical series, revocation discards an in-flight reply, and audit and observation records exclude the probe's address, query name, and answers. Backup and restore preserved the private settings and paused state. The existing preview upgraded from schema 29 with DNS probes off.

The first Eval run exposed a future-schema fixture pinned to the newly supported schema 30. The fixture now advances from the snapshot's own version. All 12 checks passed on the final run, including Chromium's authorize and disable flow. The Intel install and WebKit checks passed after an installer timeout on the first attempt. The extracted signed archive matched all 82 bundle entries and its CLI reported schema 30 with DNS probes off. See the [DNS resolution health receipt](../artifacts/dns-health.json).

## ICMP latency and packet-loss checkpoint

The Intel collector recorded round-trip latency and zero loss on IPv4 and IPv6 loopback. An unassigned IPv4 loopback address returned zero replies, producing a loss estimate without a latency measurement. The parser fixture exercised partial loss and rejected malformed, incomplete, and inconsistent summaries. The authenticated flow verified explicit authorization, opaque history series, target redaction, and valid evidence digests. A scoped IPv6 link-local setting passed validation with collection paused. The upgrade from schema 30 preserved DNS settings, and backup and restore preserved ICMP settings and the paused state.

The first Eval run found that the parser fixture inherited Eval's isolated module path. After setting its import root explicitly, all 13 checks passed, including Chromium's authorize and disable flow. Intel app installation and embedded WebKit passed in 28.99 seconds. The signed archive matched all 84 bundle entries, and its CLI reported schema 31 with ICMP probing off. See the [ICMP health receipt](../artifacts/icmp-health.json).

## Network interruption and availability checkpoint

The fixture verified that consecutive missed echo batches open one interruption alert, a partial reply resolves it, and a collection gap or observation-policy pause breaks the pending streak. Replacing the target retired its rule and preserved evidence playback. The local Network matrix kept impairment counts alongside the most recent sample per bucket and respected the historical ingestion cutoff. A schema 31 upgrade retained earlier availability rule IDs and the sequence counter. Backup and restore preserved a paused ICMP rule.

Host contention caused several checks to time out on the first run. The retry waited for fewer runnable processes and gave the Chromium workflow a 60-second deadline. All 13 checks passed on the retry. Intel installation and WebKit passed in 29.52 seconds. The extracted signed archive matched all 84 entries. See the [network interruption and availability receipt](../artifacts/icmp-availability.json).

## Selected network interface state checkpoint

The native Intel adapter produced a missing-interface observation for a name absent from its enumeration, then a present-interface observation for a known selected interface. Evidence verification passed. Fixtures exercised inactive, active, absent, and reappearing states, rejection of a stale claim and mismatched adapter scope, throughput reseeding after disappearance, and one history sample per poll when both the old count and explicit state are retained. Physical removal and reattachment remain unqualified.

All 13 Eval checks passed, including Chromium. The Intel desktop install and WebKit passed in 31.43 seconds. The extracted signed archive matched all 84 entries and its CLI exposed the new metric. See the [selected interface state receipt](../artifacts/interface-state.json).

## Experimental Linux passive network checkpoint

The Ubuntu 24.04.5 x86-64 runner built the native adapter and verified local interface enumeration, prefixes, scoped state and throughput, evidence digests, and the authenticated loopback dashboard. The same checks passed against the extracted archive using its bundled Kujo executable. The archive checksum matched the build log, and the archive held no local state. The local Debian VM did not reach SSH, so qualification used the hosted Ubuntu runner. Physical Linux hardware and the capabilities listed as unsupported remain open. [Linux qualification run](https://github.com/robertdevore/overwatch/actions/runs/46553436782)

All 13 Intel macOS Eval checks passed, including Chromium. Intel desktop installation and WebKit passed in 34.11 seconds, and the local preview returned the macOS capability registry over authenticated HTTP. See the [Linux network and macOS regression receipt](../artifacts/linux-network.json).

## ARM64 platform qualification checkpoint

The independent Debian ARM64 rerun verified package checksums, installed upgrade and rollback, authenticated replay and a persistent event, configuration validation, and GTK desktop menu registration and removal. The GTK smoke first timed out during demo initialization. The warm retry completed initialization and started the collector, but it ended before verifying WebKitGTK readiness, streaming or shutdown. The retained archive and both outcomes are in the [independent ARM64 receipt](../artifacts/linux-arm64-stream-package.json).

The Linux desktop host now retries a failed proof request after the WebKit document loads, within the existing view startup deadline. A loopback fixture returned HTTP 503 before a valid proof. The desktop verifier recovered, rejected mismatched proofs through the deadline, and stopped querying when the backend exited. Installed ARM64 WebKitGTK verification remains open.

The packaged ARM64 recheck verified the retained archive and passed two CPU and memory intervals and the per-module timing summaries with the bundled adapter. Its separate loopback event suite passed authentication, persistent delivery, reserved request capacity and cursor resumption. [Packaged resource and event receipt](../artifacts/linux-arm64-stream-package.json)

The hosted macOS 15.8.2 ARM64 runner built and extracted the ad-hoc signed bundle, verified native app, adapter and runtime architectures, and passed installation, upgrade, network configuration and route reads, CLI evidence verification, WebKit and shutdown. Physical hardware permissions and Developer ID distribution remain open. [Apple Silicon qualification run](https://github.com/robertdevore/overwatch/actions/runs/46554424709)

The hosted Ubuntu 24.04.5 ARM64 and x86-64 runners passed the same passive interface, throughput, evidence, and authenticated loopback checks from source and their extracted bundles. Downloaded ARM64 artifact checksums matched the original build logs. The expanded desktop smoke also passed on Intel. See the [ARM64 platform receipt](../artifacts/arm64-platforms.json). [Linux qualification run](https://github.com/robertdevore/overwatch/actions/runs/46554424471)

GitHub Actions rejected the December 2 push runs for `e6c598d` before executing any job steps. Check annotations cited account payments or the spending limit. These runs produced no current platform qualification evidence. [Linux run](https://github.com/robertdevore/overwatch/actions/runs/46901120763) · [Apple Silicon run](https://github.com/robertdevore/overwatch/actions/runs/46901120598) · [Windows run](https://github.com/robertdevore/overwatch/actions/runs/46901120392)

The subsequent Apple Silicon, ARM64 Linux and Windows jobs at `4bd7698` and the ARM64 Linux job at `d4e41f2` also had zero executed steps. Their check annotations explicitly cited the Actions budget. The Linux desktop launcher now reports whether service verification reached HTTP and received a valid proof. A local loopback fixture passed verification, proof mismatch, invalid response, HTTP 503, connection refusal, timeout and child-exit checks. Installed WebKitGTK streaming on ARM64 still requires a platform run. [Apple Silicon job](https://github.com/robertdevore/overwatch/actions/runs/46935170216/job/143654747029) · [ARM64 Linux job](https://github.com/robertdevore/overwatch/actions/runs/46935838367/job/143657188537) · [Windows job](https://github.com/robertdevore/overwatch/actions/runs/46935170207/job/143654747009)

The current hosted matrix also stopped at the Actions budget. Both Linux jobs at `295b2cb` and the Apple Silicon and Windows jobs at `a3d66eb` completed with zero executed steps. The annotations identify the budget as the reason these jobs could not start. [Linux run](https://github.com/robertdevore/overwatch/actions/runs/46988695429) · [Apple Silicon job](https://github.com/robertdevore/overwatch/actions/runs/46986984131/job/143843291268) · [Windows job](https://github.com/robertdevore/overwatch/actions/runs/46986984119/job/143843291080)

The `33c643c` ARM64 archive verified the local service in both cold and warm WebKitGTK attempts. Both views exceeded the 30-second browser deadline. A diagnostic-only longer deadline allowed authenticated replay and persistent delivery in 59.075 seconds of full smoke time. The shipped `d5b76e4` launcher gives the browser 60 seconds after service verification while keeping the service deadline at 30 seconds. The rebuilt archive passed the ordinary installed stream test in 66.513 seconds including shutdown. [Current ARM64 WebKitGTK evidence](../artifacts/linux-arm64-stream-package.json)

The Windows source and extracted-package sensor fixtures now exercise empty, corrupt, pending, drained and revoked outbox states, including a private path with spaces, a percent sign and a hash. PowerShell 7.4.22 parsed all five tracked PowerShell files on macOS. A local shared Kujo CLI fixture verified the special-character path and metadata-only response. The Windows runtime job at `fcac3a9` skipped all steps because of the Actions budget. [Outbox receipt](../artifacts/sensor-backlog-reporting.json) · [Hosted Windows job](https://github.com/robertdevore/overwatch/actions/runs/46999398650/job/143887566348) · [PowerShell release](https://github.com/PowerShell/PowerShell/releases/tag/v7.4.22)

## Linux workstation resource diagnostics checkpoint

Hosted Ubuntu 24.04.5 x86-64 and ARM64 runners measured CPU deltas, host physical and available memory, collector CPU and resident memory, and capacity for the configured state filesystem. The diagnostics fixture verified normalized samples from the native adapter. Both extracted headless bundles exposed sampled resources through the authenticated dashboard, alongside the existing passive network checks. The downloaded archives matched their build-log checksums and contained the expected native architectures. [Linux qualification run](https://github.com/robertdevore/overwatch/actions/runs/46555278603)

The ad-hoc signed bundle passed installation and embedded WebKit on Intel macOS. Hosted Apple Silicon desktop qualification also passed. [Apple Silicon qualification run](https://github.com/robertdevore/overwatch/actions/runs/46555278650)

All 13 Intel macOS Eval checks passed, including the Chromium dashboard flow. See the [workstation resource diagnostics receipt](../artifacts/linux-resources.json).

## Linux local routing table checkpoint

Unprivileged native reads in disposable Linux network namespaces passed on Ubuntu x86-64 and ARM64. The fixture checked on-link and gateway routes for both address families, reject and blackhole state, exclusion of local and separate policy tables, and incomplete snapshots for unsupported multipath and the 128-row limit. The source and extracted bundle passed authenticated current-view API checks and an uninitialized-state CLI check. Route reads left the observation count unchanged. [Linux qualification run](https://github.com/robertdevore/overwatch/actions/runs/46556726394)

All 13 Intel macOS Eval checks passed, including Chromium. Intel desktop install and embedded WebKit passed in 35.25 seconds. The dashboard renderer reported incomplete snapshots when the adapter returned either zero rows or a usable subset. The Apple Silicon runner passed the extracted desktop application checks. See the [Linux route receipt](../artifacts/linux-routes.json). [Apple Silicon qualification run](https://github.com/robertdevore/overwatch/actions/runs/46556726452)

## Linux default gateway and DNS configuration checkpoint

On Ubuntu x86-64 and ARM64, the unprivileged native adapter reported IPv4 and IPv6 default gateways, selected the lower route metric, and handled reject and unsupported multipath defaults without assigning a misleading gateway. The gateway summary remained available when the separate route view reached its display limit.

An isolated mount fixture verified ordered DNS addresses, a loopback stub, scoped IPv6, search-list precedence, malformed input, and bounded output. The source checkout and extracted Linux bundles passed CLI and authenticated current-view API checks. These reads initialized no database and left retained observations unchanged. [Linux qualification run](https://github.com/robertdevore/overwatch/actions/runs/46557693926)

All 13 Intel macOS Eval checks passed, including Chromium. Intel desktop install and embedded WebKit passed in 45.05 seconds. Hosted Apple Silicon desktop qualification also passed. See the [Linux gateway and DNS receipt](../artifacts/linux-gateway-dns.json). [Apple Silicon qualification run](https://github.com/robertdevore/overwatch/actions/runs/46557693460)

## Linux DNS and ICMP health checkpoint

The Ubuntu x86-64 and ARM64 runners verified explicitly authorized BIND queries against controlled IPv4 and IPv6 loopback resolvers. The suites exercised successful resolution, aliases, unrelated records, negative and empty responses, refusal, silence, observation policy, and in-flight revocation.

An unprivileged collector in a disposable network namespace received IPv4 and IPv6 echo replies and observed complete loss at one filtered loopback address. Two consecutive lost batches opened one interruption alert. Parser fixtures distinguished partial reply loss from unsent requests and local failures. Both probe suites ran through the source and extracted package launchers. [Linux qualification run](https://github.com/robertdevore/overwatch/actions/runs/46559028008)

All 13 Intel macOS Eval checks passed, including Chromium. The Intel desktop install and embedded WebKit smoke passed in 52.72 seconds. The Apple Silicon desktop build passed with the same probe code. See the [Linux network health receipt](../artifacts/linux-network-health.json). [Apple Silicon qualification run](https://github.com/robertdevore/overwatch/actions/runs/46558835193)

## Linux isolated Ethernet health checkpoint

Ubuntu x86-64 and ARM64 ran the same collector across a virtual Ethernet pair joining two private network namespaces with no default routes. Both the source checkout and the extracted headless bundle measured IPv4 and IPv6 echo replies and resolved controlled A and AAAA records. The peer fixture counted one truncated UDP response and one TCP retry at the same address for each family. Evidence verification passed and the new observation payloads omitted resolver addresses, the query, and returned addresses. The fixture ran the collector and resolver without elevated privileges. Qualification of deployed resolvers and physical network paths remains open. [Linux qualification run](https://github.com/robertdevore/overwatch/actions/runs/46560376121) · [Linux virtual Ethernet documentation](https://man7.org/linux/man-pages/man4/veth.4.html)

See the [isolated Ethernet qualification receipt](../artifacts/linux-network-link.json).

## Windows x64 headless checkpoint

The hosted Windows Server 2025 runner qualified the native Kujo 1.10.0 runtime against the source checkout and the extracted Windows x64 ZIP. The launcher created private NTFS state, rejected an inherited broad ACL, preserved the key on a second initialization attempt, initialized SQLite, loaded the synthetic scenario, and verified its evidence. The loopback dashboard served the static assets and authenticated synthetic and platform data. The download matched both CI checksums and contained the x64 PE runtime and release notices.

Kujo 1.10.0 rejects routed request-body spooling on Windows. An authorized upload returned HTTP 500 in the first experiment. The preview now returns HTTP 405 after authorization and before spooling. Both launcher variants passed that behavior and the unauthenticated 401 check. [Windows qualification run](https://github.com/robertdevore/overwatch/actions/runs/46562313142) · [Kujo 1.10.0 spool implementation](https://github.com/kujolang/kujo/blob/5d1eeca402f0dfbd1450452f796417fad0c5aa00/src/http_request_utils.rs)

The Intel macOS Eval run remained inconclusive after a SQLite I/O error and two timeouts. Its ten passing checks and successful standalone reruns of the three affected checks covered all 13 cases, including Chromium. Hosted Apple Silicon and Linux qualification passed.

## Windows interface inspection checkpoint

The Windows Server 2025 x64 runner compiled the IP Helper adapter and exercised it from the source checkout and extracted ZIP. At least one address row of each family matched the Windows `Get-NetIPAddress` interface index, address and prefix on both launch paths. The authenticated current-view API returned the same snapshot as the CLI. The CLI read it before SQLite initialization. Unauthenticated and synthetic-source requests were rejected, the resolver view reported unavailable, and no local observations were written. The downloaded archive matched both CI checksums and contained native x64 adapter and Kujo executables. [Windows qualification run](https://github.com/robertdevore/overwatch/actions/runs/46565123300)

Intel macOS passed the targeted network configuration and resolver checks. Hosted Apple Silicon desktop and Linux x86-64 and ARM64 qualification passed. See the [Windows interface inspection receipt](../artifacts/windows-interface.json).

## Windows routing-table checkpoint

On Windows Server 2025 x64, the source launcher and extracted ZIP read IPv4 and IPv6 routes through IP Helper. The test matched route rows for both families against `Get-NetRoute -PolicyStore ActiveStore`, including an IP default gateway and an on-link route. The standalone command read routes before SQLite initialization. The authenticated current-view API matched the CLI snapshot and rejected requests without a key, synthetic-source requests, and historical queries. The downloaded archive matched both CI checksums and contained the native x64 Kujo and IP Helper adapter. [Windows qualification run](https://github.com/robertdevore/overwatch/actions/runs/46565745831)

Hosted Apple Silicon desktop and Linux x86-64 and ARM64 qualification passed. See the [Windows routing-table receipt](../artifacts/windows-routes.json).

## Windows default gateway and resolver checkpoint

Windows Server 2025 x64 passed the IP Helper gateway and per-interface DNS views from the checkout and the extracted package. The IPv4 and IPv6 routing-table checks pass independently of the summary. The reported default gateway matched an eligible entry with the lowest combined route and interface metric, and DNS addresses matched the Windows DNS Client query. The standalone reads preceded SQLite initialization. The authenticated API matched the CLI and rejected nonlocal, historical, or unauthenticated requests. [Windows qualification run](https://github.com/robertdevore/overwatch/actions/runs/46566674344)

The downloaded ZIP matched the transport and package checksums and contained both native x64 executables. Intel macOS network configuration, hosted Apple Silicon desktop, and Linux x86-64 and ARM64 checks passed. See the [Windows gateway and resolver receipt](../artifacts/windows-gateway-dns.json).

## Windows passive Network collection checkpoint

Windows Server 2025 x64 ran a single due poll and a continuous collector through both the checkout and the extracted headless bundle. The selected interface recorded active state and then receive and transmit rates through an ordinary scheduled poll. The collector stopped cooperatively. The missing-interface and automatic-selection checks exercised evidence and scope changes. The regression fixture verified that interface identity changes remain distinguishable above the floating-point precision boundary. [Windows qualification run](https://github.com/robertdevore/overwatch/actions/runs/46567996823)

The downloaded ZIP matched both CI checksums. Hosted Linux and Apple Silicon qualification, the Intel macOS throughput fixture, and Spec validation passed. See the [Windows collection receipt](../artifacts/windows-network-collector.json).

## Windows combined supervisor checkpoint

The Windows Server 2025 x64 tests started the authenticated dashboard and passive collector together from the checkout and extracted ZIP. A stop file requested shutdown. The collector recorded its clean exit, the supervisor removed its private stop marker, and the TCP table confirmed that the dashboard listener closed. An invalid collector retention setting forced a separate startup failure, and the supervisor stopped the dashboard and returned an error. [Windows qualification run](https://github.com/robertdevore/overwatch/actions/runs/46569353224)

The ZIP matched its transport and package checksums and contained three x64 executables. The shutdown check used the stop-file interface on the hosted runner. See the [Windows supervisor receipt](../artifacts/windows-supervisor.json).

## Windows workstation resource checkpoint

The hosted Windows Server 2025 x64 checkout and extracted ZIP sampled physical memory, the state volume and the collector’s working set. The diagnostic API left CPU unavailable on the first sample and reported host and collector CPU after the next scheduled sample. The native probe omitted volume fields for a missing state directory, and the API omitted the raw counters and process identity from retained measurements. [Windows qualification run](https://github.com/robertdevore/overwatch/actions/runs/46570085722)

The Intel macOS diagnostic fixture and a separate continuous-collector smoke check passed. See the [Windows resource receipt](../artifacts/windows-resources.json).

## Windows authorized ICMP checkpoint

The Windows Server 2025 x64 tests authorized IPv4 and IPv6 loopback targets through PowerShell. The continuous collector recorded loss and latency for each target under separate opaque series. The tests rejected multicast, invalid IPv6 scope suffixes, and a local IPv4 broadcast. They also configured and removed interruption rules through the CLI and checked authenticated access through the read-only dashboard. [Windows qualification run](https://github.com/robertdevore/overwatch/actions/runs/46571356190)

Deterministic summary fixtures exercised partial and total loss, malformed output and local adapter errors. The native Windows end-to-end checks used successful loopback replies. Physical paths and live interrupted batches remain unverified on Windows. See the [Windows ICMP receipt](../artifacts/windows-icmp.json).

## Windows authorized DNS checkpoint

The hosted Windows x64 tests used controlled IPv4 and IPv6 loopback resolvers on their assigned ports. They matched the wire question, exercised A and AAAA answers, followed a CNAME, rejected an unrelated answer as evidence of resolution, and checked NXDOMAIN, an empty answer, refusal, and silence. They also rejected a response for a different question and confirmed that a truncated UDP reply retried the same question over TCP. [Windows qualification run](https://github.com/robertdevore/overwatch/actions/runs/46573402078)

The continuous collector saved the authorized resolver’s state and latency under an opaque series. The authenticated dashboard read the result. The retained observations omitted the resolver address, query name and answer. The Intel macOS fixture passed. See the [Windows DNS receipt](../artifacts/windows-dns-health.json).

## Windows dashboard access checkpoint

Hosted Windows Chromium opened the source and extracted Windows x64 ZIP, unlocked the dashboard, and verified its read-only notice. Module, observation and retention settings remained visible for inspection. DNS and ICMP results could be refreshed, and the ICMP interruption rule was visible. Controls that require writes were hidden. Raw API checks still returned HTTP 405 for authenticated POST requests. [Windows qualification run](https://github.com/robertdevore/overwatch/actions/runs/46574357664)

The Intel macOS integration suite and writable Chromium flow passed. See the [dashboard access receipt](../artifacts/windows-dashboard-access.json).

## Windows private desktop service checkpoint

Hosted Windows x64 qualified the private service session from the checkout and extracted ZIP. A windowless host supplied the loopback port and ephemeral key. The test verified the challenge proof, authorized reads, old-key rejection, and cooperative teardown when the host signaled its event or exited. The service released its listener and left the ordinary dashboard key file uncreated. [Windows qualification run](https://github.com/robertdevore/overwatch/actions/runs/46575407079)

See the [desktop session receipt](../artifacts/windows-desktop-session.json). The native window is qualified separately below.

## Windows native WebView2 checkpoint

Hosted Windows Server 2025 x64 opened the native window from the source build and packaged ZIP. WebView2 rendered the command center and completed private dashboard authentication, and closing the window stopped the collector. The test supplied a browser-folder environment override and verified normal launch through the installed runtime. The checked Windows ZIP includes the native x64 GUI executable, the Kujo runtime, the workstation adapter, the supervisor, and the WebView2 notices. [Windows qualification run](https://github.com/robertdevore/overwatch/actions/runs/46576832701)

See the [Windows desktop receipt](../artifacts/windows-desktop.json). Windows client hardware, signing and a full assistive-technology review remain open.

## Windows desktop installer checkpoint

Hosted Windows Server 2025 x64 installed the extracted desktop bundle into a per-user test directory. It rejected a modified source file and a destination inside private state. A staged upgrade retained the previous build, and rollback recovered both a normal upgrade and an interrupted layout with no current application folder. The native window opened from the installed application before and after upgrade. Synthetic records remained verifiable in the separate state directory. [Windows qualification run](https://github.com/robertdevore/overwatch/actions/runs/46577934811)

See the [Windows desktop installer receipt](../artifacts/windows-desktop-installer.json).

## Keyboard navigation checkpoint

Chromium exercised failed and successful sign-in, reverse Tab to the skip link, Enter to focus the observation filters, and Tab onward to the source filter. The Go control moved focus to the Command Center heading. In the writable dashboard, the Evidence record dialog exposed an accessible name, Escape restored focus to the opener, and revealing a hidden panel focused its heading without adding a Tab stop. [WCAG focus order](https://www.w3.org/WAI/WCAG22/Understanding/focus-order) · [WCAG bypass blocks](https://www.w3.org/WAI/WCAG22/Understanding/bypass-blocks)

The Intel macOS integration suite used the writable dashboard. The hosted Windows source and extracted ZIP used the read-only dashboard and also passed native WebView2 launch checks. The Linux x86-64, Linux ARM64 and Apple Silicon regression runs passed. [Windows run](https://github.com/robertdevore/overwatch/actions/runs/46578912215) · [Linux run](https://github.com/robertdevore/overwatch/actions/runs/46578912189) · [Apple Silicon run](https://github.com/robertdevore/overwatch/actions/runs/46578912104)

See the [keyboard navigation receipt](../artifacts/keyboard-navigation.json). Screen-reader testing and desktop keyboard navigation across every view remain open.

## Native desktop focus checkpoint

The macOS window makes its WebKit view the first responder. The Windows host routes keyboard focus into WebView2 when its window receives focus and the command center is ready. [AppKit first responder](https://developer.apple.com/documentation/appkit/nswindow/makefirstresponder%28_%3A%29) · [WebView2 controller focus](https://learn.microsoft.com/en-us/microsoft-edge/webview2/reference/win32/icorewebview2controller#movefocus)

The native smoke checks passed on local Intel macOS, hosted Apple Silicon and hosted Windows x64. They use the embedded engines to confirm that startup selects the destination control and that activating the skip link focuses the filters without changing the document URL. Separate Chromium checks use Shift+Tab to verify the visible outline and emulate the system reduced-motion preference to confirm that panel navigation avoids smooth scrolling. [Apple Silicon run](https://github.com/robertdevore/overwatch/actions/runs/46579745761) · [Windows run](https://github.com/robertdevore/overwatch/actions/runs/46580205920)

See the [native desktop focus receipt](../artifacts/native-desktop-focus.json). Native operating-system key delivery across the full interface and live screen-reader workflows still require manual qualification.

## Windows storage preflight checkpoint

A hosted run hit a SQLite lock during a fresh private desktop start. A controlled test on Intel macOS produced 11 lock errors across 40 concurrent opens of fresh databases and zero across 40 opens after serial WAL initialization. The Windows launcher now sets up storage and completes migrations before it spawns the dashboard and collector. An invalid page limit is rejected before either service starts. The desktop key is supplied after preflight. [Run that exposed the lock](https://github.com/robertdevore/overwatch/actions/runs/46579875835)

The Windows checks passed on the source checkout and the extracted ZIP. [Windows preflight verification](https://github.com/robertdevore/overwatch/actions/runs/46580205920)

## Dashboard control contrast and accessibility checkpoint

The control border measures 4.00:1 against the page and 3.73:1 against a panel, up from 1.73:1 and 1.61:1. Chromium checks the computed contrast of the key field, observation source selector, clear-filter button and analyst-note field. [WCAG 2.2 non-text contrast](https://www.w3.org/WAI/WCAG22/Understanding/non-text-contrast)

Chromium exposes the Network module as a named group on both dashboard variants. The radio slider exposes a one-based native value and a description of the current frame, including its UTC timestamp. The simulation exercises Home, End, a restricted playback range, autoplay and PNG export. [WAI-ARIA range values](https://www.w3.org/WAI/ARIA/apg/practices/range-related-properties/)

The writable Chromium suite passed on Intel macOS. Windows Chromium passed against the read-only dashboard in the checkout and the extracted ZIP. The hosted Apple Silicon desktop and Linux x86-64 and ARM64 regression runs passed. [Windows run](https://github.com/robertdevore/overwatch/actions/runs/46581300437) · [Apple Silicon run](https://github.com/robertdevore/overwatch/actions/runs/46581300527) · [Linux run](https://github.com/robertdevore/overwatch/actions/runs/46581300456)

See the [dashboard control accessibility receipt](../artifacts/dashboard-control-accessibility.json). Manual screen-reader and full-dashboard contrast review remain open.

Chromium on Intel macOS exposes Observation log as a named table with column headers. Its Inspect buttons include the metric, subject and observation time in their accessible names. Finding Observation, Analysis and Review actions include the title, subject and time. The authenticated integration run checked these names in the accessibility tree and exercised opening the observation evidence and finding review. [Evidence action accessibility receipt](../artifacts/dashboard-control-accessibility.json)

Chromium verified that the Wi-Fi signal arc exposes its measured value plus a description of the source, quality, recorded time and clipped scale. The link observation table has a name and column headers, and adjacent evidence actions have distinct names. The authenticated workstation and browser run passed in 118.674 seconds. [Wi-Fi accessibility evidence](../artifacts/dashboard-control-accessibility.json)

Chromium sampled the rendered centers of two populated heatmap cells and adjacent empty cells. The sparsest populated cell reached 3.442:1 against the empty-cell color in a fixture with one reading in one cell and 100 in the other. The oldest activity colors have a calculated minimum of 3.785:1 against the canvas background, and event diamonds use two-pixel outlines. [Plot contrast receipt](../artifacts/dashboard-control-accessibility.json) · [WCAG 2.2 non-text contrast](https://www.w3.org/WAI/WCAG22/Understanding/non-text-contrast.html)

On Intel macOS, Chromium exercised the populated availability matrix at 390 and 320 CSS pixels and kept its wide table inside the scrolling container. At 320 pixels, the page stayed within the viewport when switching to synthetic activity replay.

## Linux per-user installer checkpoint

Hosted Ubuntu x86-64 and ARM64 installed the extracted archives into per-user paths containing spaces, using the bundled runtime on a system-only PATH. The tests rejected a changed file, an extra file, a symlink, a competing installation lock and paths overlapping private state. They staged an upgrade, restored the previous application, recovered a missing current directory, and verified all 36 synthetic records over the installed dashboard's authenticated loopback API. [Linux qualification run](https://github.com/robertdevore/overwatch/actions/runs/46582425052)

A separate GNU shell simulation injected a failure while publishing an upgrade and verified restoration of the old application tree. The downloaded archives matched the transport and package digests, and all manifest entries were independently recalculated. See the [Linux installer receipt](../artifacts/linux-per-user-installer.json).

## Linux GTK desktop checkpoint

Hosted Ubuntu x86-64 and ARM64 opened the GTK window under Xvfb from the checkout and the extracted archive. WebKitGTK completed private dashboard authentication, focused the command center, and switched to the synthetic view with 36 observations. Closing the window left no collector stop marker or ordinary dashboard key file, and the listener closed. [Linux desktop qualification](https://github.com/robertdevore/overwatch/actions/runs/46583730352)

A local loopback fixture verified the HMAC proof and rejected a wrong key and a redirect. The downloaded archives matched their transport and package hashes, and the desktop host matched the checked-in source. See the [Linux GTK desktop receipt](../artifacts/linux-gtk-desktop.json). Physical workstation qualification and manual accessibility checks remain open.

## Linux applications menu checkpoint

On hosted Ubuntu x86-64 and ARM64, GIO found the registered Overwatch entry by its application ID in the isolated XDG data directory. `desktop-file-validate` accepted the registration, and GIO launched a test script at a path containing spaces, quotes, backslashes, a dollar sign, a backtick and a literal percent field-code sequence. The helper rejected conflicting entries and symlinks and removed its own entry. The installed GTK launcher passed its authenticated replay smoke. [Linux menu qualification](https://github.com/robertdevore/overwatch/actions/runs/46584531114)

See the [Linux applications menu receipt](../artifacts/linux-applications-menu.json). Desktop-shell rendering may differ by environment.

## Linux sensor transport checkpoint

Hosted Ubuntu x86-64 and ARM64 ran the sensor agent and receiver as a regular user in separate network namespaces joined by a private IPv4 link. The agent sampled native interface state while the receiver was unavailable and kept sequence 1 queued. A mismatched certificate fingerprint left the queued payload intact. The approved TLS session delivered the observation under the enrolled sensor ID, reported `linux-host-v1`, and cleared the queue only after acknowledgement. [Linux sensor qualification](https://github.com/robertdevore/overwatch/actions/runs/46585295789)

Revocation denied the next batch and retained the pending data for inspection. The receiver verified the stored evidence. Both the checkout and the installed archive ran the fixture. The Intel macOS native sensor suite also passed. See the [Linux sensor transport receipt](../artifacts/linux-sensor-transport.json). Physical multi-host deployment remains open.

## Linux sensor user service checkpoint

Hosted Ubuntu x86-64 and ARM64 validated the generated service with `systemd-analyze --user verify`. The systemd user manager started the installed agent with credential and state paths containing spaces and shell metacharacters. The agent delivered a native Network observation to the local TLS receiver. An ordinary stop completed through the cooperative supervisor and cleared its stop marker. A revoked enrollment caused the restarted service to fail without automatically restarting, with the pending batch retained. [Linux service qualification](https://github.com/robertdevore/overwatch/actions/runs/46586328067)

See the [Linux sensor user service receipt](../artifacts/linux-sensor-user-service.json). The qualification used disposable hosted user managers and a local receiver.

## Linux TLS receiver user service checkpoint

Hosted Ubuntu x86-64 and ARM64 generated a receiver unit and a sensor unit from the installed bundle, then started both through the systemd user manager. The receiver helper rejected wildcard and nonprivate binds and permissive TLS key modes. The approved loopback receiver accepted native Network evidence from the managed agent. Stopping the receiver released its listener, and restarting it preserved the verified evidence in the same database. The managed agent continued to honor credential revocation. [Linux receiver service qualification](https://github.com/robertdevore/overwatch/actions/runs/46587097044)

See the [Linux receiver service receipt](../artifacts/linux-receiver-user-service.json). Separate physical hosts remain unqualified.

## Windows TLS sensor checkpoint

Hosted Windows Server 2025 x64 ran both the enrolled Network sender and TLS receiver from the checkout and the extracted archive. The PowerShell launcher created a distinct owner-only token, rejected a permissive token file and rejected a wildcard receiver bind. The Windows native adapter queued a Network reading with `windows-host-v1` provenance while offline. A wrong pin left the payload intact. The pinned TLS session delivered it to the receiver, and the continuous agent exited cooperatively when its stop file appeared. [Windows sensor qualification](https://github.com/robertdevore/overwatch/actions/runs/46588033152)

The receiver verified the retained evidence and denied a new batch after revocation. The transport ran over IPv4 loopback. See the [Windows sensor receipt](../artifacts/windows-tls-sensors.json). Physical Windows client and multi-host deployment remain open.

## Windows sensor tasks checkpoint

The Windows Server 2025 x64 test installed the extracted desktop bundle into a path containing spaces and an ampersand. Task Scheduler registered both tasks disabled with limited interactive privileges and no automatic retries. After explicit activation, the native Network sender delivered evidence over pinned loopback TLS. The sender exited through its stop file, and stopping the receiver task released the listener. Restarting the receiver preserved verified evidence. [Windows Task Scheduler qualification](https://github.com/robertdevore/overwatch/actions/runs/46591594589)

See the [Windows sensor tasks receipt](../artifacts/windows-sensor-tasks.json) for the archive checksums. Sign-in startup on a physical Windows client and separate-host sensor delivery remain open.

## macOS sensor LaunchAgent checkpoint

Intel macOS and hosted Apple Silicon loaded the bundled agent and receiver in a logged-in user's launchd domain. Both verified a native Network observation over pinned TLS, cooperative sender shutdown, receiver port release, retained evidence after receiver restart, and a stopped agent with a preserved outbox after revocation. The test loaded temporary LaunchAgent files and removed its services on exit. [Apple Silicon qualification](https://github.com/robertdevore/overwatch/actions/runs/46589594051)

The extracted Apple Silicon archive passed the desktop and LaunchAgent checks. The Intel ZIP passed byte comparison against its resealed bundle. An additional on-disk extraction ran out of local space. See the [macOS sensor LaunchAgent receipt](../artifacts/macos-sensor-launchagents.json). LaunchAgent Wi-Fi and Bluetooth permission paths and physically separate sensor hosts still need qualification.

## Interrupted restore checkpoint

The maintenance suite exercised the normal `restore` command against a managed backup. A 4,096-byte file limit prevented publication and cleaned the partial copy. Killing a restore after 4,096 bytes had been written left only a private staging directory. A retry recovered all 36 evidence records. The retry won against a competing restore, and the losing restore left the winner's database byte-for-byte intact.

The checks passed on the Intel development Mac, hosted Apple Silicon and hosted Linux x64 and ARM64. The file limit models a failed write. See the [interrupted restore receipt](../artifacts/interrupted-restore.json), [Apple Silicon qualification](https://github.com/robertdevore/overwatch/actions/runs/46593280787) and [Linux qualification](https://github.com/robertdevore/overwatch/actions/runs/46593280823).

## Managed backup recovery checkpoint

The test built a real snapshot in private staging, held a SQLite write transaction open at the verification boundary, and killed the worker and fixture writer. The rollback journal remained unpublished. After the staging grace period, the next scheduled backup removed the orphan and published a verified snapshot. The existing snapshot remained available. The check ran on Intel macOS, hosted Apple Silicon and both hosted Linux architectures. [Apple Silicon qualification](https://github.com/robertdevore/overwatch/actions/runs/46594082171)

Linux x64 and ARM64 also filled a private 2 MiB filesystem to `ENOSPC`. A scheduled backup and a restore failed without publishing partial state. After releasing space, a new snapshot and restore recovered all 36 evidence records. The existing snapshot remained verifiable throughout. [Linux qualification](https://github.com/robertdevore/overwatch/actions/runs/46594082176) · [Verification receipt](../artifacts/managed-backup-recovery.json)

On Intel macOS, separate managed snapshots restored a simulated receiver capture, retained radio history, or both. Capture bytes and retained frame digests matched the originals. Backing up an active monitor left it running on the source and restored its history as idle. An invalid embedded capture with a matching outer receipt left the restore destination unpublished. The packaged Intel CLI also verified and restored a managed snapshot with receiver evidence. [Receiver evidence backup receipt](../artifacts/managed-backup-recovery.json)

The installed Linux x86-64 bundle passed capture-only, history-only and combined restore checks on Debian 12 in QEMU. A separate private 2 MiB filesystem test forced real `ENOSPC` with receiver evidence present. The earlier snapshot stayed verifiable, the failed restore left its destination unpublished, and a retry restored the exact capture bytes and all 36 retained observation digests. [Linux receiver evidence backup receipt](../artifacts/managed-backup-recovery.json)

The installed Linux ARM64 bundle passed those recovery checks on Debian 12 in QEMU. It also upgraded from the previous archive with existing receiver evidence, restored the exact capture bytes and all 36 observation digests, then rolled back and verified the original state. [ARM64 receiver evidence backup receipt](../artifacts/managed-backup-recovery.json)

## Retention writer termination checkpoint

Run `python3 tests/retention_recovery.py` to exercise the retention transaction with two controlled process interruptions. It also runs as part of `tests/maintenance.py`. The test instruments a disposable source copy and reduces the writer’s SQLite page cache so updates reach the write-ahead log before commit. It pauses once after the raw deletions and archive updates have been staged, and again in a separate attempt after SQLite has committed, before the command returns its receipt. A separate reader checks visible state while the writer is paused. [SQLite WAL file format](https://www.sqlite.org/fileformat.html#walformat)

On Intel macOS APFS, killing the first writer left uncommitted WAL frames. Reopening recovered all 160 original observation digests and left both archive tiers empty. Killing the second writer left a commit marker in the WAL. Reopening preserved one raw observation and exactly 159 observations per archive tier. Both reopenings passed SQLite integrity and foreign-key checks. Running normal retention again left the aggregates unchanged. Host power-loss behavior and storage-controller durability still require separate qualification. [Verification receipt](../artifacts/storage-maintenance.json)

## Concurrent storage growth checkpoint

Run `python3 tests/storage_growth.py` with Kujo 1.10.0 on macOS or Linux. The check uses an isolated workstation with a 1,000-row raw sequence limit and 1,024-page ceiling. It ingests 1,800 synthetic observations with timestamps across six days, while authenticated dashboard reads and retention run concurrently. It holds a SQLite reader’s snapshot during the final 300 writes, then closes the reader and runs normal workstation compaction.

On Intel macOS APFS, ingestion, retention, and 236 authenticated observation queries completed in 17.43 seconds. The slowest read was 22 ms in that run. The main database reached 1,617,920 bytes and the WAL reached 16,756,072 bytes during the held snapshot. Live diagnostics matched the file lengths. After compaction the WAL was empty and the database and sidecars totaled 1,429,504 bytes. The final state had 1,000 verified raw observations and exactly 800 archived in each tier. The accelerated timestamps exercise multi-day data without qualifying multi-day elapsed operation. [Verification receipt](../artifacts/storage-maintenance.json)

## Workstation storage pressure checkpoint

The Intel macOS and Linux x64 tests filled separate 16 MiB memory-backed filesystems to `ENOSPC` for 65 seconds while the normal workstation launcher was serving authenticated requests. The dashboard continued to serve module status and verify previously committed evidence. After space returned, the collector recorded a fresh native Network observation and the due verification job completed once. On both platforms the same workstation stayed running and all 38 observations passed digest verification and SQLite integrity checks. The Linux test ran in a network-disabled container.

The collector reopens its own SQLite connection after failed writes. A separate Kujo 1.10.0 probe verified that SQLite may roll back automatically on `SQLITE_FULL` while the runtime still tracks an open transaction on that handle. The fixture accepts a dedicated 8–32 MiB mounted volume. [Storage pressure receipt](../artifacts/workstation-storage-pressure.json)

The longer Intel macOS run held a dedicated 16 MiB volume at capacity for 300.32 seconds. All 558 authenticated probe pairs returned module status and verified earlier evidence. After releasing space, the same workstation collected again and completed the due verification job once. SQLite integrity and all 38 observation digests passed. Run the longer fixture with `python3 tests/storage_pressure.py /path/to/dedicated-volume --seconds 300`. [Sustained storage pressure receipt](../artifacts/workstation-storage-pressure.json)

## Radio threshold crossing inspection

The authenticated Chromium flow exercised the keyboard filter, exact rising and falling bin power, equality at the threshold, and the previous frame timestamp while the overlay used the first frame. The table reported when a selected frame had no crossing or no comparison, and cleared the filter on lock. The replay validation and simulated receiver monitor tests passed. [Radio bin verification receipt](../artifacts/radio-bin-accessibility.json)

## One-off radio capture privacy

The source launcher and installed Intel macOS CLI returned validated simulated receiver power on standard output with `radio-capture --no-store`. No snapshot, staging file, dashboard capture, or report record appeared for the one-off result. Successful and failed one-off attempts preserved a previously retained snapshot byte for byte. The ad hoc bundle passed package signature, install, upgrade, rollback and WebKit smoke checks. [Receiver capture verification receipt](../artifacts/rtl-sdr-receiver-capture.json)

## Current Intel workstation and intelligence gates

At `8878e5b`, all 16 workstation cases and five intelligence cases passed on Intel macOS with Chromium and required persistent event delivery. The workstation gate now exercises receiver capture privacy and rolling receiver history. A separate one-shot native check verified 5 GHz associated Wi-Fi, aggregate Bluetooth, local Network, and retained evidence. The Bluetooth fixture remained a native non-match and the USB probe found no supported receiver. Spec validation passed, and Eval verified eight SHA-256 manifest entries per suite from the persistent copies. [Current gate receipt](../artifacts/workstation-phased-eval.json)

## DNS resolver outage and recovery

In an isolated Intel workstation, the configured loopback resolver went silent for three consecutive due polls. Native interface observations continued, the supervisor stayed up, and the authenticated DNS API preserved the previous successful digest. Restoring replies recovered the same series and advanced its verified success record. Changing the target started a separate series. Chromium verified the failure label and previous-evidence action. [DNS outage receipt](../artifacts/dns-health.json)

## Current Debian ARM64 headless qualification

The archive built from `8cbd226` passed manifest verification, install, upgrade, rollback and authenticated persistent events on an emulated Debian 12 ARM64 host. The installed launcher passed loopback-only AI approval, simulated receiver no-store, DNS outage recovery and native Network and resource checks. The fixtures now time the inference deadline from the provider request, start cancellation after the provider receives it, and isolate read-only settings checks from scheduled collection. Physical ARM64 and GTK on this archive remain separate qualifications. [ARM64 package receipt](../artifacts/linux-arm64-stream-package.json)

## Effective module retention inspection

The CLI and authenticated dashboard showed inherited and stricter module limits, a shared workstation sequence window, and disabled archive tiers. Chromium verified that the summary refreshed after saving. The maintenance suite verified retention rollback and restore, and the installed Intel Mac CLI returned the inherited limits. The desktop bundle and Spec passed. [Retention verification receipt](../artifacts/module-retention.json)

## Read-only retention preview

The preview counted a committed WAL observation and a stricter module row limit, matched the next pass's raw observation and primary finding expiry, and preserved the database and WAL bytes. Missing and older-schema state stayed untouched. The installed Intel Mac CLI returned the same preview shape and preserved the database hash. The maintenance suite and Spec passed. [Storage verification receipt](../artifacts/storage-maintenance.json)

## Printable HTML report export

Chromium downloaded manual and saved HTML reports and matched each footer digest to its evidence bundle. The synthetic Daily Environmental Briefing printed to seven US Letter pages with content inside the print margins. The extracted PDF footer matched the source HTML digest, and all seven page renders were reviewed. [Report verification receipt](../artifacts/reporting-workflows.json)

## Temporary dashboard receiver preview checkpoint

An installed Intel package used a simulated `rtl_power` driver to render a temporary spectrum from the authenticated radio view. The fixture held the driver open while the dashboard served another authenticated request. It verified single-use result retrieval, rejection of cross-source and unauthorized requests, CLI and monitor exclusion, and the absence of saved power frames or exported evidence. Chromium inspected the tuner settings, discarded the preview and switched to synthetic replay. Live receiver capability and calibration remain open. [Radio preview receipt](../artifacts/radio-dashboard-preview.json)

## Repeated radio activity checkpoint

The retained-spectrum fixture demonstrated witness pairs with activity returning at the same frequency, a sampling gap that contributed no transition, and a cutoff that hid later appearances. A corrupted frame failed before analysis. A ten-bin fixture verified the eight-bin witness cap and the latest repeated appearance used for preceding Network context. Chromium opened the Radio Activity Assessment and displayed the supporting frame references. The maximum synthetic analysis fixture processed 122,880 power values in 0.814 seconds, including the Kujo invocation. [Radio activity receipt](../artifacts/radio-observed-activity.json)

## Managed backup deletion

The Intel macOS fixture deleted a selected managed backup by its numeric ID. Concurrent requests produced one deletion and one absent result. Maintenance cleared a staged remainder representing an interrupted deletion. The source fixture verified the live observations, remaining managed backup, intact workflow result and digest of a copy outside the managed pool. The installed CLI repeated snapshot creation, deletion and verification from an ad hoc signed bundle. [Managed backup deletion receipt](../artifacts/managed-backup-deletion.json)

## Debian x86-64 archive at 43d4c80

The archive built and passed manifest verification in an isolated Debian 12.15 x86-64 guest. The installed CLI passed targeted backup deletion and verified the remaining snapshot and live observations. Upgrading from the `239a30c` archive and rolling back verified all 36 retained observations on both revisions. The installed GTK desktop passed authenticated streaming, replay, menu registration and report download under Xvfb. The report bundle verified the digest and all 36 synthetic measurements. [Archive checksum and qualification evidence](../artifacts/linux-x64-43d4c80-qualification.json)

## Keyboard inspection of waterfall cells

The **Waterfall frequency** slider exposes the selected bin and power to the accessibility tree. Adjusting frequency pauses playback. Adjusting the **Frame** slider after selecting a bin keeps the frequency and reports the power at the new time. Simulated retained receiver history keeps the selected time through incoming frames and clears the reading when that frame expires. The installed Intel bundle passed strict signature, install, rollback and embedded WebKit replay checks. The full visible WebKit stream and manual screen-reader check require an unlocked desktop session. [Radio accessibility receipt](../artifacts/radio-bin-accessibility.json)

## Retained noise-floor comparison

The receiver fixture tested sustained increases and decreases, an isolated spike, a sampling gap and historical cutoffs. Each accepted comparison returned eight reference frames and three recent frames with matching timestamps, power estimates and digests. Chromium displayed the comparison and its evidence. A fresh checkout with no native adapter returned the authenticated `adapter-unavailable` result without starting collection. [Noise-floor and receiver discovery receipt](../artifacts/radio-noise-floor-comparison.json)

## Dashboard deletion of retained spectrum history

Chromium opened the Radio confirmation dialog, canceled it with Escape, and then confirmed deletion in isolated state using a simulated receiver. The API rejected unauthenticated, historical, synthetic, active-recording, malformed, and stale-selection requests. After confirmation, the retained frame count reached zero and the independent standalone capture still verified. [Radio history deletion receipt](../artifacts/radio-history-deletion.json)

## Finite dashboard recording

With the launcher opt-in set, Chromium selected a fixed tuner gain and started a two-frame recording from Radio. The authenticated loopback dashboard reported the active recording, rejected a concurrent start and recorded completion after exactly two frames. A second request was stopped cooperatively. The CLI rolling monitor and the receiver-history deletion checks also passed with a simulated driver. [Finite recording receipt](../artifacts/radio-dashboard-recording.json)

## Debian ARM64 archive at 1312aa5

The ARM64 archive passed extraction, manifest verification, per-user installation, authenticated replay and streaming in a Debian 12.15 QEMU guest. An upgrade from the separately qualified `8cbd226` archive and rollback verified all 36 retained observations at each step. The installed CLI passed passive Network and resource checks, finite recording and deletion safeguards with a simulated receiver. The first install fixture timed out during concurrent package provisioning. A separate probe returned authenticated replay after 6.244 seconds. The revised fixture uses the existing Linux qualification suite’s 20-second startup budget and passed on retry. [ARM64 package receipt](../artifacts/linux-arm64-1312aa5-qualification.json)

A fresh Debian 12.15 ARM64 guest installed the same archive and passed WebKitGTK replay, authenticated persistent events, report export with 36 samples and a verified digest, private service teardown, and GTK menu registration under Xvfb. The isolated virtual Ethernet checks passed scoped inventory, IPv4 and IPv6 ICMP, and DNS fallback from UDP to TCP. The separate-namespace sensor fixture passed TLS fingerprint verification, queue retention, acknowledged delivery and revocation. The Network and sensor checks passed after initial failures. The receipt records both initial failures and the verifying retries. Physical ARM64, live receivers, separate physical sensor hosts and assistive-technology testing remain open. [Desktop and private-link receipt](../artifacts/linux-arm64-1312aa5-qualification.json)

## Intel macOS archive and Eval at 1312aa5

The extracted ad hoc archive matched all 126 file digests and passed strict signature checks. The isolated installer passed install, upgrade, rollback and recovery after moving the current bundle aside. The bundled CLI verified all 36 synthetic observations. Embedded WebKit rendered replay and a fresh workstation. The hidden stream fixture confirmed the visible-window requirement and private service shutdown. The visible streaming and report download checks still need an unlocked desktop. [Intel package receipt](../artifacts/intel-macos-1312aa5-release-qualification.json)

On the same source revision, the release Spec and all five intelligence checks passed. The workstation Eval passed 15 of 16 checks, including mandatory persistent event delivery. In headless Chromium the authorized sensor disclosure opened, and the filtered observation request completed with HTTP 200, but the empty-state message did not appear. A direct integration retry added an empty-response preflight and display diagnostics. It passed the ordinary disclosure, the injected overload retry and the full Chromium flow. Both Eval artifact manifests verified. The workstation gate for `1312aa5` remains recorded as a failure. [Eval receipt](../artifacts/intel-macos-1312aa5-release-qualification.json)

## Parallel dashboard request isolation

When the observation page for one fixture sensor loaded alongside ordinary history, the earlier source revision could return the other sensor's row. The failure occurred on both tested Kujo 1.10.0 builds. The corrected query paths use lexical locals for each request. On the stream-capable runtime, all 50 filtered reads returned the expected empty response and all 50 unfiltered reads retained their expected fixture row. The Chromium integration also passed ordinary disclosure and the bounded overload retry. [Dashboard request verification](../artifacts/dashboard-request-isolation.json)

The corrected source at `6fcffd5` passed all 16 workstation checks with persistent events required and all five intelligence checks. Both Eval manifests verified. Fresh extraction of its ad hoc Intel archive matched all 126 bundle file hashes. The isolated installer, upgrade, rollback, interrupted-install recovery, bundled CLI and basic embedded WebKit replay passed. [Eval and archive verification](../artifacts/dashboard-request-isolation.json)

## Linux archives at 6fcffd5

Debian 12.15 guests built x86-64 and ARM64 archives from the same source revision as the corrected Intel build. The host verified all 129 manifest entries and both native executables in each archive. Each installed dashboard kept 24 concurrent observation requests within their requested fixture scopes while a persistent event connection was open. The upgrades from `43d4c80` on x86-64 and `1312aa5` on ARM64, and rollback to each, preserved all 36 observation digests. Native Network and resource checks passed in both guests. On x86-64 the native suite passed in a fresh guest after provisioning `dig` and `ping`. The archive was unchanged. [Linux package receipt](../artifacts/linux-6fcffd5-qualification.json)

Installed WebKitGTK displayed the synthetic replay, received authenticated persistent events, and saved a digest-verified report with 36 measurements on each architecture. Per-user menu registration and removal passed. The first ARM64 GTK run exceeded its 60-second readiness deadline. Two runs of the same archive in a fresh guest with 3 GiB of memory passed. Physical ARM64, separate sensor hosts and assistive-technology checks remain open. [Native GTK results](../artifacts/linux-6fcffd5-qualification.json)
