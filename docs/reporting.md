# Reports and local workflows

## Generate a report

Open **Reports and workflows** in the dashboard or run the CLI.

```sh
./overwatch brief-types
./overwatch brief daily synthetic 1780000000 1780000700 markdown
./overwatch brief evidence synthetic 1780000000 1780000700 bundle > evidence.json
./overwatch brief-verify evidence.json
```

Use `local` for retained workstation data and `synthetic` for fixtures. CLI and API periods take Unix seconds with an inclusive start and exclusive end. The dashboard treats its selected playback cutoff as inclusive and adds one second when requesting a report. Without dates, the dashboard selects the standard report window ending at the current time or latest synthetic measurement. A manual download generates the requested format from the selected interval. A scheduled download exports the stored snapshot.

| Report | Standard window | Coverage |
|---|---:|---|
| Daily Environmental Briefing | 1 day | Measurements and findings across modules |
| Weekly Intelligence Summary | 7 days | Measurement patterns and findings |
| Monthly Network Health Assessment | 30 days | Network measurements |
| Wireless Environment Assessment | 1 day | Wi-Fi and Bluetooth measurements |
| Registered Equipment Availability Report | 7 days | Registry authorization and retained or expired evidence links within the reporting period |
| Radio Activity Assessment | 1 day | Retained spectrum coverage, strongest observed bin, noise-floor change and per-bin activity |
| Infrastructure Change Report | 7 days | Local configuration and registry changes, or router profile events and gateway changes between retained snapshots |
| Sensor Health Report | 1 day | Local adapter outcomes or the enrolled sensor roster, enrollment history and evidence-linked contact transitions |
| Significant Event Report | 7 days | Timeline excerpt and evidence-linked findings |
| Baseline Comparison Report | 7 days | Current and preceding window summaries plus active and previous policies for up to twelve retained series |
| Evidence Review | 7 days | Findings, verified reproduction inputs, observation digests and timeline excerpt |
| System Diagnostics Report | 1 day | Current local collection and SQLite page status |

Measurements are grouped by module, metric and unit. Each preceding window has the same duration where the requested dates permit it. Comparisons group the retained readings for each metric, so results may combine different subjects. A channel is categorical and has no mean. Finding reports reproduce a bounded subset of analytical conclusions, include relevant evidence digests and omit findings dismissed or marked false positive at the cutoff.

Reports use deterministic data and templates. Synthetic reports omit workstation-only service state and asset records. A registry entry does not establish equipment availability. Receiver-backed radio measurements and physical multi-host sensor deployments still need qualification. Empty sections are valid coverage gaps. Report generators do not use an AI provider.

For the **Enrolled sensors** source, the Sensor Health Report shows the roster as of the selected cutoff and up to 20 retained enrollment, revocation, credential-rotation and receiver contact events in the interval. Contact events link to their original observation digests. If a later contact superseded the receiver snapshot, the report marks the earlier status unknown and leaves the earlier counters and last-contact fields blank.

The Registered Equipment Availability Report uses the registry visible at the selected cutoff. For sensor and router sources, it includes assets associated with that source and only evidence from their associated senders. A row shows the latest retained linked measurement in the interval, or an expired reference when the raw sample is unavailable. An unverified asset may still have been present. A single linked sample only supports the recorded time.

The Infrastructure Change Report lists recorded configuration categories and registry dependency edits for the local source. The router source compares up to 20 recent retained snapshot pairs and identifies gateway entries that appeared, disappeared, or changed reported state. Both snapshots must pass digest verification. The report records their digests and observation times and omits addresses and neighbor details.

The Radio Activity Assessment reports rolling receiver history and the latest standalone capture in separate rows for the local source. Both use uncalibrated relative dB. Synthetic reports show fixture spectrum coverage in dBFS. The strongest bin does not identify an emitter or establish continuous activity. Unreadable or invalid captures appear as coverage gaps.

Each row estimates the first and last noise floors from the lower quartile of their bins. It counts active bins against a fixed threshold six decibels above the first frame's estimate. Multi-frame rows include the noise-floor change and the counts of bins that crossed the threshold between the first and last frames. With at least three frames, a bin counts as sustained activity when it meets the threshold in at least three quarters of retained frames. The first and last digests identify the frames used for comparison. These counts describe sampled power in the selected window.

