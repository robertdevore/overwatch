# Operation

## Dependencies and state

Use Kujo 1.10.0, a POSIX shell, SQLite CLI for restore, and Apple Command Line Tools for native collection. The launcher checks the runtime and private state permissions. Build the adapter after a checkout or adapter upgrade. The same launcher serves the desktop-oriented command center and supports headless operation. Use the [native desktop bundle](desktop.md) for local macOS installation. Developer ID signing and notarization remain unqualified.

| Setting | Default | Contract |
|---|---|---|
| `OVERWATCH_STATE` | `.state` in the checkout | Separate owner-only directory with mode 700. Relative paths resolve from the invoking directory. Put persistent state outside the checkout before upgrading. |
| `OVERWATCH_PORT` | `8754` | TCP port 1024–65535. Listener always uses IPv4 loopback. |
| `OVERWATCH_RETENTION_DAYS` | `30` | Age since ingestion, 1–365 days. The collector applies it on start and about hourly. |
| `OVERWATCH_LOG_LEVEL` | `info` | Workstation diagnostic severity floor. Use `debug`, `info`, `warn` or `error`. |

Use separate state directories for real operations and demos when practical. Replay measurements also carry a distinct source in a shared database. A module starts collecting on its next due cycle once enabled. Once disabled, no new runs are initiated and in-flight adapter results are rejected at ingest. The inherited time limit is ten seconds for Bluetooth and seven seconds for Wi-Fi and Network. Module failure and missing observations appear as separate health states.

Overwatch groups repeated findings by series and correlates alerts around shared upstream infrastructure. The default five-minute cooldown begins at resolution. For thresholds, hysteresis, suppression, escalation and the decision history, see [alert lifecycle](alerts.md).

The collector takes an SQLite claim for each scheduled sample, calls the fixed adapter command, validates the bounded output, then updates health. Repeat attempts follow the configured interval. A stalled collector is shown as stale after the freshness deadline. Retained health transitions show the last reported adapter outcomes.

## CLI

| Command | Behavior |
|---|---|
| `init`, `version`, `help` | Initialize and migrate the database, print version, or show usage |
| `auth-init` | Create a private dashboard key once and report its path |
| `start` | Run dashboard and collector in the foreground with coordinated shutdown |
| `stop [PID]` | Request shutdown of a headless `start` in the selected workstation state |
| `dashboard`, `collect [once]` | Run one service or a single due collection pass |
| `status` | Show current module and database status using the normal initialization path |
| `doctor` | Check the existing SQLite database, including committed WAL pages, without migrating it |
| `config-validate` | Check workstation port, dashboard concurrency, storage, retention and logging settings without opening state |
| `module ID enable\|disable SECONDS` | Configure a writable module and interval of 15–3,600 seconds |
| `radio` | Inspect RTL-SDR and Airspy USB candidate counts on macOS and Linux |
| `inventory AUTHORIZED_PRIVATE_IPV4_CIDR` | Read OS-cached neighbors on macOS or Linux in the supplied RFC 1918 prefix, with prefix lengths 16–32. This command sends no discovery packets and does not retain entries. |
| `assets`, `register ID LABEL CATEGORY SCOPE` | List or record operator-authorized equipment |
| `observations [MODULE]` | Show the first 250 retained local readings |
| `demo` | Load deterministic synthetic replay into the selected state database |
| `report`, `synthetic-report` | Generate JSON aggregates and evidence-linked findings |
| `alert-history SOURCE [UNTIL]` | List recorded alert decisions at an optional cutoff |
| `asset ID [UNTIL]`, `asset-revise ID PATCH.json`, `asset-evidence ID ACTION DIGEST REASON` | Inspect or correct the [asset registry and its evidence](registry.md) |
| `alerts SOURCE`, `alert ID STATE` | List in-app alert groups and acknowledge or resolve them |
| `alert-policy [MODULE enable\|disable COOLDOWN_SECONDS]` | List alert policy or update one module policy |
| `finding ID STATE` | Set open, acknowledged, resolved, dismissed or false-positive disposition |
| `finding-note ID TEXT`, `finding-link ID DIGEST` | Append an analyst note or link a retained observation from the same data source |
| `finding-reviews ID`, `finding-replay ID` | Inspect review history and reproduce the stored detector result |
| `timeline SOURCE [SINCE UNTIL]` | Display retained intelligence and configuration events. Use Unix seconds for range boundaries. |
| `evidence DIGEST`, `verify` | Inspect one record or validate the normalized payloads and indexed values |
| `retain DAYS` | Apply the specified 1–365 day retention policy immediately |
| `retain-preview DAYS` | Count raw observations and primary findings that would expire during the specified retention pass |
| `module-retention --effective` | Show workstation retention ceilings and effective per-module limits |
| `backup PATH`, `restore PATH` | Write a fresh snapshot or restore into a fresh private state directory |
| `exchange SOURCE`, `exchange-verify PATH` | Create a redacted summary envelope or inspect its integrity and schema |

