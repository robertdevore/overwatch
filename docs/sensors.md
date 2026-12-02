# Enrolled sensors

The sensor receiver is an opt-in process separate from the HTTP dashboard. It listens on an explicitly selected loopback or private IPv4 interface. Deploy it behind trusted network controls or a private tunnel and run the normal collector alongside it for retention. The dashboard itself remains loopback-only.

## Enroll and connect

Generate distinct owner-only credentials for each authorized device and transfer them through an approved secure channel. Sensor agents use the native workstation adapter. On Linux x86-64 and ARM64, use the installed `bin/overwatch` command for both the receiver and the Network sensor agent. Windows x64 uses `overwatch.ps1`. [Linux installation](operations.md#linux-headless-preview) · [Windows sensor setup](#windows-sensor-preview)

```sh
umask 077
openssl rand -hex 32 > bench-sensor.token
./overwatch sensor-enroll bench-one "Bench workstation" north-lab network bench-sensor.token
./overwatch sensor-listen 127.0.0.1 18725 receiver.cert.pem receiver.key.pem
```

Use a certificate with an appropriate DNS name or IP address in its SAN and an owner-only unencrypted private key. The receiver prints its SHA-256 leaf certificate fingerprint. Verify that fingerprint independently before giving it to the sensor. For a private network, bind to the receiver's assigned private address and use the matching DNS name or IP address on the agent.

```sh
OVERWATCH_STATE="$HOME/.overwatch-bench-sensor" ./overwatch sensor-agent \
  bench-one localhost 18725 receiver-ca.pem CERTIFICATE_SHA256 bench-sensor.token network 30
```

The sensor verifies the server hostname or IP address and certificate chain and checks the explicit leaf fingerprint before sending credentials. Substitute a lowercase 64-character hex fingerprint for `CERTIFICATE_SHA256`. macOS accepts explicit Wi-Fi, Bluetooth and Network scopes. Linux and Windows native agents accept the `network` scope. Agents use a 15–120 second interval. Enroll each configured module on the receiver. A device can claim only itself as the observation subject. Label and scope are provided by the receiver operator.

The agent spools up to 32 observation batches in its private state. It retries delivery with a bounded delay, resumes after a temporary outage or device restart, and pauses new measurements when the queue reaches capacity. Persistent authorization, certificate pin, or sequence errors stop the agent and leave the queue available for operator inspection. An appended `once` argument processes one sample cycle and one pending delivery. Receiver credential rotation preserves sensor sequence and identity. Revocation is terminal for that enrollment. Backups may contain older authorization state, so review sensor enrollments and rotations before restarting a restored receiver.

On the sender, set `OVERWATCH_STATE` to the agent's state directory and run `./overwatch sensor-outbox-status` (or `.\overwatch.ps1 sensor-outbox-status` on Windows). It reads the queue locally while the agent is running or stopped. The JSON reports the pending batch count and capacity, the oldest and newest queued sequences, the next sequence, and the next sample time in Unix seconds. An empty queue has null oldest and newest sequences. An uninitialized queue has no assigned next sequence or sample time. An unavailable queue returns exit status 1. The command leaves the queue unchanged and does not expose credentials or queued measurements.

New Linux batches identify the adapter as `linux-host-v1`. Previously queued batches retain their original payload across upgrades so the receiver can recognize retries.

```sh
./overwatch sensors
./overwatch sensor-readings network
./overwatch sensor-rotate bench-one replacement.token
./overwatch sensor-revoke bench-one
```

Provide the new credential to the agent before restarting it after rotation. To renew the TLS certificate, supply the approved replacement CA and pin. Agent state is bound to the enrolled ID, receiver host and port, and module selection. Changes to those fields require a distinct queue state and, when necessary, an explicit new sensor enrollment. Status, sample quality counts, heartbeat time, reported queue depth and clock offset are available through the CLI and authenticated dashboard. A sensor is considered offline after 180 seconds without a new accepted envelope.

## Inspect sensors in the dashboard

Choose **Enrolled sensors** and open a sensor to see its authorized scope, current contact state, reported modules, software, adapter version, clock offset, queue depth, and cumulative measurement quality. The disclosure shows up to six of that sensor's latest retained observations. Use **Inspect evidence** on a reading to open its original normalized record and digest. Use **Refresh observations** to update the list while the disclosure stays open. [Dashboard inspection verification](../artifacts/sensor-dashboard-inspection.json)

## Schedule sensor diagnostics

```sh
./overwatch schedule sensor-health sensor-diagnostics 60
./overwatch job-runs sensor-health
./overwatch job-result RUN_ID
```

The owner can schedule a snapshot of retained receiver data every 5 minutes to 30 days. Each `overwatch.sensor-diagnostics/v1` receipt counts enrolled, online, offline, and revoked sensors. Per-sensor fields include the enrollment ID, last authenticated contact, reported clock offset and backlog, and accepted good and limited reading counts. A sensor with no authenticated contact has no last-seen time or reported backlog. The online and offline states use the same 180-second freshness window as the sensor registry.

The workflow reads the local registry and writes its result to private workflow history. The receipt fields above are the complete per-sensor record. Open a completed run under **Reports and workflows** in the authenticated dashboard or read the JSON receipt with the CLI. [Scheduled sensor diagnostics verification](../artifacts/scheduled-sensor-diagnostics.json)

## Install macOS sensor and receiver LaunchAgents

Use a logged-in macOS session and an installed [Overwatch.app](desktop.md). After enrolling the sensor in the receiver's state directory, use the bundled `sensor-service` helper to create the LaunchAgents and bootstrap them in your GUI session. [Apple LaunchAgents](https://developer.apple.com/library/archive/documentation/MacOSX/Conceptual/BPSystemStartup/Chapters/CreatingLaunchdJobs.html)

```sh
helper="$HOME/Applications/Overwatch.app/Contents/Resources/Overwatch/sensor-service"
domain="gui/$(id -u)"
receiver=$("$helper" receiver bench-receiver 127.0.0.1 18725 receiver.cert.pem receiver.key.pem)
launchctl bootstrap "$domain" "$receiver"
agent=$("$helper" agent bench-one 127.0.0.1 18725 receiver-ca.pem CERTIFICATE_SHA256 bench-sensor.token network 30)
launchctl bootstrap "$domain" "$agent"
```

LaunchAgent files under `~/Library/LaunchAgents` start their jobs at login and reference the local key and token files. The receiver defaults to `~/Library/Application Support/Overwatch` and each agent to a separate folder under `~/Library/Application Support/Overwatch Sensors`. Use `--state DIRECTORY` before the role to reuse a prior state directory. Use `--directory DIRECTORY` to stage the files elsewhere for explicit loading. The receiver fingerprint can be checked independently with `openssl x509 -in receiver.cert.pem -outform DER | shasum -a 256`.

Use `launchctl print "$domain/local.overwatch.receiver.bench-receiver"` or `launchctl print "$domain/local.overwatch.sensor.bench-one"` to inspect the jobs. Stop them with `launchctl bootout` and the same domain-qualified label before replacing the application or changing the LaunchAgent files. A rejected agent stops for review during the current session. Network collection passed launchd qualification. LaunchAgent Wi-Fi and Bluetooth permissions still need hands-on verification.

## Install a Linux receiver user service

From an installed bundle, generate the receiver unit with its bind address, TLS certificate and owner-only private key. Use loopback for a receiver on the same host as the agent. For remote authorized sensors, choose the receiver's assigned private IPv4 address and use a certificate that covers the address or hostname that the agents connect to.

```sh
bin="${XDG_DATA_HOME:-$HOME/.local/share}/overwatch/bin"
"$bin/overwatch-sensor-service" --receiver 127.0.0.1 18725 receiver.cert.pem receiver.key.pem
systemctl --user daemon-reload
systemctl --user enable --now overwatch-receiver.service
systemctl --user status overwatch-receiver.service
```

The receiver logs its certificate fingerprint to the user journal. Read it with `journalctl --user -u overwatch-receiver.service` and verify it independently before configuring an agent. The receiver uses the default workstation state directory. Pass `--state` to reuse an existing receiver database elsewhere, and use the same state for enrollment, revocation and dashboard commands. Keep each agent's outbox in a separate directory. Stop a foreground receiver before starting the service on its port. Stop and disable `overwatch-receiver.service` before replacing or removing the generated unit, then run `systemctl --user daemon-reload`.

## Install a Linux sensor user service

After enrollment, run the helper from a stable [Linux application installation](operations.md#linux-headless-preview). A systemd user manager must be available. Use the same receiver identity and owner-only credential as for a foreground agent.

```sh
bin="${XDG_DATA_HOME:-$HOME/.local/share}/overwatch/bin"
"$bin/overwatch-sensor-service" bench-one receiver.example.internal 18725 \
  receiver-ca.pem CERTIFICATE_SHA256 bench-sensor.token 30
systemctl --user daemon-reload
systemctl --user enable --now overwatch-sensor-bench-one.service
systemctl --user status overwatch-sensor-bench-one.service
```

The helper creates the unit under `$XDG_CONFIG_HOME/systemd/user` or `$HOME/.config/systemd/user` and prints its path. The unit references the credential file. State defaults to `$XDG_STATE_HOME/overwatch-sensors/bench-one` or `$HOME/.local/state/overwatch-sensors/bench-one`. To continue an existing foreground agent, stop it and pass its state directory with `--state`. Stop the service before upgrading the application or changing its credentials.

The agent handles transient reconnects. A credential rejection or pin mismatch leaves the systemd service stopped for review. To uninstall the service or replace its generated configuration, first run `systemctl --user disable --now overwatch-sensor-bench-one.service`. Move the unit out of the user unit directory and run `systemctl --user daemon-reload`. Keep the sensor state directory if you need its queue. [systemd user service behavior](https://www.freedesktop.org/software/systemd/man/latest/systemd.service.html)

## Windows sensor preview

Use PowerShell 7.2 or newer in the extracted or installed x64 bundle. To generate a token, select a new owner-only credential directory with an existing parent. `sensor-token-init` prints the token file path. Then select the workstation or receiver state before enrolling the sensor.

```powershell
$env:OVERWATCH_STATE = Join-Path $env:LOCALAPPDATA 'Overwatch Sensor Credentials'
$token = .\overwatch.ps1 sensor-token-init
$env:OVERWATCH_STATE = Join-Path $env:LOCALAPPDATA 'Overwatch'
.\overwatch.ps1 sensor-enroll bench-one 'Bench workstation' north-lab network $token
.\overwatch.ps1 sensor-listen 127.0.0.1 18725 receiver.cert.pem receiver.key.pem
```

The PowerShell launcher checks the ACLs of the token and TLS private key. Store those files under owner-only access. In the sender's PowerShell session, set `OVERWATCH_STATE` to a separate sensor outbox directory and pass the approved CA, pin and credential to `sensor-agent ID HOST PORT CA_PEM CERT_SHA256 TOKEN_FILE network SECONDS`. Append `once` for a single cycle. For a cooperative stop of a continuous agent, set `OVERWATCH_STOP_FILE` to a fresh absolute path in the agent's private state before starting it, then create that file from a second session. Windows batches identify the native adapter as `windows-host-v1`.

### Install Windows sensor and receiver tasks

From the installed Windows bundle, register the receiver under the current Windows account. Use the same receiver state as enrollment. Stop any foreground listener before starting the task on the same address and port.

```powershell
$receiver = .\install-sensor-task.ps1 -Receiver -Id bench-receiver -Address 127.0.0.1 `
    -Port 18725 -Certificate receiver.cert.pem -Credential receiver.key.pem
Enable-ScheduledTask -TaskName $receiver
Start-ScheduledTask -TaskName $receiver
```

On the sender, replace `CERTIFICATE_SHA256` with the lowercase SHA-256 fingerprint of the receiver's DER-encoded certificate and use the approved receiver address, CA and token file.

```powershell
$agent = .\install-sensor-task.ps1 -Agent -Id bench-one -Address 127.0.0.1 `
    -Port 18725 -Certificate receiver-ca.pem -Credential bench-sensor.token `
    -Pin CERTIFICATE_SHA256 -Interval 30
Enable-ScheduledTask -TaskName $agent
Start-ScheduledTask -TaskName $agent
```

Tasks are registered disabled. Once enabled, each task starts on the account's next sign-in and runs with limited privileges in its interactive session. The receiver defaults to `%LOCALAPPDATA%\Overwatch` and the agent defaults to `%LOCALAPPDATA%\Overwatch Sensor bench-one`. Pass `-State` to use an existing role-specific directory. Use paths without percent signs because Task Scheduler expands environment references. Tasks reference the credential files by path. Credential rejection and certificate pin mismatch stop the agent until an operator starts it again. [Microsoft Task Scheduler settings](https://learn.microsoft.com/en-us/powershell/module/scheduledtasks/new-scheduledtasksettingsset?view=windowsserver2025-ps)

For a cooperative agent stop, create an empty `sensor-stop` file in its state directory. Remove it before deliberately restarting the agent. Use `Stop-ScheduledTask -TaskName $receiver` to stop the receiver and release the listener. To remove a task, disable it with `Disable-ScheduledTask`, stop any running instance, then run `Unregister-ScheduledTask`. Keep the state directory to retain the queue or received evidence.

## Wire protocol v1

Transport uses TLS 1.3. Each connection carries one newline-terminated JSON request and one JSON response. A frame is limited to 8,192 bytes and four reads. Send canonical ASCII JSON for protocol identifiers and measurements. Persistent TCP sessions and pipelining are outside this protocol. Bearer credentials are never persisted by the receiver or logged by the protocol handlers.

| Request field | Contract |
|---|---|
| `version` | Integer `1` |
| `id` | Explicitly enrolled sensor identifier |
| `token` | Per-sensor 32-byte random credential encoded as lowercase hex |
| `sequence` | Positive integer. Start at 1 and advance by one per accepted envelope. |
| `sent_at` | Current sender time in Unix seconds. Refresh this field on retry. |
| `payload` | Fixed object containing `adapter`, `software`, `modules`, `queue_depth` and `observations` |
| `pending_after_head` | Optional integer from 0 to 31. Counts other queued batches when the sender submits the head batch. Use only after the receiver advertises support. |

The payload identifies adapter and software versions, declares a subset of the enrolled module scope, and carries the original queue depth from 0 to 32. Each observation has `module`, `subject`, `metric`, `unit`, `ts`, `value` and `quality`. Submit at most four observations or an empty array for a heartbeat. The subject must equal the enrolled sensor ID. Unsupported measurement types and wrong-series subjects reject the entire batch. Authenticated observations older than one week expire without being stored and are counted in the acknowledgement.

The receiver reports `accepted` or `duplicate` with the acknowledged sequence and authorized modules. A duplicate must repeat the last acknowledged sequence with the same payload. Update `sent_at` when retrying and preserve the payload. Out-of-order or changed retries return `sequence-conflict`. The receiver checks authorization inside the ingestion transaction, protects retries using the payload digest and atomically updates records and sequence. Batches that arrive faster than one new envelope per sensor per second return `busy`. The receiver rejects wall clock skew greater than 120 seconds and returns its current time on a `clock-skew` response. An `accepted` result reports the number of observations stored and expired.

A receiver that supports delivery-time queue reporting sets `accepts_pending_after_head` to `true` on accepted and duplicate acknowledgements. Continuous agents then include `pending_after_head` with the next delivery. The receiver records this count on a newly accepted batch. Earlier senders still report the depth saved in the payload. The delivery-time field is outside the payload digest. Duplicates leave receiver state unchanged. An agent that receives `invalid` for an extended request retries that same sequence and payload once in the original format. [Queue recovery verification](../artifacts/sensor-backlog-reporting.json)

On Intel macOS, a connected native Network sensor buffered 12 measurements while its loopback TLS receiver was down for 195.37 seconds. After restart the same sender drained the queue in 95.63 seconds. The receiver retained each queued measurement once, resolved the outage alert, and verified all 21 retained digests. Run the isolated fixture with `python3 tests/sensor_backlog.py --native-outage-seconds 195`. [Native receiver outage receipt](../artifacts/sensor-backlog-reporting.json)

Run `python3 tests/sensor_backlog.py --lost-ack` to drop the first reply after the pinned TLS receiver commits. The same running sender resubmits the original sequence and payload. The receiver acknowledges the duplicate, and the sender clears its oldest queued batch after that acknowledgement. The fixture verifies that the receiver's retained observations stay identical through the retry. [Lost acknowledgement verification](../artifacts/sensor-backlog-reporting.json)

An installed Debian 12 x86-64 sender reached the packaged Intel macOS receiver over an isolated QEMU virtual link with pinned TLS. The sender first buffered one native Network observation while the receiver was down. After the receiver started, it accepted sequence 1 and verified the observation digest. The sender's private outbox drained. A second physical sensor host remains unverified. [Cross-platform virtual transport receipt](../artifacts/sensor-backlog-reporting.json)

The receiver handles one connection at a time. Each stream uses 1.5-second read and write operation timeouts. Use network ACLs for trusted device subnets and keep the listener off public interfaces. The macOS suite qualifies local TLS. The Linux suite qualifies private IPv4 TLS across isolated network namespaces on x86-64 and ARM64. Physical multi-host deployments, Raspberry Pi hardware, ESP32, router integrations, dedicated appliances and SDR sensors still need qualification. [Linux sensor verification](verification.md#linux-sensor-transport-checkpoint)

Use [availability rules](alerts.md#monitor-expected-availability) to receive an in-app alert when a previously contacted sensor misses its configured interval. Run a collector against the same receiver state directory so it can evaluate elapsed contact time.
