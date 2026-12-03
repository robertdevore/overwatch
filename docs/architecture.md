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

The macOS adapter owns framework access and bounded transport. Its process accepts one fixed module mode and emits a compact JSON envelope with a status and, for observation modes, up to eight typed Wi-Fi readings or one typed Bluetooth aggregate or network reading. The local Bluetooth poll can also return up to 16 exact matches against an explicit registry supplied over standard input. The collector limits command execution time and output, accepts a fixed module set, and never evaluates collected text as a command. The same observation service validates values, enforces source and subject rules, and writes measurements and findings in one immediate transaction. SQLite WAL and a busy timeout support concurrent reads and writes. The schema version is in `PRAGMA user_version`.

An adapter extension should expose permissions and acquisition failure, pass measurements with explicit units, define a validation rule, and qualify both supported and unavailable cases on the target OS. Its service must retain source provenance. Define a different source or sensor identity before connecting a remote collector. The optional [sensor receiver](sensors.md) authenticates enrolled installations, scopes modules, bounds buffered delivery, rejects duplicate batches and validates clocks before ingestion.

## Observations and findings

| Record | Meaning |
|---|---|
| Measurement | Normalized timestamp, module, metric, unit, value, quality, source, sensor and subject |
| Baseline | Up to 32 preceding good samples from the same series. Default window is seven days with five minimum. Operators can approve [versioned policies](baselines.md). |
| Finding | A baseline deviation or [configured threshold crossing](alerts.md) with a method version and linked evidence |
| Alert decision | A source-scoped record of in-app grouping, severity escalation, suppression or operator disposition |
| Related deviation | A same-source finding linked by timing, subject or explicitly registered infrastructure dependencies in the [configured window](correlation.md) |
| Alert group | An unresolved in-app alert counts related deviations in its series or compatible downstream symptoms with a recorded upstream dependency |
| Review state | Append-only analyst dispositions, notes and same-source evidence links. Dispositions include open, acknowledged, resolved, dismissed and false-positive. |

The rolling detector uses the sample mean and sample standard deviation with Bessel's correction. It finds an absolute deviation at or above the greater of three standard deviations and a unit-specific floor. Floors are 8 dBm, 25 ms or Mbps, and 1 for other tracked measurements. A prior flagged reading is skipped during baseline selection. Channel is categorical and omitted from this detector.

The rolling baseline detector assigns advisory severity. Threshold and availability findings inherit severity from the rule priority in effect when the finding was recorded. These methods assign limited confidence because they evaluate recorded measurements without confirming a cause. Finding review explains the recorded severity and confidence and displays the detector's suggested next check. Sample quality, evidence completeness and operational impact depend on the adapter and environment. Local Wi-Fi metrics are associated-link readings without a stable access point identity. Switching access points can change the series, so review the current link and compare with independent evidence. A coincident change may support an investigation. Establishing causation requires verification outside this engine. Synthetic test outcomes do not establish real-world sensitivity, specificity or false-positive rates.

Historical playback applies a measurement-time range and, for live observations, includes only records already ingested at the cutoff. Synthetic scenarios use fixture time for observations and findings. Analyst reviews use the workstation clock in both modes. A marker identifies findings with later review activity. The event timeline shows finding creation, review actions, and retained workstation configuration and reported health transitions. Playback hides live collection controls and the current alert list. The [asset registry](registry.md) and [topology view](topology.md) show retained registry, dependency and router evidence through the cutoff. The [alert decision history](alerts.md) shows recorded group actions and suppression through the cutoff.

Finding reproduction uses the same versioned detector and the persisted ordered list of baseline digests. It checks normalized records, enforces matching series and chronology, and compares the computed statistics and threshold against the finding. The result distinguishes reproduced analysis, expired baseline records, and contradictory evidence. This confirms arithmetic from the selected samples. The digest checks do not establish physical accuracy or independently authenticate the stored finding.

Schema 3 adds indexed review history and timeline queries. It backfills retained legacy finding transitions from audit. If a legacy finding's disposition differs from the last retained transition, migration records the known current value at migration time. Transitions already removed by retention cannot be reconstructed.

## Data lifecycle

Observations are deduplicated by SHA-256 of their normalized JSON bytes. Verification also compares the indexed fields to the payload. Digests are unkeyed integrity checks. They do not authenticate collection origin or prevent a writer with database access from replacing both payload and digest.

