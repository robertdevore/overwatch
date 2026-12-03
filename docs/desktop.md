# Install Overwatch desktop

## Build and install

Use a Mac with Apple Command Line Tools and a trusted Kujo 1.10.0 executable for its architecture. From the source checkout:

```sh
./scripts/package-macos
./scripts/install-macos
open "$HOME/Applications/Overwatch.app"
```

The build checks the SDK, runtime version, Mach-O architecture and system library linkage. Supply `OVERWATCH_PACKAGE_KUJO` to select an absolute runtime path. The bundle includes that runtime, the native adapter, its license and notices, the application sources, and the user interface. Installed operation uses the bundled runtime and system libraries. No database, key, or local observation is included in the bundle.

The desktop app starts and stops the original Kujo services. It presents the command center in a nonpersistent WebKit view. It authenticates the child endpoint using a fresh challenge before sending the one-launch dashboard key to the embedded page. Services bind to IPv4 loopback on a per-launch port. The key is held in memory during the desktop session. The browser-based development workflow continues to use its separately initialized key.

The build produces `.build/Overwatch.app` by default and accepts an alternate `.app` path. Extract a supplied desktop archive into a fresh directory and pass its Overwatch.app to the installer. The installer verifies a finished bundle and copies it to `~/Applications` by default. It also accepts an explicit source and installation directory. The build and installation use temporary staging space on the destination filesystem.

The desktop bundle, bundled runtime and native adapter use local ad-hoc signing. The hosted Apple Silicon runner passed the packaged desktop smoke test. Developer ID signing, notarization, live Apple Silicon hardware checks, and distribution to unmanaged Macs remain open.

An Intel macOS archive built from `cbf0333` with the pinned streaming runtime passed extraction, isolated installation, upgrade, rollback and authenticated WebKit event delivery. The installed CLI verified 36 synthetic observations. The bundle uses a local ad hoc signature. [Stream-capable Intel package verification](../artifacts/macos-stream-package.json)

A later Intel archive passed signature and extraction checks. Its isolated installer check reached the 15-second test deadline before WebKit ran. The installer test now allows 45 seconds per operation, including package verification and copying. [Intel archive receipt](../artifacts/macos-stream-package.json)

## State, CLI and services

The desktop app uses `~/Library/Application Support/Overwatch`. The first launch initializes that private state as needed. All collectors start disabled. The macOS Bluetooth usage description is included in the app and its adapter. Enable Bluetooth from the command center when you are ready to review the operating system permission prompt. The packaged Bluetooth prompt path still needs hardware qualification.

Use the bundled CLI for diagnostics, fixtures and headless operation.

```sh
cli="$HOME/Applications/Overwatch.app/Contents/Resources/Overwatch/cli"
"$cli" version
"$cli" doctor
"$cli" demo
```