Observed activity counts bin appearances and disappearances between successive frames using the same threshold. Comparisons skip gaps longer than 1.5 times the lower median interval, rounded up and capped at 130 seconds. A bin qualifies as repeating after two witnessed inactive-to-active changes. The report ranks up to eight bins and includes the two most recent supporting frame pairs, power readings, timestamps, and digests for each. The dashboard report preview shows these counts and evidence references. Use `overwatch radio-evidence local INACTIVE_TS ACTIVE_TS` to export a local witness pair while its frames are still retained. Sampled changes within a band provide no transmitter identity or calibration evidence.

For the noise-floor comparison, the report uses the lower-quartile power in each of the latest eleven frames. The preceding eight form a local reference and the three newest form the comparison. A sustained shift requires all three recent estimates to lie beyond the full reference range in the same direction and at least 3 dB from the reference median. The report skips the comparison if a sampling gap exceeds the same cadence limit. Each input retains its timestamp and digest, and receiver results describe relative power within that recording.

On an endpoint change, the final spectrum frame anchors the preceding Network correlation window. When the endpoints agree and activity repeats, the latest repeated appearance anchors the window. The report period bounds the window. The report cites up to three integrity-checked Network findings from the same source and gives each observation digest and the seconds before the anchor frame. A local citation also includes its asset ID when the observation had an authorized equipment link at the report cutoff. Use these time matches to choose evidence for review.

JSON preserves the full typed report. CSV is a section/record/field/value export and escapes spreadsheet formulas in text. Markdown and standalone HTML are rendered locally. Select **Printable HTML**, open the downloaded file, and use the browser's **Print → Save as PDF**. The report formats its records for printing and includes the SHA-256 digest in the footer. The evidence bundle contains the exact report JSON and that digest. Verifying a bundle checks the bytes and envelope schema. It supplies neither a signature nor copies of the underlying observations. A report can contain private infrastructure labels and evidence references. Review it before sharing.

The dashboard downloads a manual report only when its base contents still match the preview. The download retains the preview's generation time. If report data changes before export, generate the report again and review the updated preview. For a scheduled report, select the stored workflow run to download that result.

For a manual **Evidence Review**, choose **Evidence bundle with observations** to include exact retained observation payloads cited by the report. The export considers up to 48 unique references and includes an omitted count for unavailable, out-of-scope or excess references. Baseline evidence can predate the interval. The bundle can contain private infrastructure measurements. `brief-verify` verifies the report and each attached observation digest and schema. Exporting and verifying the bundle does not require the receiver or an AI model.

The dashboard's **Evidence record** dialog gives the stored digest verification outcome. Verified records display the measurement, timestamp, source and collection method when recorded. Expand **Evidence JSON** with Enter or Space to inspect the complete API response, including the digest.

On macOS and Linux, `brief-verify` runs without opening a workstation database. For an observation-bearing bundle, it also recomputes rolling-baseline arithmetic where the whole recorded sample set is attached. Each result identifies the finding and reports whether it was reproduced or lacked inputs. The `arithmetic-only` scope covers the recorded target, baseline values and deviation math. Use the original workstation's finding replay to verify historical policy and sample eligibility.

