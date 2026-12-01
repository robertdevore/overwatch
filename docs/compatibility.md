# Hardware and platform qualification

| Capability | Status | Evidence and limits |
|---|---|---|
| Intel macOS 26.6.2 | Verified on MacBookPro16,1 | Kujo core, SQLite, loopback dashboard, Apple native adapter and CLI |
| Associated Wi-Fi | Verified on development Mac | CoreWLAN RSSI and optional current noise, channel, band, width, rate, active PHY and security mode. The Intel test measured a 5 GHz link. 2.4 and 6 GHz mapping passed fixtures. Authorized access point history and privacy guards passed fixtures. The live Intel adapter returned eight general link metrics with the association identifier unavailable. Positive on-device matching and airtime utilization remain unqualified. |
| Aggregate Bluetooth | Verified on development Mac | Four-second CoreBluetooth observation window. The value is the number of framework discovery callbacks under default duplicate suppression. Unregistered callbacks contribute only to the aggregate count. |
| Registered Bluetooth equipment | Native non-match and positive fixtures verified | Uses an explicitly supplied CoreBluetooth identifier. Live positive device matching, pairing and connection behavior need qualification. |
| Host network | Native reads verified on development Mac, change history exercised with fixtures | Count of non-loopback IPv4/IPv6 interfaces reported up and running, plus passive receive and transmit rates from 64-bit counters. Includes virtual interfaces. Current local views show IPv4/IPv6 addresses and routes, gateway settings, and DNS resolvers. Opt-in timeline history records change categories. External reachability needs separate evidence. |
| Scoped neighbor cache | Verified against fixtures and local macOS command | IPv4 private prefixes only. Stale entries and missing devices are possible. No traffic generation. |
| RTL-SDR and Airspy identification | IOKit probe executed | The probe checks two Realtek USB identifier pairs and one Airspy pair. Zero matches observed in this run. A match identifies a candidate, pending driver and measurement validation. |
| Live radio sampling | Unavailable | No receiver verified. Synthetic power history is labeled separately. |
| macOS desktop bundle | Local Intel build and WebKit smoke verified | Ad-hoc code seal, embedded CLI, synthetic playback and supervised shutdown. Finder-launched collector prompts and Developer ID distribution remain unqualified. |
| Apple Silicon macOS 15.8.2 | Hosted ARM64 desktop qualified | Native app, adapter and runtime, local network configuration and routes, install and upgrade, bundled CLI, authenticated WebKit, and shutdown passed. Physical Wi-Fi, Bluetooth, USB receiver and permission coverage remain open. |
| Linux x86-64 and ARM64 | Experimental, Ubuntu 24.04.5 hosted runners qualified | Headless bundle, passive interface enumeration, scoped interface state, byte-counter throughput, IPv4 and IPv6 main-table routes and conventional default gateways, resolver file settings, opt-in BIND DNS and iputils echo checks, CPU, memory, and state filesystem measurements. Policy routing and complex next hops, per-link DNS, Wi-Fi, Bluetooth, radio, and physical hardware qualification remain open. |
| Windows | Unverified | Native adapters and packaging remain open. |
| Enrolled macOS sensors | Verified over loopback TLS | Native host measurement, buffered reconnect and isolated storage verified on Intel macOS. Multi-host deployment is unqualified. |
| OPNsense router API | HTTPS fixture qualified | Live appliance, account permissions and firmware qualification remain open. |
| Optional local Ollama | Verified for one installed model | Native local discovery, structured interpretation and evidence references were exercised with synthetic input. External providers and wider model coverage remain unqualified. |
| Raspberry Pi, ESP32 and other router families | Unqualified | Requires separate adapters and authorized test infrastructure. |
