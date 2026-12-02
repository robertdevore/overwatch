# Kujo and host audit

Baseline: Kujo source 9cd7128e, installed executable 1.10.0. Host MacBookPro16,1, Darwin x86_64, macOS 26.6.2 (25G83), 16 GiB RAM, unprivileged user, 183 MiB filesystem space free at inspection. Apple Command Line Tools and system macOS SDK available. RTL-SDR and SoapySDR utilities were absent from PATH.

| Area | Source evidence | Maturity, limits and implementation decision |
|---|---|---|
| Execution and error handling | Kujo src/interpreter, src/vm, kujo run/check help | Use installed runtime and explicit error checks. Compilation of each entry point is gated. |
| SQLite | Kujo src/interpreter/native_functions/database.rs, CRUD API src/db.kujo | Parameter binding, explicit transactions and SQLite immediate transactions. Keep transactional observation and findings writes in Kujo. |
| Filesystem and serialization | Kujo native_functions/filesystem.rs, json.rs | Read local UI and fixtures, serialize versioned JSON. Use an OS launcher for private permissions. |
| HTTP, network, stream | Kujo native_functions/http.rs, network.rs, tls.rs, src/serve_http.rs, CRUD API src/server/runtime.kujo | Loopback routed HTTP works. Use cursor polling initially. Long-lived streaming and simultaneous handler scheduling need dedicated qualification. |
| Execution, scheduling and concurrency | Kujo native_functions/system.rs, async_ops.rs, concurrency.rs, async_runtime.rs | Bounded subprocess execution and host time primitives available. Separate the collector process from loopback UI. App scheduling and lifecycle control remain app code. |
| Crypto and randomness | Kujo native_functions/crypto.rs and examples/stdlib_crypto.kujo | SHA-256 and HMAC exist. A SHA-256 digest provides consistency checking. Origin authentication and protected remote transport require separate protocols. |
| Native integration | Kujo native_functions/platform.rs and system.rs | A small subprocess can bridge supported Apple APIs. No direct bindings for CoreWLAN/CoreBluetooth found in the audited runtime surfaces. |
| Package management | Kujo package-install help, Kennel 8e12896 README | Dependency-free checkout and launcher first. Evaluate installation through Kennel after native packaging and distribution policy stabilize. |
| Testing and resources | Kujo test/test-run help, examples, native subprocess options | Gate deterministic behavior, resource bounds and normal entry points locally. Device permission and RF validation require hardware-backed qualification. |

| Ecosystem | Audited checkout | Application decision |
|---|---|---|
| Dispatch / Workflows | 18b5c73 / 981edc2 | Consider orchestrating report and maintenance jobs after the core operations stabilize. No shell or arbitrary command authored by observations. |
| Workcell / Muzzle | bc3f47a / 2d508d3 | Development tooling. Keep agent execution outside the runtime and collection trust boundary. |
| RunLedger / Casefile | ab0ec5d / 92e1d9b | Release receipts and redacted failure evidence. Never copy live databases into engineering artifacts. |
| Watchdog | 9f3005d | Optional telemetry bridge after redaction review. App health is local and independent. |
| Lens / SiteKit | 20071d8 / 754c12f | Browser release QA and optional design reference. Desktop runtime uses static first-party UI assets. |
| Eval / Spec | aadd932 / cd548f6 | Versioned acceptance and deterministic fixtures. Keep app checks runnable without separate installations. |
| AI SDK / Agents SDK / Ollama | 4316452 / 70cd1fb / 5821d7b | Provider contracts for later qualified inference. Default runs are deterministic and local. |
| PackWrite / RAG | b846753 / befd4cb | PackWrite validates local briefing review packs exported from saved reports. RAG is an optional evidence-search extension. Reports use local authoritative records. |

Reusable upstream candidates include bounded authenticated event feeds and OS-neutral native capability receipts. No upstream changes required for the initial slice.

The local network configuration read extends the native adapter with the macOS SystemConfiguration framework. The macOS SDK exports `SCDynamicStoreCopyMultiple` and the global IPv4, IPv6, and DNS keys. The adapter uses that supported framework for a read-only snapshot and `getifaddrs` for interface addresses and masks. Kujo retains the bounded process envelope, validation, authorization, and HTTP response.

The local route table uses the Darwin routing snapshot ABI already available through macOS `sysctl`. The adapter reads a bounded buffer and validates routing record lengths and 32-bit sockaddr alignment before projecting typed fields for Kujo. [Apple Darwin netstat routing source](https://github.com/apple-oss-distributions/network_cmds/blob/main/netstat.tproj/route.c)

The DNS resolver table uses the documented macOS `scutil --dns` command. Kujo applies the fixed executable and arguments, deadline, byte budget, strict field projection, and current-view authorization. [Apple scutil manual](https://github.com/apple-oss-distributions/configd/blob/main/scutil.tproj/scutil.8)