Run `"$cli" demo-workspace` to start the [isolated browser demonstration](../README.md#isolated-demonstration) with the bundled runtime. It uses OpenSSL to create the fixture sensor credential.

The Intel archive built from `20f3132` passed the installed demonstration check in Chromium and the native WebKit streaming check. The installer was exercised with a destination containing spaces. [Package verification](../artifacts/macos-stream-package.json)

Choose **Synthetic replay** in the window after loading the fixture. For a headless workstation, keep the app closed and use the bundled CLI with `auth-init` once to provide a browser key, then `start`. For a separate sensor agent or receiver, use the same bundled CLI and the explicit sensor state and certificate arguments. See [sensor setup](sensors.md).

Use the bundled [`sensor-service` helper](sensors.md#install-macos-sensor-and-receiver-launchagents) to manage an enrolled sensor or TLS receiver in your logged-in macOS session.

## Developer ID release archive

The default build uses ad-hoc signatures for local use. A release operator can set `OVERWATCH_MACOS_SIGN_IDENTITY` to the 40-digit hash of a valid Developer ID Application identity from `security find-identity -v -p codesigning`. The packaging script applies the hardened runtime and requests Apple secure timestamps for the app, runtime, and adapter. It checks all three signatures before publishing the staged bundle to the output path. Developer ID signing and notarization still require release qualification with Apple credentials. [Apple signing and notarization requirements](https://developer.apple.com/documentation/security/notarizing-macos-software-before-distribution)

On a Mac with Xcode's `notarytool` and `stapler`, set `SIGNING_IDENTITY_HASH` and `NOTARY_PROFILE` in your shell. The profile names credentials stored in the keychain with `xcrun notarytool store-credentials`. Build in a fresh directory, submit the initial ZIP, and check that Apple reports an `Accepted` result before stapling. [Apple notarization workflow](https://developer.apple.com/documentation/security/customizing-the-notarization-workflow/)

```sh
release=$(mktemp -d)
app="$release/Overwatch.app"
OVERWATCH_MACOS_SIGN_IDENTITY="${SIGNING_IDENTITY_HASH:?}" ./scripts/package-macos "$app"
ditto -c -k --keepParent "$app" "$release/Overwatch-submission.zip"
xcrun notarytool submit "$release/Overwatch-submission.zip" \
    --keychain-profile "${NOTARY_PROFILE:?}" --wait
```

After acceptance, run the following in the same shell. Test a fresh extraction of the final ZIP on the target architecture before distributing it.

```sh
xcrun stapler staple "$app"
xcrun stapler validate "$app"
codesign --verify --deep --strict "$app"
spctl --assess --type execute --verbose "$app"
ditto -c -k --keepParent "$app" "$release/Overwatch-macos-$(uname -m).zip"
```

## Upgrade and uninstall

Quit Overwatch before replacing it. Take a database backup with the existing CLI. Build the updated app and run `./scripts/install-macos --upgrade`. The installer leaves the previous bundle as `Overwatch.previous.app` in the same directory. Run `./scripts/install-macos --rollback` to switch back to that verified bundle. Pass the Applications directory if you installed to a custom location. Move the retained copy to an archival location before a further upgrade. Database migrations run on startup. To roll back an incompatible database change, use the pre-upgrade backup in a fresh state directory.

Move the application bundle to Trash to uninstall it. State and backups are separate from the bundle and remain available for your retention policy. If an interruption leaves only the previous app, confirm the installer has stopped, remove its empty `.overwatch-install-lock` directory if present, and run the rollback command. Keep any staged app until you verify recovery.

## Qualification

Run `python3 tests/desktop.py` after building. It verifies the code seal, uses the bundled CLI with system-only PATH, opens the authenticated synthetic replay through AppKit and WebKit, and checks service cleanup. Add `--install` to exercise copying and preserving an older installation in isolated temporary state. Add `--stream` to require an authenticated persistent event page in WebKit when qualifying a stream-capable runtime. WebKit requires a logged-in macOS session. The stream test also requires a visible window in an unlocked session because the dashboard pauses delivery when the page becomes hidden. The package checks below identify the source for each result. [Intel archive qualification](../artifacts/macos-stream-package.json)

Choose **Download** in the macOS command center to open the system Save dialog. Pick a destination and a new filename. The host accepts downloads created by the authenticated loopback dashboard. Use `--report-download` to exercise a synthetic report export through native WebKit and verify the saved evidence bundle. The smoke test saves to private temporary state.

Add `--launch-services` to open the app bundle through macOS Launch Services for the fresh-state check. The test verifies that the embedded page renders and that the private service removes its temporary key on shutdown. Collector permission prompts require a separate hardware check.

The Intel archive built from `72f7cab` passed extraction, install, upgrade, rollback, WebKit replay, Launch Services and the packaged Chromium demonstration. Its bundled CLI reproduced a threshold finding from the demonstration bundle, rejected an inconsistent report, and passed authenticated persistent event delivery. The embedded WebKit stream check still needs a visible window. [Portable replay package receipt](../artifacts/macos-stream-package.json)

The Intel archive built from `4bd55a9` passed the same installer and Launch Services checks. Its embedded WebKit replay loaded a finding on demand and rendered the baseline and correlation plots. The extracted CLI passed the Chromium demonstration and the persistent event API suite. The visible-window WebKit stream trial timed out while the macOS session was locked. [Findings dashboard package receipt](../artifacts/macos-stream-package.json)

The Intel archive built from `83341c7` passed install, upgrade, rollback, Launch Services and authenticated persistent event delivery in visible WebKit. It includes the revised Bluetooth startup and independent dashboard history connections. The desktop test used synthetic replay and left native collection disabled. The bundle is ad-hoc signed. Developer ID distribution remains open. [Intel Bluetooth retry package receipt](../artifacts/macos-stream-package.json)

The Intel archive built from `4c74330`, the source that passed all 14 post-reboot Eval checks, passed extraction, install, upgrade, rollback, Launch Services and embedded WebKit replay. The bundled CLI passed persistent event delivery and its Chromium demonstration. The current host reported the stream window hidden during three WebKit stream attempts. The archive and its checksum are preserved on persistent local storage. [Post-reboot Intel package receipt](../artifacts/macos-stream-package.json)

Use `python3 tests/desktop.py --stream-hidden` in a locked desktop session to verify the failure path. It checks that the smoke process reports the visibility requirement, exits with status 1, and stops its private collector. Use `--stream` in an unlocked session with the window visible to verify persistent delivery.

On Intel, a locked-session regression exited cleanly in 18.07 seconds including setup. The smoke process itself took 13.96 seconds and recorded a clean collector stop. The same rebuilt host passed ordinary WebKit replay and fresh-state Launch Services. A visible-window delivery check remains open for this build. [Hidden-window regression receipt](../artifacts/macos-stream-package.json)

The Intel archive built from `2f3fb85` includes the desktop smoke cleanup and the updated observations API. The extracted, ad-hoc signed bundle passed installation, upgrade, rollback, Launch Services, WebKit replay, the Chromium demonstration and persistent event delivery through the bundled CLI. Both direct and Launch Services WebKit streaming attempts reported a hidden page. A diagnostic-only build reported an on-console session and an ordered window with no visible occlusion region. Visible-window streaming remains open for this archive. [Integrated Intel package receipt](../artifacts/macos-stream-package.json)

The Intel archive built from `67a4755` includes contextual evidence controls, the 12-worker default and event subscription after the selected dashboard view renders. Its extracted bundle passed installation, upgrade, rollback, Launch Services, WebKit replay, the Chromium demonstration and bundled CLI streaming. The locked-session check verified that the private service stopped after the WebKit visibility diagnostic. Visible-window streaming, Developer ID signing and notarization remain open. [Intel package receipt at 67a4755](../artifacts/macos-stream-package.json)

The ad-hoc Intel archive built from `923808a` passed install, upgrade, rollback, Launch Services and WebKit replay after ZIP extraction. The bundled CLI passed persistent event delivery, the Chromium demonstration, sensor outbox recovery after a lost acknowledgement, and native TLS delivery through LaunchAgents. The Radio monitor and Network context checks used a simulated receiver. The locked WebKit test confirmed a clean stop of the private service. Visible streaming for this archive requires an unlocked session. [Intel package receipt at 923808a](../artifacts/macos-stream-package.json)

The Intel archive from `55c5e01` passed installed authenticated persistent event delivery in visible WebKit, along with install, upgrade, rollback and fresh-state Launch Services. The bundled CLI passed persistent streaming and the Chromium demonstration. Its dedicated findings response matched the original verified observation record. [Intel package receipt at 55c5e01](../artifacts/macos-stream-package.json)

The Intel archive from `171da81` includes the retained radio playback fix. The extracted bundle passed strict signature verification. All 115 files matched the assembled bundle by mode and SHA-256, and the packaged radio UI matched the Chromium-qualified source. The installed app passed upgrade, rollback, fresh-state Launch Services and authenticated streaming in visible WebKit. The bundled CLI separately passed stream resumption and the isolated Chromium demonstration. [Intel package receipt at 171da81](../artifacts/macos-stream-package.json)

The Intel archive from `c842421` passed extraction, strict signature verification, installation, upgrade, rollback and fresh-state Launch Services. In visible WebKit, the installed app received an authenticated persistent event page, opened the finding's evidence dialog and checked that the verified measurement matched the disclosed JSON record. The bundled Chromium demonstration also passed. [Intel package receipt at c842421](../artifacts/macos-stream-package.json)

The Intel archive from `989f5f8` passed the installer, Launch Services and visible WebKit tests. Its installed CLI served an authenticated report preview, exported the same JSON bytes after the clock advanced, and rejected the export after a fixture observation changed. Chromium exercised manual and saved PackWrite downloads and an observation-bearing evidence bundle. [Intel package receipt at 989f5f8](../artifacts/macos-stream-package.json)

The Intel archive from `96e7d56` passed the installer, Launch Services, visible WebKit streaming and the native report download check. The embedded app saved a synthetic report to a private test destination. The test verified the bundle digest and the count of 36 reported measurements. The archive uses local ad-hoc signing. Hands-on Save dialog and VoiceOver checks and Developer ID distribution remain open. [Intel package receipt at 96e7d56](../artifacts/macos-stream-package.json)

The Intel archive from `237497f` passed installation, strict signature verification, fresh-state Launch Services and the native report download and streaming checks. Its installed CLI passed the scoped router HTTPS fixture. A scheduled monthly network health report matched the retained measurements in the manual report, and its saved bundle verified offline. Production router hardware qualification remains open. [Intel package receipt at 237497f](../artifacts/macos-stream-package.json)

The Intel archive from `e3656af` passed strict signature verification, installation, native report download, authenticated streaming and fresh-state Launch Services. The installed dashboard served receiver discovery with authentication and current-source checks. Its probe matched the installed CLI result and found zero known receiver USB identifiers. [Intel radio discovery archive receipt](../artifacts/macos-stream-package.json)

The Intel archive from `b2bc1c1` passed installation, upgrade and rollback, fresh-state Launch Services, strict ad-hoc code signature verification, and persistent event streaming through the packaged CLI. The hidden WebKit check stopped the private service and reported that visible-window streaming required an unlocked desktop session. Visible WebKit streaming and native report download remain open for this archive. [Current Intel package receipt](../artifacts/macos-stream-package.json)

The Intel archive from `18b305e` passed strict signature verification and matched all 123 assembled files by mode and digest. It passed installation, Launch Services, embedded WebKit synthetic replay, and authenticated persistent streaming through the packaged CLI. Upgrading from `b2bc1c1` and rolling back preserved all 36 verified synthetic observation digests. The visible WebKit stream and report-download check requires an unlocked desktop session. [Current Intel archive receipt](../artifacts/macos-stream-package.json)

To qualify streaming on the hosted Apple Silicon runner, choose **Run workflow** in **Apple Silicon desktop qualification** and enable **stream**. That mode builds the pinned Kujo source with the locked dependencies and requires persistent event delivery in the API and in the installed WebKit app. A successful run produces `Overwatch-macos-arm64-stream.zip`.

After the native window unlocks, focus starts at the command center’s destination selector. The skip link moves focus to the observation filters. These focus targets work in the macOS WebKit and Windows WebView2 previews. [Desktop focus verification](verification.md#native-desktop-focus-checkpoint)

Kennel can handle deterministic source and registry packages. The inspected Kennel workflow does not assemble native macOS bundles, embed a WebKit host, or sign Apple code. Overwatch uses a local platform build script for this native distribution step.

## Windows x64 desktop preview

Extract the Windows x64 desktop ZIP to a local folder and open `Overwatch.exe`, or run `.\install-windows.ps1` from the extracted folder to install it for your user. The installer prints the executable path under `%LOCALAPPDATA%\Programs\Overwatch` by default. The ZIP bundles Kujo and the workstation adapter. Install PowerShell 7.2 or newer in the standard x64 location and the Microsoft Edge WebView2 Runtime before opening the app. [WebView2 Runtime distribution](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution)

The qualified desktop ZIP's Kujo executable imports `VCRUNTIME140.dll`. If Windows reports that the DLL is missing, install the supported x64 Visual C++ v14 Redistributable. [Package dependency inventory](../artifacts/package-dependencies.json) · [Microsoft Visual C++ Redistributable](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist/)

The window opens a private, read-only command center and starts the collector. Configure Network collection and health probes through `overwatch.ps1` from the extracted folder. State is stored in `%LOCALAPPDATA%\Overwatch` by default. Close Overwatch to stop its services. If you lock the command center, close and reopen the window to create a fresh session. [Windows PowerShell commands](operations.md#windows-headless-preview)

For a source build, install the Visual Studio x64 C++ tools and Windows SDK, and put Kujo 1.10.0 on `PATH`. Run `scripts/build-windows.ps1 -Desktop`, then open `.build/Overwatch.exe`. For a distributable ZIP, run `scripts/package-windows.ps1 -Desktop` with a new destination, the Kujo executable and its release notices. The build verifies the pinned WebView2 SDK before linking its loader and includes the Microsoft notices. [WebView2 SDK](https://www.nuget.org/packages/Microsoft.Web.WebView2/1.0.4370.26)

To qualify streaming through the private session and installed WebView2 window, choose **Run workflow** in **Windows headless qualification** and enable **stream**. That mode builds the pinned Kujo source and produces `Overwatch-windows-x64-stream.zip` when the checks pass. Set `$installed` to the installed stream-capable bundle directory and run `python tests/windows_desktop.py "$installed/overwatch.ps1" "$installed/Overwatch.exe" --stream` from the source checkout to repeat the desktop checks.

To upgrade, close the application and its services, extract the new ZIP, and run `.\install-windows.ps1 -Upgrade` from the new folder. The installer checks the package file manifest before switching application folders and retains the prior build as `Overwatch.previous`. Run `.\install-windows.ps1 -Rollback` to switch back. Move the retained build aside before another upgrade. Use `-Destination` consistently if you installed to a custom folder.

Verify the ZIP checksum in the release receipt before running its installer. The preview ZIP is unsigned. Private state stays in its own directory through installation, upgrades and rollback. If an older build requires a different database schema, use a compatible state backup. To uninstall, close the app and remove the application folder, any retained application copy, and the sibling `Overwatch.install.lock` file after the installer exits.

## Linux GTK desktop preview

Use the Linux x86-64 or ARM64 bundle in a graphical session. On Ubuntu 24.04, the desktop launcher uses `python3-gi`, `gir1.2-gtk-3.0`, and `gir1.2-webkit2-4.1`. Run `overwatch-linux/bin/overwatch-desktop` from the extracted bundle, or run the installer and open `overwatch-desktop` from the installed `bin` directory. [Ubuntu WebKitGTK package](https://packages.ubuntu.com/noble/gir1.2-webkit2-4.1) · [Linux installation](operations.md#linux-headless-preview)

The window opens the writable command center in nonpersistent WebKitGTK. It verifies its private IPv4 loopback service before unlocking with a fresh session key. Service verification has a 30-second deadline. Once the service verifies, the embedded browser has up to 60 seconds to render the command center. The window identifies which stage failed or reports the local service exit status. Closing the window stops the local service and collector. State defaults to `$XDG_STATE_HOME/overwatch` or `$HOME/.local/state/overwatch`. If you lock the dashboard, reopen the window to begin a new desktop session. For source development, build the native adapter, put Kujo on PATH, and run `/usr/bin/python3 desktop/linux.py`.

Choose **Download** in the GTK command center to open its Save dialog. Pick a local destination and a new filename. Use `--report-download` in place of `--stream` in the installed WebKitGTK test to verify a report bundle saved by the native window.

The x86-64 archive from `ea0d9d0` passed installed WebKitGTK streaming on Debian 12 under Xvfb. It replayed 36 observations, received an authenticated persistent event page, then removed its temporary key and stopped the private service. Desktop menu registration, launch-path handling and removal also passed. Earlier archives passed these desktop checks on Ubuntu 24.04 and Debian 12. With `installed` set to the installed bundle directory, run `xvfb-run -a /usr/bin/python3 tests/linux_desktop.py --stream "$installed/bin/overwatch" "$installed/bin/overwatch-desktop"` from the source checkout. [Linux WebKitGTK qualification](../artifacts/linux-gtk-stream-package.json)

The x86-64 archive from `545a878` passed extraction, upgrade from `ea0d9d0`, rollback and installed WebKitGTK streaming in a Debian 12 QEMU guest. The packaged diagnostics and spectrum scripts matched the source. The installed app replayed 36 observations, received an authenticated persistent event page and stopped its private service. After rollback, all 36 observation digests verified. Menu registration and removal passed for the installation path with spaces. [x86-64 WebKitGTK package receipt at 545a878](../artifacts/linux-gtk-stream-package.json)

The x86-64 archive from `5656e6e` passed upgrade, rollback and authenticated event delivery in the installed headless and WebKitGTK applications on Debian 12 in QEMU. The installed report API returned the exact preview bytes and rejected a mismatched snapshot. Host Chromium exercised manual and saved PackWrite downloads and an observation-bearing evidence bundle against the guest dashboard. [x86-64 WebKitGTK package receipt at 5656e6e](../artifacts/linux-gtk-stream-package.json)

The x86-64 archive from `0a7d5bc` passed the installed GTK report download test on Debian 12 in QEMU. The embedded window saved a report bundle after a delay in destination selection. The test verified the bundle digest and 36 reported measurements. Installed headless streaming, GTK streaming, upgrade and rollback also passed. Hands-on Save dialog and physical desktop checks remain open. [x86-64 WebKitGTK package receipt at 0a7d5bc](../artifacts/linux-gtk-stream-package.json)

The x86-64 archive from `6cc2f7a` passed upgrade from `0a7d5bc` and rollback in a path containing spaces. All 36 observation digests verified after rollback. The installed adapter passed private USB and resolver fixtures as an unprivileged user. The authenticated receiver endpoint matched the CLI probe, and the guest reported that its USB discovery tree was unavailable. The installed GTK window received a persistent event page, saved a report with a verified digest and 36 synthetic measurements, and stopped its private service. Physical receiver attachment and hands-on Save dialog checks remain open. [x86-64 receiver and desktop receipt](../artifacts/linux-gtk-stream-package.json)

The ARM64 archive from `d5b76e4` passed the installed streaming test under Debian 12 QEMU with Xvfb. It authenticated, focused the dashboard, displayed 36 observations, received a persistent event page, and cleaned up the listener, session key and collector. Upgrading from the previous archive and rolling back also passed. The full smoke process took 66.513 seconds. Physical ARM64 desktop verification remains open. [ARM64 package receipt](../artifacts/linux-arm64-stream-package.json)

The ARM64 archive from `e68bbe4` passed the installed GTK report download test on Debian 12 in QEMU under Xvfb. The embedded window saved a report bundle after a delay in destination selection. The test verified the bundle digest and 36 synthetic measurements. Install, upgrade and rollback in a path containing spaces passed, and the rolled-back headless app delivered an authenticated live event. All 36 observation digests verified after rollback. Hands-on Save dialog and physical ARM64 hardware checks remain open. [ARM64 report download receipt](../artifacts/linux-arm64-stream-package.json)

The ARM64 archive from `6cc2f7a` passed installed streaming, upgrade and rollback on Debian 12 under QEMU. The installed adapter passed the unprivileged USB and resolver fixtures in a private mount namespace. The dashboard's authenticated receiver endpoint matched the CLI probe. The guest exposed no USB discovery tree. GTK saved a report bundle with a verified digest and 36 synthetic measurements. Physical receiver attachment remains open. [ARM64 receiver and desktop receipt](../artifacts/linux-arm64-stream-package.json)

To add Overwatch to your applications menu after a per-user install, run `./overwatch-menu install` from the installed `bin` directory. Use the same directory for `./overwatch-menu remove` before uninstalling or moving the bundle. The entry lives under `$XDG_DATA_HOME/applications` or `$HOME/.local/share/applications`. Upgrades and rollbacks at the same installation path keep the shortcut valid. [Freedesktop menu install locations](https://specifications.freedesktop.org/menu/latest/locations.html)
