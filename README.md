# OVERWATCH

[![Version 0.1.0 preview](https://img.shields.io/badge/version-0.1.0%20preview-black)](CHANGELOG.md#010-workstation-preview)
[![License MIT](https://img.shields.io/badge/license-MIT-lightgrey)](LICENSE)
[![Built with Kujo](https://img.shields.io/badge/built%20with-Kujo-white.svg)](https://github.com/kujolang/kujo)

Overwatch is a local-first workstation for authorized wireless and infrastructure diagnostics, written in Kujo. It collects explicitly enabled workstation metrics, stores local history, detects changes with a transparent rolling baseline, and traces findings to retained measurements. The command center runs in the native macOS app or in a browser over an authenticated loopback API.

This checkout is a workstation preview. Review [platform coverage](docs/compatibility.md) and [release qualification](docs/acceptance.md) before relying on it.

## Demo

Trace a gateway latency spike from the chart to the underlying measurement, then export the evidence for review.

[![Overwatch measurement history showing the gateway latency spike](docs/media/overwatch-walkthrough.jpg)](docs/media/overwatch-walkthrough.mp4)

[Watch the 59-second walkthrough](docs/media/overwatch-walkthrough.mp4). Then [start Overwatch](#install-and-start) and choose **Synthetic replay** to trace the spike yourself.

## Install and start

See the [macOS desktop installation](docs/desktop.md), [Windows x64 desktop preview](docs/desktop.md#windows-x64-desktop-preview), and [Linux GTK desktop preview](docs/desktop.md#linux-gtk-desktop-preview) for native window setup. Headless installation is documented for [Windows](docs/operations.md#windows-headless-preview) and [Linux](docs/operations.md#linux-headless-preview). The macOS source and browser workflow follows.

On Intel macOS, put Kujo 1.10.0 on PATH, install Apple Command Line Tools, and check out this repository. Run these commands from the checkout.

```sh
./scripts/build-native
./overwatch init
./overwatch auth-init
./overwatch demo
./overwatch start
```

Open [the command center](http://127.0.0.1:8754/) in a browser. Paste the key from the private file whose path `auth-init` printed, or open that file in a local editor and copy its contents. Choose **Synthetic replay** to see the included scenario. Ctrl+C stops both services. Keep the key private. The dashboard keeps it in memory until locked or unloaded.

All collectors start disabled. To enable authorized workstation Wi-Fi, run `./overwatch module wifi enable 60`, then use **Live workstation** in the dashboard. Modules can also be controlled there. Bluetooth uses the operating system permission prompt if available. The synthetic scenario runs without building the adapter.

To inspect completed workflow runs in a separate dashboard, use the [synthetic workflow demo](docs/reporting.md#preview-saved-synthetic-workflows).

## Reference

- [Authorized router telemetry](docs/routers.md)
- [Network topology](docs/topology.md)
- [Wi-Fi link diagnostics](docs/wifi.md)
- [Registered Bluetooth equipment](docs/bluetooth.md)
- [Environmental baseline policies](docs/baselines.md)
- [Event correlation and hypotheses](docs/correlation.md)
- [Enrolled sensors and TLS intake](docs/sensors.md)
- [Storage tiers, scheduled backups and recovery](docs/storage.md)
- [Reports and local workflows](docs/reporting.md)
- [Operation, CLI, backup and recovery](docs/operations.md)
- [Architecture, analytical method and evidence](docs/architecture.md)
- [Authorized equipment registry and evidence](docs/registry.md)
- [Operational diagnostics](docs/diagnostics.md)
- [Command center layouts and navigation](docs/dashboard-layouts.md)
- [Local API contract](docs/contracts.md)
- [Live event feed](docs/events.md)
- [Opt-in local AI interpretation](docs/local-ai.md)
- [Radio replay and receiver qualification](docs/radio.md)
- [Citadel exchange contract](docs/citadel.md)
- [Privacy, threat model and security policy](SECURITY.md)
- [Host, hardware and platform coverage](docs/compatibility.md)
- [Kujo ecosystem audit](docs/ecosystem-audit.md)
- [Thresholds and alert lifecycle](docs/alerts.md)
- [Verification, benchmarks and release qualification](docs/verification.md)