The collector deletes observations older than the configured ingestion age or outside a recent sequence window of about 100,000. The database targets a 16,384-page cap. Findings cascade with their primary observation. The audit table records module changes, registrations, finding review and alert changes. Retention also prunes old audit receipts and caps their recent sequence window at about 10,000. The [storage maintenance workflow](storage.md) archives hourly and daily aggregates and rotates verified local backups. Continuous production deployment and encrypted remote replication still need qualification.

## Module intelligence modes

The dashboard's Collection modules section and `overwatch module-intelligence ID MODE` set how future measurements are analyzed. Mode applies to a module across local, sensor, router and synthetic sources. Collection, storage and source authorization continue under their existing settings. All modes evaluate configured threshold and availability rules for eligible measurements.

| Mode | Automatic processing |
|---|---|
| `full` | Rolling deviations, eligible correlation links and upstream alert grouping. This is the upgrade default. |
| `deviation` | Rolling deviations and independent findings. |
| `rules` | Configured thresholds and availability rules only. |

New correlations use peers whose modules currently use `full`. Re-enabling a module allows its retained eligible findings to participate within the configured lookback. Mode changes leave saved findings, replay evidence and already recorded correlations available under retention. Analysis resumes with newly ingested measurements. The local operational timeline records changes by module.

## Observation types by module

Open **Collection modules → Observation types** to inspect the supported normalized metrics. Save an explicit selection, or choose **Use all supported types** to follow the installed catalog. The CLI also supports reviewing and setting the selection.

```sh
./overwatch module-observations
./overwatch module-observations wifi signal noise
./overwatch module-observations wifi all
```

The allowlist applies at ingest to new normalized observations from the workstation, enrolled sensors, configured routers and synthetic replay. Adapter polling, enrollment authorization and raw input validation still apply. An empty selection stores no new observations for the module. Existing observations remain available under retention. Router snapshots remain governed by router configuration and snapshot retention. Synthetic spectrum replay reads its separate fixture.

When a monitor's measurement type is excluded, its status is **paused-by-policy**. Pending Bluetooth and gateway miss sequences are cleared when their measurement types are disabled. An already-open alert retains its recorded history and waits for a permitted recovery observation. Sensor batches acknowledge filtered readings separately from stored readings.

## Native adapter poll limits

Local Wi-Fi, Bluetooth and network modules support independent subprocess deadlines and captured output limits. In **Collection modules**, expand **Adapter poll limits** for the module. Blank fields use the built-in limits. Bluetooth inherits 10,000 ms. Explicit time limits remain 250–7,000 ms. The CLI accepts milliseconds and bytes.

```sh
./overwatch module-poll-limits wifi 2500 2048
./overwatch module-poll-limits wifi inherit inherit
```

The deadline can be 250–7,000 ms. Output can be 256–4,096 bytes for Wi-Fi and network, or 256–8,192 bytes for Bluetooth. Each poll reads its limits when it is claimed. An exceeded limit has a distinct module health state and warning code, and the collector continues to the next module. A truncated response yields no observations from that poll.

These controls apply to the local collector's native polls. Enrolled sensor agents, router HTTPS requests and the standalone radio probe have separate acquisition limits.

## Collection interface selection

Choose a specific local Wi-Fi or network interface under **Collection modules → Collection interface**. Discovery returns up to 32 interface names. Wi-Fi uses CoreWLAN and network discovery reads local non-loopback interface records. The CLI can persist a named interface while it is unplugged.

```sh
./overwatch module-interfaces wifi
./overwatch module-interface wifi en0
./overwatch module-interface wifi auto
```

Explicit selections use the version 1 native adapter response with the requested interface name. An unavailable interface produces a distinct health status. The collector discards a result if the selection changes before its ingest transaction. Explicit selections write to an `if-<name>` subject, preserving separate history and baselines from other interfaces and the automatic `workstation` series. Wi-Fi diagnostics exposes these as distinct links. A selected network interface yields a count of zero or one using the same active IPv4 or IPv6 rule as the aggregate. Automatic mode uses the existing CoreWLAN default Wi-Fi interface or the aggregate network measurement.

## Wireless identity collection

In **Collection modules**, set **Identity collection** independently for Wi-Fi and Bluetooth. **Authorized devices** applies existing access point bindings and registered Bluetooth equipment allowlists. **Aggregate only** keeps associated link measurements and Bluetooth advertisement counts and pauses the collection of identifying metadata and per-equipment readings. Bluetooth availability monitors show that their evidence is paused. Existing registrations and history follow their existing authorization and retention policies.

