# Authorized asset registry

Open **Authorized equipment** in the local dashboard to register an asset, inspect its profile and history, correct a field or record an observation link. The registry uses an operator-chosen stable ID and scope. Register only equipment you are authorized to monitor.

```sh
./overwatch register lab-workstation "Lab workstation" computer authorized-lab
./overwatch assets
./overwatch asset lab-workstation
./overwatch asset lab-workstation 1796067500
./overwatch asset-revise lab-workstation correction.json
./overwatch asset-evidence lab-workstation link OBSERVATION_SHA256 "Confirmed on the registered lab workstation"
```

The registry accepts computer, mobile device, router, access point, server, camera, IoT device, Bluetooth peripheral, sensor, SDR receiver, development board, and other. Use hyphenated category names in the CLI. Legacy records may also use `peripheral` or `receiver`.

A correction carries the displayed revision and a reason. A stale revision returns a conflict and keeps the newer record. The ID and scope are permanent. Authorization is `authorized`, `owned` or `revoked`. Identity confidence is `declared` or `operator-confirmed`, which records the operator's assessment. An observation link has its own evidence and does not change that assessment.

```json
{
  "revision": 1,
  "reason": "Verified the model against the equipment label",
  "authorization": "owned",
  "identity_confidence": "operator-confirmed",
  "profile": {
    "manufacturer": "Example manufacturer",
    "model": "Workstation A",
    "interfaces": ["en0"],
    "operational_importance": "important",
    "expected_availability": "scheduled",
    "operating_characteristics": "Used during maintenance windows",
    "tags": ["workstation"]
  }
}
```

The revision number in this example is illustrative. The profile accepts `manufacturer`, `model`, `interfaces`, `network_identifiers`, `bluetooth_identifiers`, `expected_availability`, `operational_importance`, `operating_characteristics`, `sensors`, `routers`, `tags`, and `notes`. List fields accept up to 16 distinct entries. Expected availability is `unspecified`, `continuous`, `scheduled` or `on-demand`. Operational importance is `unspecified`, `routine`, `important` or `critical`. The evidence inspector shows the operator's importance assessment for a verified observation linked to an authorized asset at the current view's cutoff. Severity and confidence continue to come from the detector. The [alert rules](alerts.md) control availability detection. Enrolled sensors must share the asset's scope. Adding a router profile is an explicit authorization decision by the operator.

Linking an observation requires its digest and your evidence for the association. Overwatch verifies that the retained reading belongs to an eligible source and that its payload matches the digest. Eligibility includes a local workstation observation for a computer, a positive authorized Bluetooth detection, an associated enrolled sensor's good measurement, or a recorded status or measurement from an associated router profile. Each retained sample can have one current asset link. Similar measurements, vendor names or timestamps cannot establish an identity. The last verified observation is the most recent currently linked measurement at the chosen cutoff. It records the operator-approved association and sample time.

Use `asset-evidence ID unlink DIGEST REASON` to correct an association. Revocation withdraws current links and retires active topology dependencies. Reauthorizing the asset requires explicit new links. Revision and link history remain available for playback. Raw retention can expire a linked observation while preserving its digest, sample time, and association history. The registry keeps up to 256 revisions and 512 observation links per asset.

The asset list and equipment report use the registry summary. The authenticated detail view includes private identifiers, notes, full revisions and links. An explicit Citadel asset export shares the selected asset category and pseudonymous reference at the export cutoff. Browser editing is available in the current local registry.

Use [authorized Wi-Fi access point bindings](wifi.md#authorized-access-point-history) to attribute current CoreWLAN link measurements to an access point registered here.

From a verified observation that has an active authorized registry link, choose **Inspect linked equipment** to open its asset record. Historical evidence opens the asset at the same playback cutoff. [Navigation verification](../artifacts/asset-registry.json)

Use [Intelligence timeline filters](dashboard-layouts.md#intelligence-timeline-filters) to find events by historical asset ID, scope or exact tag. The timeline uses explicit evidence links and the registry revision at the playback cutoff.
