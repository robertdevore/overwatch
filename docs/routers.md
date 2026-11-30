# Read-only router telemetry

Overwatch includes an OPNsense adapter qualified against a local HTTPS fixture. A live router, compatible firmware and a scoped account are needed for deployment qualification. Other router families remain open.

## Configure and collect

Register a router you are authorized to administer. The management endpoint must be a private IPv4 literal or a loopback relay you administer. Inventory scope is one explicitly authorized RFC 1918 prefix, from /16 through /32. Gateway statistics come from the configured router monitoring service. Their upstream address and monitoring target are omitted from storage.

```sh
./overwatch router-adapters
./overwatch router-add branch opnsense 192.168.43.1 443 192.168.43.0/24
./overwatch router-neighbor-policy branch scoped-neighbors
./overwatch router-poll branch router-ca.pem router-credentials.json
./overwatch router-history branch
./overwatch router-enable branch off
```

Provide a CA PEM that validates the router certificate. Its subject alternative names must cover the configured management IP. Store the API credentials in a regular owner-only JSON file containing `key` and `secret`, using a dedicated API account whose privileges permit only the required reads. Credentials are passed to the HTTPS client through private stdin and are omitted from Overwatch state, history, and dashboard responses.

The adapter accesses the documented gateway status and IPv4 ARP cache endpoints using bounded HTTPS GET requests. It uses explicit CA and hostname checks and ignores ambient proxy and curl configuration. Each router can be polled once every 30 seconds. New profiles request gateway status only. Enable scoped neighbors only when you want to retain address and interface information from the approved prefix. Schema 27 preserves the existing configuration for profiles created earlier. Change the setting in **Router snapshots → Neighbor collection** or with `router-neighbor-policy`. A policy change invalidates an in-flight poll, preserves its rate limit, and leaves existing history under normal retention. Polling starts from the local CLI. [OPNsense API authentication](https://docs.opnsense.org/development/how-tos/api.html) · [Routes API](https://docs.opnsense.org/development/api/core/routes.html) · [Diagnostics API](https://docs.opnsense.org/development/api/core/diagnostics.html)

## Interpret measurements

The snapshot panel lets you select a router and a retained observation time. Gateway-only snapshots indicate that neighbor collection was disabled. Older snapshots remain available with the policy they used. Gateway status comes from the router. Latency and loss remain unavailable when OPNsense does not report numeric values. Overwatch records measurements and findings under the independent `router` source. Choose **Router telemetry** for charts or use a `router` source report for comparison. [Gateway response source](https://github.com/opnsense/core/blob/master/src/opnsense/scripts/routes/gateway_status.php) · [Monitoring units](https://github.com/opnsense/core/blob/master/src/opnsense/mvc/app/library/OPNsense/System/StaticRoute.php)

Neighbor links are inferred from the router's cache. The application skips expired, incomplete and out-of-scope entries. It retains scoped IPv4 addresses and interface identifiers, omitting MAC addresses, hostnames and manufacturer fields. Cache absence is insufficient evidence of device availability. This read performs no discovery scan. [ARP response source](https://github.com/opnsense/core/blob/master/src/opnsense/scripts/interfaces/list_arp.py)

Snapshots store a SHA-256 receipt and follow the raw retention age with at most 32 per router. Profiles and configuration changes remain visible separately. Routine hardware compatibility checks cover fixture behavior only. Live router privileges, firmware versions, automatic poll schedules and additional adapter families still need qualification.

Use [availability rules](alerts.md#monitor-expected-availability) to alert on sustained degradation or downtime reported by a configured gateway. This uses gateway status from successful polls.