Successful data commands emit JSON. Failed validation, rejected mutations and storage errors return nonzero. Asset categories are computer, router, access-point, sensor, peripheral, receiver and other. An assigned asset ID or scope label records the operator's declaration. The inventory command has its own explicit network boundary and does not match assets to cached entries.

From another terminal, run `overwatch stop` with the same `OVERWATCH_STATE`. On Windows, use `pwsh -File ./overwatch.ps1 stop`. A successful request waits for the supervised run to finish. If several headless starts share that state, the command returns their supervisor-launcher PIDs and requires an explicit one. For a workstation started by an earlier launcher, stop it from its original terminal. Use the window's close control for desktop sessions and the service manager for installed sensor services. [Workstation stop verification](../artifacts/workstation-stop.json)

Run `./overwatch config-validate` before starting with changed environment settings. On Windows, use `pwsh -File ./overwatch.ps1 config-validate`. Success reports the effective values and defaults as `overwatch.config-validation/v1`. Failure returns a nonzero exit code with setting names and supported ranges or choices. Rejected values are omitted. The check works without an initialized state directory or dashboard key. The dashboard rejects invalid ports before opening the database, and the collector reports invalid retention configuration before its first collection pass. [Storage limits](storage.md#retention-and-archival) · [Configuration verification](../artifacts/workstation-config-validation.json)

Set `OVERWATCH_DASHBOARD_MAX_IN_FLIGHT` in the launcher environment to limit concurrent dashboard HTTP requests. It defaults to 12 and accepts integers from 8 to 32. The default accommodates the browser's parallel dashboard and archive reads. The setting takes effect when the dashboard starts. Stream-capable runtimes reserve capacity for ordinary requests so a long-lived event stream can coexist with dashboard reads.

Use `./overwatch network-configuration` to view current macOS or Linux link flags, addresses, prefix lengths, configured defaults, and the primary DNS settings. The command can run before database initialization. In the dashboard, open **Network**, then **Local network configuration**.

Turn redacted change history on or off with `./overwatch network-configuration-history on` or `./overwatch network-configuration-history off`. An enabled Network module and the continuous collector are required.

Use `./overwatch network-routes` or open **Routing table** within **Local network configuration** to inspect the current routing table. Linux exposes the main IPv4 and IPv6 routing table.

Use `./overwatch dns-configuration` or open **DNS resolvers** within **Local network configuration** to view the local system's resolver settings.

Use `./overwatch dns-health` or open **DNS health** within **Local network configuration** to see the optional resolver probe. Authorize an exact target with `./overwatch dns-health authorize RESOLVER_IP PORT ABSOLUTE_NAME A` or select `AAAA` for an IPv6 address answer. The name ends in a dot. An enabled Network module and the continuous collector are required. Remove the probe with `./overwatch dns-health disable`.

Use `./overwatch icmp-health` or open **Latency and packet loss** within **Local network configuration** to see the optional echo probe. Authorize one target with `./overwatch icmp-health authorize TARGET_IP REQUESTS`, using a request count of 3, 4, or 5. The enabled Network module controls the interval. Remove the probe with `./overwatch icmp-health disable`.

## Backup, upgrade and restore

```sh
mkdir -m 700 "$HOME/overwatch-backups"
./overwatch backup "$HOME/overwatch-backups/workstation.sqlite"
OVERWATCH_STATE="$HOME/overwatch-restored" ./overwatch restore "$HOME/overwatch-backups/workstation.sqlite"
OVERWATCH_STATE="$HOME/overwatch-restored" ./overwatch auth-init
```

Backups include authorized history and the asset registry. Restrict folder access and use an encrypted volume when needed. The snapshot excludes the dashboard key. For scheduled snapshots, verified receipts and archive controls, see [storage maintenance](storage.md). Use backups produced by your own installation. Restore validates SQLite and checks normalized record digests before accepting the new directory. The original installation remains intact. For an upgrade, stop the services, take a backup, update the checkout, rebuild the native adapter and initialize against the existing state directory. To uninstall, stop the services and remove the checkout. Keep or remove the state and backups under your retention policy.

## Troubleshooting

- **Adapter unavailable**. Build the native helper on macOS and verify `./overwatch radio` can launch it.
- **Wi-Fi signal unavailable**. Ensure the Mac is associated and Wi-Fi is enabled. The adapter skips values the interface does not expose.
- **Bluetooth unavailable**. Check Bluetooth power and System Settings permission for the adapter or launching terminal. Collection can remain disabled.
- **HTTP 401**. Use the exact IPv4 loopback URL and the key from the corresponding state directory.
- **Storage unavailable**. Check disk space and directory permissions. Run `doctor` and `verify`. Restore into a fresh directory from a known backup if needed.


## Linux headless preview

On Linux x86-64 or ARM64, install Kujo 1.10.0, a C compiler, Python 3 for qualification, and the SQLite CLI for backup and restore. Run `./scripts/build-native` for a source checkout. Run `./overwatch capabilities` or open **Workstation diagnostics** for the current adapter's support and requirements. [Kujo v1.10.0 releases](https://github.com/kujolang/kujo/releases/tag/v1.10.0)

The released Kujo 1.10.0 Linux ARM64 binary requires glibc 2.39. For older systems such as Debian 12 ARM64, use a Kujo runtime built against a compatible glibc.

Run `scripts/package-linux PATH.tar.gz` with a native Kujo runtime on `PATH` and `readelf` from binutils. Packaging checks that the runtime and adapter match the host ELF target and that the runtime uses standard dynamic library lookup. Set `OVERWATCH_PACKAGE_KUJO_NOTICES` to the directory containing the runtime's `LICENSE` and `THIRD_PARTY_NOTICES.md` when they are stored separately. Include `OPENSSL-LICENSE` and `DBUS-LICENSE` for source-built runtimes containing those components. Verify the archive's SHA-256 against its build receipt before extracting it. Use `python3 tests/linux_install.py EXTRACTED_DIRECTORY --stream` to require live events through a stream-capable installed package.

The optimized stream-enabled x86-64 headless bundle was qualified on Debian 12. Its bundled Kujo runtime uses the system OpenSSL 3 and zlib libraries. See the [Linux package qualification receipt](../artifacts/linux-stream-package.json) for the runtime and archive hashes and the checks performed.

The headless x86-64 archive built from `ea0d9d0` passed install, upgrade, rollback and authenticated replay in a local Debian 12 QEMU guest. Its bundled CLI passed persistent event delivery and the native loopback sensor test that checks the sender queue after a lost acknowledgement. The guest check covers the x86-64 headless package. [Current Linux package receipt](../artifacts/linux-stream-package.json)

The ARM64 archive built from `d5b76e4` passed native adapter startup, private installation, 36 verified replay observations and authenticated persistent delivery in a Debian 12 ARM64 QEMU guest. The installed CLI also verified that an uninitialized sensor outbox can be inspected without creating either database. [Current ARM64 package receipt](../artifacts/linux-arm64-stream-package.json)

To qualify a stream-enabled bundle on the hosted x64 and ARM64 runners, choose **Run workflow** under **Linux network qualification** and enable **stream**. That mode builds the pinned Kujo source with the locked dependencies and requires authenticated live events in the API, installed headless launcher, and installed WebKitGTK desktop. The successful archives have a `-stream` suffix. Ordinary pushes still exercise the released runtime.

Extract the archive for your architecture and run the included installer with your regular user account. It uses GNU coreutils and prints the installed command path. The default application directory is `$XDG_DATA_HOME/overwatch` or `$HOME/.local/share/overwatch`. Pass a destination as an optional argument to choose another directory.

Run the installed `overwatch demo-workspace` command with OpenSSL on PATH to start the [isolated browser demonstration](../README.md#isolated-demonstration).

```sh
./overwatch-linux/install.sh
app="${XDG_DATA_HOME:-$HOME/.local/share}/overwatch/bin/overwatch"
"$app" auth-init
"$app" init
"$app" start
```

Open the loopback URL and use the key from the path printed by `auth-init`. Kujo generates this key using operating-system randomness. Run `"$app" demo` to load the synthetic replay. The packaged launcher keeps private state at `$XDG_STATE_HOME/overwatch` or `$HOME/.local/state/overwatch` by default. You can also run `overwatch-linux/bin/overwatch` directly from the extracted archive.

For a graphical session, close the headless service and launch the [GTK desktop preview](desktop.md#linux-gtk-desktop-preview) from the same bundle.

For an enrolled monitoring host, use the [Linux sensor user service](sensors.md#install-a-linux-sensor-user-service) with its own outbox directory.

Stop Overwatch before changing versions. From the new archive, run `./overwatch-linux/install.sh --upgrade` with the same optional destination. Upgrade verifies and stages the bundle, then retains the old application in the sibling directory ending in `.previous`. `./overwatch-linux/install.sh --rollback` restores that copy. Check schema compatibility before rolling back an application after a database migration. Move the previous copy out of the way before the next upgrade. To uninstall, stop Overwatch, remove its [application menu entry](desktop.md#linux-gtk-desktop-preview) if registered, and remove the application directory and any `.previous` copy you no longer need. Keep the separate state directory to preserve your history and configuration.

If a forced termination leaves the empty `.install-lock` sibling directory, confirm the installer has stopped before removing that directory with `rmdir`. Keep any retained `.overwatch-install.*` directories until you have verified that the current and previous applications are recoverable.

The experimental Linux adapter reads eligible interface names, IPv4 and IPv6 addresses and prefixes, link flags, and 64-bit receive and transmit counters. Counter files are sampled separately and unavailable counters leave throughput unsampled. This adapter reads operating-system metadata without sending probes. The collector also samples host and process CPU, memory, and state filesystem capacity. The Network view also reads the main routing table, default gateways, and the resolver file. Authorized probes require BIND `dig` and iputils `ping` at `/usr/bin/dig` and `/usr/bin/ping`. On Ubuntu, install `bind9-dnsutils` and `iputils-ping`. Echo socket permissions follow the host's iputils and kernel configuration. Wi-Fi, Bluetooth, and radio require further adapter work. [Linux kernel interface statistics](https://docs.kernel.org/networking/statistics.html)

## Windows headless preview

Use PowerShell 7.2 or newer on Windows x64. Extract the Windows preview ZIP and open PowerShell in the extracted directory. The ZIP includes Kujo 1.10.0. For a source checkout, place the Windows Kujo 1.10.0 executable on your PATH and run `scripts/build-windows.ps1` with the Visual Studio x64 C++ tools and Windows SDK installed. [Kujo release](https://github.com/kujolang/kujo/releases/tag/v1.10.0)

```powershell
.\overwatch.ps1 auth-init
.\overwatch.ps1 demo
.\overwatch.ps1 start
```

Open the loopback URL printed by the dashboard and enter the key from the path printed by `auth-init`. The default state directory is `%LOCALAPPDATA%\Overwatch`. To use another directory, set `OVERWATCH_STATE` to a new or owner-only folder on a local drive and create its parent first. Overwatch applies a private ACL to new state directories and rejects reparse points. Use `.\overwatch.ps1 help` for the supported local commands.

The preview includes a read-only local dashboard, synthetic replay and evidence verification. The dashboard displays current module settings and health results. Configure Network collection and probes through PowerShell. Dashboard changes need Windows routed request-body support in Kujo. Run `.\overwatch.ps1 demo` from PowerShell to load the synthetic fixture. The Network view and `.\overwatch.ps1 network-configuration` read current interface state, IPv4 and IPv6 addresses and prefixes. Windows labels interfaces by their current OS index, such as `if-12`. Use `.\overwatch.ps1 network-routes` or **Routing table** to read current Windows IPv4 and IPv6 routes. The network configuration summary also shows default gateways and DNS settings. Use `.\overwatch.ps1 dns-configuration` or **DNS resolvers** for per-interface server and suffix lists. Passive Network collection starts disabled. Enable it from another PowerShell window.

```powershell
.\overwatch.ps1 module network enable 15
```

`start` runs the dashboard and collector together. Press Ctrl+C to stop both. The collector gets up to ten seconds to finish its current work. If either process exits early, the supervisor stops the other and returns an error. For unattended shutdown, set `OVERWATCH_STOP_FILE` to a fresh absolute path inside the private state directory before launch and create that file to stop both processes. [Windows job objects](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects)

Use `.\overwatch.ps1 dashboard` or `.\overwatch.ps1 collect` to run either service by itself, and `.\overwatch.ps1 collect once` for a single due poll. Use `.\overwatch.ps1 module-interface network auto` for all eligible interfaces, or replace `auto` with a current label from `module-interfaces network`. A continuous collector also samples CPU, memory and state-volume usage for [Workstation diagnostics](diagnostics.md).

Run `.\overwatch.ps1 icmp-health authorize TARGET_IP REQUESTS` for one authorized literal IP and 3 to 5 echo requests. The enabled Network module sets the interval. A Windows link-local IPv6 target needs a numeric interface suffix such as `%12`, which corresponds to interface `if-12`. Use `.\overwatch.ps1 icmp-health` to read the current series and results. Configure an interruption alert with `.\overwatch.ps1 availability icmp SERIES COUNT RANK`, where count is 2 to 10 missed batches and rank is 0 to 4. Use `.\overwatch.ps1 availability-disable icmp SERIES` to remove the alert, or `.\overwatch.ps1 icmp-health disable` to stop the probe.

Run `.\overwatch.ps1 dns-health authorize RESOLVER_IP PORT ABSOLUTE_NAME A` to measure one authorized DNS resolver. Use `AAAA` for an IPv6 address answer. Enter a name ending in a dot. The enabled Network module sets the interval. Use `.\overwatch.ps1 dns-health` to read the latest result and `.\overwatch.ps1 dns-health disable` to stop the probe.

The optional [Windows desktop package](desktop.md#windows-x64-desktop-preview) opens the same command center in a native window. Windows wireless collection remains open.

For a separate enrolled sensor or receiver, use the [Windows TLS sensor commands](sensors.md#windows-sensor-preview) or [register per-user tasks](sensors.md#install-windows-sensor-and-receiver-tasks). Use distinct agent and receiver state directories.

To build the ZIP, compile the adapter and supervisor with `scripts/build-windows.ps1`, then run `scripts/package-windows.ps1` with a new ZIP path, the Kujo executable and the directory containing its release notices.
