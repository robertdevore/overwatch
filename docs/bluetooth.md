# Registered Bluetooth equipment

Overwatch measures aggregate Bluetooth advertisement callbacks when its Bluetooth module is enabled. It can also retain per-equipment readings for explicitly registered CoreBluetooth identifiers. Registration uses the UUID known to CoreBluetooth for equipment you own or administer. The registry stores that exact identifier under a user-chosen label and category.

```sh
./overwatch bluetooth-register desk-keyboard "Desk keyboard" keyboard PERIPHERAL_UUID
./overwatch module bluetooth enable 60
./overwatch bluetooth-equipment
./overwatch bluetooth-history desk-keyboard
./overwatch bluetooth-connection desk-keyboard
./overwatch bluetooth-signal desk-keyboard
./overwatch bluetooth-revoke desk-keyboard
```

The identifier must come from an authorized provisioning or diagnostic workflow on this Mac. Overwatch never enumerates nearby identifiers for enrollment. It matches only the exact CoreBluetooth identifier and leaves an unmatched mapping unchanged when identifiers rotate. See Apple's [CBPeripheral identifier documentation](https://developer.apple.com/documentation/corebluetooth/cbperipheral).

The dashboard's **Bluetooth equipment** panel shows adapter health, authorized equipment, retained discoveries, last detected time, signal samples, and connectability advertised in a discovery response. If a scan finishes without a match, Overwatch records non-detection for that window. This can occur when a device sleeps, stops advertising, or is out of range. An unavailable adapter reports a health condition instead of recording non-detections. Connectability describes the advertisement, while actual pairing and connection require separate evidence.

**Detection history** counts the retained scans with and without a match in the selected period. It lists changes between consecutive recorded outcomes, with the timestamp and evidence for both scans. Gaps represent time between recorded scans. The dashboard shows the latest 20 changes when there are more.

On macOS, choose **Check connection state** in the current workstation view to look up the selected registered identifier in CoreBluetooth. The check reports the returned peripheral's state, an unrecognized identifier, or an adapter status. It uses a lookup only and stores no readings. The Bluetooth identity policy and active registration govern access. Pairing and connections belonging to other clients require separate evidence. [CoreBluetooth peripheral lookup](https://developer.apple.com/documentation/corebluetooth/cbcentralmanager/retrieveperipherals%28withidentifiers%3A%29) · [CoreBluetooth connection state](https://developer.apple.com/documentation/corebluetooth/cbperipheral/state)

Use **Compare recent signal** to compare the last two retained RSSI measurements. Orientation and surroundings affect RSSI. It provides no distance estimate. Each observation links to its retained evidence. The main measurement history also graphs the aggregate advertisement count for the workstation. The playback cutoff limits the registry and observation history to data available at that time.

On macOS, choose **Measure signal now** in the current workstation view to listen for an advertisement from the selected registered equipment. A successful match reports the RSSI in dBm and its sample time. Measure again to compare with the preceding successful check while that equipment remains selected. A scan can also report that the device did not advertise during the window, that its signal metadata was unavailable, or that the adapter could not finish the scan. Compare changes in signal strength with awareness of orientation and surroundings.

The one-shot check uses the module’s configured adapter deadline and output limit. It requires an active registration, Bluetooth collection to be enabled, the authorized identity policy, and `ble_rssi` in the observation allowlist. Overwatch rechecks those settings after the scan. The result is ephemeral and does not feed history, availability alerts, or evidence bundles. The CLI returns the same single-check result.

The adapter allows up to five seconds for CoreBluetooth to become ready, then measures a full four-second advertisement window with default duplicate suppression. If the manager is still unknown after 1.25 seconds, Overwatch starts one alternate and keeps waiting for either manager within the same startup budget. The first ready manager starts the only scan. The startup budget and four-second scan leave one second for process overhead within the inherited ten-second Bluetooth poll limit. An explicit workstation timeout still applies when configured. When that retry yields a complete usable window, diagnostics record `OW-BLUETOOTH-STARTUP-RECOVERED`. A startup deadline failure records `OW-BLUETOOTH-INITIALIZATION-TIMEOUT`. If readiness is lost during that window, it discards the partial result. Module health distinguishes initialization timeout, controller resetting, unknown state during a scan, powered off, unsupported hardware, permission required, and an incomplete scan. Unregistered callbacks contribute only to the aggregate count. Overwatch retains no advertisement contents, device names from the air, raw manufacturer data or nearby UUID lists. The allowlist stays in private local state, including private database backups, and is passed to the adapter over standard input. The authenticated dashboard API and Citadel exports omit platform UUIDs. Revocation stops new per-equipment writes, including matches from a scan already in flight. Prior readings follow normal retention. [CoreBluetooth manager state](https://developer.apple.com/documentation/corebluetooth/cbmanager/state?language=objc)

The Intel macOS adapter was qualified for aggregate collection and a registered UUID with no match. Positive matches, RSSI, connectability, revocation, and retention-facing views were checked with deterministic fixtures. Live positive equipment matching and paired-device diagnostics remain unqualified.

Use [availability rules](alerts.md#monitor-expected-availability) to alert on consecutive successful scans without a previously seen registered device. The scan evidence supports non-detection in that location.
