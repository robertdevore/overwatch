# Overwatch security and privacy

The workstation is a single-user trust boundary. Run it as an ordinary OS user. Give the state directory mode 700 and secure its parent. Protect the system user account, dashboard key and backups. Reports, observations and SQLite logs remain local unless an operator explicitly exports them.

| Threat | Implemented control | Residual exposure |
|---|---|---|
| Unauthorized local or browser access | Exact loopback bind, Host and Origin checks, HMAC-based dashboard key check, no CORS, deny-by-default content policy, and private state | Other processes with the same OS identity can access state. A shared OS account defeats that boundary. |
| Remote network requests | Loopback listen only and restricted Kujo native capabilities | OS port forwarding or reverse proxy would change the threat boundary. |
| Malformed input and exhaustion | Fixed native commands, typed allowlists, deadlines, bounded subprocess output, capped history pages, request timeout and small authorized write bodies | Local clients can still compete for reads, CPU or disk. SQLite growth and WAL should be monitored. |
| Unauthorized scope changes | Monitoring starts disabled, CLI and API module controls validate input, and network inventory requires an explicit private prefix | The user must confirm authority over the prefix before invoking inventory. |
| Sensitive observation disclosure | Bluetooth counts only, associated Wi-Fi radio metrics, filtered ephemeral neighbor listing and redacted explicit exchange | An authorized capture can still reveal aggregate activity. |
| Database damage | Immediate transactions, SQLite integrity checks on restore, evidence digests and indexed-value verification | Digests are unkeyed. Protect externally authenticated backups separately. |
| Sensor spoofing or outbound AI | Remote listeners, AI actions and automatic outbound connections are unavailable | Adding those capabilities requires a new threat model and explicit credentials and policy. |
| Supply chain | Runtime version check and narrowly scoped Apple frameworks. Build with the local SDK. | Authenticate the Kujo executable and source checkout through your organization before use. |

Repeatable sanity checks live in `tests/check.py`. Report suspected issues privately to the repository owner. Include the affected version and minimal synthetic evidence. Omit dashboard keys, actual environmental observations and private backups.

The local workflow runner accepts only registered report and integrity verification operations. Owner-only CLI configuration is required to change schedules. Stored reports can contain authorized asset labels and retained evidence references. They follow the same retention age as observations and have independent count and size limits. Bundle and stored-result digests check integrity without authenticating database provenance. Report serialization escapes untrusted text for HTML and spreadsheet use.

The optional sensor listener uses explicit private binding, TLS 1.3 and per-sensor credential checks. The agent verifies the receiver hostname, chain and leaf pin. Enrollment and credential changes are local CLI operations. The receiver stores only credential proofs, validates sensor/module scope before retaining records, and checks sequence progression during an atomic transaction. The collector enforces normal retention for remote observations. Restrict access to the listener with network ACLs. Its process serializes connections and Kujo's TLS I/O capability currently requires the network-client flag even on accepted server streams.

Managed backups inherit owner-only state access and use private staging, a count limit and an age limit. Restore checks the snapshot hash before opening a managed copy and checks stored observation and workflow result integrity. Archive rollups omit subject and sensor identifiers while retaining source, module and aggregate measurements.