```sh
./overwatch module-identity-policy wifi aggregate-only
./overwatch module-identity-policy bluetooth aggregate-only
./overwatch module-identity-policy wifi authorized
```

The collector omits the identity allowlist from new polls while the policy is aggregate only. It checks the policy again inside the ingest transaction before storing identity data from an in-flight poll. Returning to authorized collection reuses eligible registrations. Schema 26 upgrades preserve prior behavior and the audit records a policy change without including device identifiers.

## Passive network throughput

The macOS collector reads the operating system's 64-bit byte counters for active local interfaces. Look for `receive_throughput` and `transmit_throughput` in Network measurements and history charts. Both report decimal Mbps averaged over the time between two successful polls. Select one interface for its own traffic series. Automatic mode sums the active interfaces, including virtual and tunnel interfaces, where the same traffic can appear on more than one interface.

On Windows, IP Helper supplies each active interface's byte counters and local interface identifier. The collector pairs monotonic uptime with the operating system's boot timestamp so it can resume a rate series safely across collector restarts. If either value is unavailable, it still reports interface state. The collector sends no traffic to measure these rates. [Windows IP Helper interface statistics](https://learn.microsoft.com/en-us/windows/win32/api/netioapi/ns-netioapi-mib_if_row2) · [Windows clock functions](https://learn.microsoft.com/en-us/windows/win32/sysinfo/time-functions)

The first poll seeds the comparison. Changes to the active interface set, interface identity, boot or selection, counter resets and gaps longer than twice the poll interval start a fresh comparison. When counters are unavailable, interface counts can still be retained. When either rate is allowed, Overwatch stores only the latest private counter sample for comparison. Opting out of both rates clears that sample. The observation policy can allow either rate independently and retention applies to resulting rate measurements. Collection reads metadata from the local operating system without sending probes or reading packet contents.

## Local network configuration

When a Network collection interface is selected, history records `interface_state` as 0 for missing from the adapter's non-loopback interface list, 1 for present with no active IP link, or 2 for active. A complete local enumeration can establish that the selected interface is missing. Adapter failures and incomplete reads keep the interval unsampled. Missing readings use the collector's poll time and reset the throughput comparison. The existing interface count remains available when the adapter observes the interface. The observation allowlist can disable either metric independently.

Open **Network → Local network configuration** in the current workstation view or run `./overwatch network-configuration`. macOS and Linux read IPv4 and IPv6 address and mask information using `getifaddrs`. Their link labels reflect the up and running flags. Windows reads unicast addresses, prefix lengths and operational state through IP Helper and labels each interface by its current OS index. [Windows IP Helper API](https://learn.microsoft.com/en-us/windows/win32/api/iphlpapi/nf-iphlpapi-getadaptersaddresses) On macOS, the default gateway and primary DNS settings come from the system's global network configuration. On Linux, the summary reports the IP next hop of a unique lowest-metric active default route in the main table for each family. A preferred on-link or reject route yields no IP gateway. An equal-metric tie or an unsupported preferred next hop marks the snapshot incomplete. This summary describes the main table, while destination-specific and policy routing may choose a different path. The resolver and routing tables are available separately in the same view.

Windows combines the route metric and the interface metric for each address family. The summary chooses a unique lowest-metric default on a running interface. A tie or an unresolved candidate leaves that family's gateway unavailable and marks the snapshot incomplete. The DNS summary combines configured settings on those selected interfaces, or on running interfaces when there is no unique preferred interface. It describes configured settings, while DNS client policy can steer individual queries. [Windows interface and route metrics](https://learn.microsoft.com/en-us/windows-server/networking/technologies/network-subsystem/net-sub-interface-metric)

The snapshot holds up to 32 interfaces, eight addresses per interface, one default gateway per address family, eight DNS servers, and eight search domains. A missing or non-contiguous mask leaves the prefix length unset. A display-limit notice distinguishes truncated output. The snapshot is read on demand and cleared in the dashboard when its panel closes, the view changes, or the dashboard locks. Addresses, gateways, and resolver details stay outside evidence retention, reports, and exports.

## Network configuration change history

Turn on **Collection modules → Network → Configuration history** to record host configuration changes in the local Network timeline. The setting defaults to off. With the Network module enabled, the continuous collector reads current host configuration on the Network polling cadence, including when a selected measurement interface is unavailable. The first complete sample establishes a comparison in memory. Restarting the collector or changing the enable setting establishes a fresh comparison.

Events show the time and the categories that changed, including interface membership, link state, addresses and prefixes, gateways, primary DNS, and routes. The collector ignores interface, address, and route row order. DNS order is significant because it represents configured priority. Interface configuration and routes maintain separate comparisons, so an unavailable or truncated read of one can coexist with a recorded change to the other. Events follow the workstation audit retention window and row cap. The stored event contains no address, interface identifier, DNS value, route details, or raw baseline.

## Local routing table

Open **Network → Local network configuration → Routing table** or run `./overwatch network-routes`. The adapter reads the macOS routing table through `NET_RT_DUMP2` and reports IPv4 and IPv6 destinations and prefix lengths, IP gateways, interface names, kernel route state, and interface scope. An empty gateway field indicates that the route has no reported IP gateway. A route's active flag describes kernel state. Reachability is measured separately.

Linux reads conventional IPv4 and IPv6 routes in the current network namespace's main table with a read-only rtnetlink dump. It shows on-link routes, IP next hops, and kernel reject and blackhole states. Policy tables are outside this view. A main-table entry with multipath, a separate nexthop object, encapsulation, or another field outside the shared route model marks the snapshot incomplete.

Windows reads the current IPv4 and IPv6 forwarding table through IP Helper. It reports route prefixes, next hops, and interface indexes using the same labels as interface inspection. On-link routes have no IP gateway. Route state reflects the entry's lifetime and the interface label carries any reported IPv6 scope. [Windows IP Helper route API](https://learn.microsoft.com/en-us/windows/win32/api/netioapi/nf-netioapi-getipforwardtable2)

The adapters omit link-layer cache entries and protocol-cloned cache routes. The display includes up to 128 routes and says when it is truncated. The bounded, authenticated snapshot is available only in the current local view and stays outside storage, reports, replay, and exports. When configuration history is enabled, route additions, removals, and changes to the exposed route fields appear in the timeline as the `routes` change category. [Apple Darwin netstat routing source](https://github.com/apple-oss-distributions/network_cmds/blob/main/netstat.tproj/route.c) · [Linux route netlink specification](https://docs.kernel.org/netlink/specs/rt-route.html)

## Local DNS resolvers

Open **Network → Local network configuration → DNS resolvers** or run `./overwatch dns-configuration`. Overwatch reads the system resolver configuration with the fixed macOS `scutil --dns` command. The view includes up to 32 resolvers, with ordered name servers and search domains, a matching domain, interface, service identifier, port, and resolver priority when reported. Multicast DNS appears explicitly. [Apple scutil manual](https://github.com/apple-oss-distributions/configd/blob/main/scutil.tproj/scutil.8) · [Apple resolver output](https://github.com/apple-oss-distributions/configd/blob/main/dnsinfo/dnsinfo_logging.h)

On Linux, both views read the ordered name servers and search list published in `/etc/resolv.conf`. A local stub address is reported as configured. Per-link resolver rules and the stub's upstream servers remain outside this view. The last `search` or `domain` directive supplies the search list. [Linux resolver configuration](https://man7.org/linux/man-pages/man5/resolver.5.html) · [systemd-resolved configuration modes](https://www.freedesktop.org/software/systemd/man/260/systemd-resolved.service.html)

Windows reports DNS servers and suffixes exposed by IP Helper for each interface. The interface labels match network configuration and routing-table inspection. The resolver view records the IPv6 zone when Windows supplies it. Global Name Resolution Policy Table rules and upstream settings for local DNS forwarders are outside this view. [Windows IP Helper adapter fields](https://learn.microsoft.com/en-us/windows/win32/api/iptypes/ns-iptypes-ip_adapter_addresses_lh)

The command reads configuration. Resolver details stay within the current authenticated local view or CLI output. The snapshot is cleared from the browser when its panel closes or the view changes. It stays outside the observation store, timeline, reports, and exports.

## DNS resolution health

Open **Network → Local network configuration → DNS health** to authorize a probe to one resolver IP and port for an absolute DNS name you are authorized to query. Select A or AAAA. DNS probes are off by default and run on the Network module's polling cadence while it is enabled. The probe uses the configured resolver directly, with a single UDP attempt and TCP fallback for truncation at the same address. It has a 2.5-second deadline, an 8 KiB output cap, and an empty inherited environment. The result describes the configured resolver's response to that query. Linux uses BIND `dig -r` to skip user dig settings. [BIND dig manual](https://bind9.readthedocs.io/en/v9.18.1/manpages.html#dig-dns-lookup-utility) · [Apple macOS dig source](https://github.com/apple-oss-distributions/bind9/blob/main/bind9/bin/dig/dig.c)

The probe accepts IPv4 unicast addresses and IPv6 loopback, unique-local, or global unicast addresses. Enter a test name with at least two labels and a trailing dot.

Windows takes the authorization settings from PowerShell and sends a query directly to the configured resolver IP and port. A truncated UDP response triggers a TCP query to the same endpoint. The adapter checks the transaction and echoed question and uses the Windows DNS API to read answer records. [DNS transport and framing](https://www.rfc-editor.org/rfc/rfc1035.html#section-4.2) · [Windows DNS record extraction](https://learn.microsoft.com/en-us/windows/win32/api/windns/nf-windns-dnsextractrecordsfrommessage_utf8)

The local measurement history records `dns_resolution` as 0 for no response, 1 for a resolved address, 2 for a nonexistent name, 3 for an answer without the requested address, or 4 for another resolver error. `dns_latency` records the resolver's round trip in milliseconds for replies. Both metrics follow the Network observation allowlist and retention settings. Disabling both suppresses the probe. Each target configuration has its own opaque series identifier. Settings are stored in the private workstation database and its backups. Observation payloads, audit events, reports, and exports contain no resolver IP, query name, or DNS answers from the probe.

If the latest probe failed to resolve an address, **DNS health** shows the previous successful resolution from the current probe's retained history and opens its verified observation. An updated target begins its own history. A successful probe describes the configured resolver and name at the recorded time.

## Latency and packet loss

Open **Network → Local network configuration → Latency and packet loss** to authorize one literal IP and select three to five ICMP echo requests per check. IPv6 link-local targets require an explicit interface suffix such as `%en0`. The continuous collector checks the target on the enabled Network module's polling cadence. Requests are spaced 250 milliseconds apart. The macOS command runs with numeric output and an empty inherited environment. The macOS process deadlines are 3 seconds for IPv4 and 12 seconds for IPv6. Linux uses connected iputils echo sockets, numeric output, a one-second reply wait, and a 3.5-second process deadline for either family. [iputils ping manual](https://github.com/iputils/iputils/blob/master/doc/ping.xml) [Apple macOS ping](https://github.com/apple-oss-distributions/network_cmds/blob/main/ping.tproj/ping.8) · [Apple macOS ping6](https://github.com/apple-oss-distributions/network_cmds/blob/main/ping6.tproj/ping6.8)

History records `icmp_loss` as the percentage of requests without a unique reply and `icmp_latency` as the command's average round-trip time for replies. A completed batch with zero replies records 100% ICMP loss and leaves latency unavailable. An inability to send or read a complete batch produces a collection diagnostic. Host or network policies can filter ICMP, so this estimate describes echo traffic to that target. Target and request-count changes start a separate opaque series. Settings remain in the private database and its backups. Measurements and audit events omit target addresses. The Network observation allowlist and retention policy apply. Disabling both metrics suppresses probes.

Windows x64 uses the IP Helper echo APIs for IPv4 and IPv6, with a 750 ms wait per request and a six-second process deadline. The PowerShell launcher handles authorization and interruption alerts through the existing CLI. Windows link-local IPv6 addresses use a numeric interface suffix, such as `%12`. [Windows IPv4 API](https://learn.microsoft.com/en-us/windows/win32/api/icmpapi/nf-icmpapi-icmpsendecho) · [Windows IPv6 API](https://learn.microsoft.com/en-us/windows/win32/api/icmpapi/nf-icmpapi-icmp6sendecho2)

An optional interruption alert opens after two to ten consecutive complete batches with no reply. A reply resolves the active interruption, even when loss is partial. Adapter errors, collection pauses, and gaps longer than twice the poll interval or 30 seconds, whichever is greater, break a pending streak. Changing the target or request count retires its rule. Earlier findings keep their evidence and replay rule. Numeric loss and latency remain available for baseline and threshold analysis.