Use the [radio evidence download](radio.md#download-and-verify-radio-evidence) to preserve the original spectrum captures or synthetic fixture referenced by a radio report.

The same verification checks recorded threshold crossings and availability rules from their attached observations. The `recorded-rule-only` scope covers threshold direction and bounds, and the retained availability sequence or sensor contact age. The original workstation provides the rule's activation and observation history.

```sh
./overwatch brief evidence synthetic 1780000000 1780000700 bundle --observations > observations.json
./overwatch brief-verify observations.json
```

## Review a saved report with PackWrite

Export a completed report run as a PackWrite file manifest. It contains the report scope, counts, SHA-256 digest and a review checklist. Use the private evidence bundle from the same run to inspect the full report. Separately generated reports can have different digests.

```sh
./overwatch job-result 1 bundle > evidence.json
./overwatch brief-verify evidence.json
./overwatch job-result 1 packwrite > review-manifest.json
```

In a private working directory with PackWrite installed, materialize and validate the review files using its offline fixture input.

```sh
printf '# Overwatch local briefing review\nReview the local evidence bundle.\n' > brief.md
printf '[pack]\nmin_phases = 1\n' > packwrite.toml
PACKWRITE_FAKE_RESPONSE_FILE="$PWD/review-manifest.json" packwrite init brief.md --config packwrite.toml --output agent
packwrite validate --config packwrite.toml --output agent
```

The dashboard also offers the manifest as a download. Exporting or validating it makes no model requests. The Chromium check downloaded both a manual manifest and a completed report manifest, then compared the saved manifest digest with its evidence bundle. [Browser download verification](../artifacts/reporting-workflows.json)

## Schedule a workflow

```sh
./overwatch schedule evening-brief report daily local 1440
./overwatch schedule weekly-radio report radio synthetic 10080
./overwatch schedule monthly-router report monthly-network router 43200
./overwatch schedule check-evidence verify 60
./overwatch schedule enforce-retention retain 1440
./overwatch schedule sensor-health sensor-diagnostics 60
./overwatch schedule baseline-health baseline-evaluation local 60
./overwatch schedule monitored-assets asset-availability sensor 15
./overwatch schedule lab-neighbors inventory-scan 192.168.42.0/24 30
./overwatch jobs
./overwatch job-runs evening-brief
./overwatch job-result 1 markdown
./overwatch job-enable evening-brief off
```

Scheduled reports with the `router` source read retained router telemetry from local storage.

Creating or reenabling a job makes it due for the next collector pass. Intervals range from 5 minutes to 30 days and run relative to the last claim. A stopped collector leaves work due. Restarting coalesces missed intervals into one run. In **Reports and workflows**, open a schedule to see its source, trigger, permission, execution lease, result size limit, and retained runs. You can inspect an earlier completed result after a later failure or interruption. Scheduled report downloads use the selected stored result. [Workflow dashboard verification](../artifacts/workflow-dashboard-history.json) CLI `jobs-tick` runs one due job for installations where an external supervisor already controls execution.

Local report jobs use the current clock. Synthetic report jobs use the latest retained fixture timestamp when available. The verification preset checks the most recent 1,024 retained local observation digests. Use `overwatch verify` for a full observation scan. Existing collector settings continue to control native acquisition and retention. Report jobs never start collection themselves.

Jobs are limited to 24 configured names, eight retained runs per job and 64 KiB per stored result. A 60-second claim lease detects interrupted workers. Claims and due times are updated atomically across collectors. Result digests are checked when read. Results expire under the workstation retention policy. Schedule controls require access to the owner-only state directory via the CLI. Jobs have fixed local operations, with no executable templates, arbitrary shell commands, automatic external notification or disclosure. The [storage maintenance presets](storage.md) cover retention, managed backups, and compaction. The [sensor diagnostic preset](sensors.md#schedule-sensor-diagnostics) records a local fleet snapshot. Windows supports report, verification, retention, sensor diagnostic, baseline evaluation, and asset availability schedules. Distributed scheduling and additional workflow actions remain open.

On macOS and Linux, a [notification digest](alerts.md#schedule-an-authorized-notification-digest) can send alert counts on an explicitly authorized loopback schedule.

## Schedule a passive inventory scan

On macOS or Linux, explicitly authorize an RFC 1918 IPv4 prefix with length 16–32. The workflow reads the operating system's cached neighbor entries and sends no discovery traffic. It resolves host bits to the network prefix and allows one configured schedule per prefix. The collector cannot broaden that scope. Disable a schedule with `./overwatch job-enable lab-neighbors off`.

Each run saves an `overwatch.inventory-scan/v1` JSON receipt under the normal workflow retention limits. It contains the authorized prefix, collection time, and at most 250 complete cached entries with IPv4 address and local interface. Entries may be stale. An empty receipt means the cache had no matching entries. Link-layer identifiers are excluded, and the receipt stays in the private workstation database. A read already in progress can finish after a schedule is disabled. [Scheduled inventory verification](../artifacts/scheduled-passive-inventory.json)

## Preview saved synthetic workflows

On macOS or Linux, run these commands from the checkout in a separate terminal. The demo uses a fresh private state directory and a separate key. Choose an unused loopback port if 8765 is busy.

```sh
demo_state=$(mktemp -d "${TMPDIR:-/tmp}/overwatch-workflow-demo.XXXXXXXX") || exit 1
export OVERWATCH_STATE="$demo_state"
export OVERWATCH_PORT=8765
./overwatch init
./overwatch auth-init
./overwatch demo
./overwatch schedule example-baseline baseline-evaluation synthetic 5
./overwatch jobs-tick
./overwatch job-enable example-baseline off
./overwatch schedule example-daily-report report daily synthetic 5
./overwatch jobs-tick
./overwatch job-enable example-daily-report off
./overwatch dashboard
```

Unlock the demo dashboard with the key from the file printed by `auth-init` and select **Synthetic replay**. In **Reports and workflows**, open each disabled schedule and select its completed run. The baseline assessment displays its stored JSON. The daily report also offers downloads. The `dashboard` command serves the fixture on its own. Ctrl+C stops the demo server. [Demo dashboard](http://127.0.0.1:8765/) · [Preview qualification](../artifacts/local-preview-schema38-qualification.json)
