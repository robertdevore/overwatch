# Event correlation and hypotheses

A finding's **Review** dialog lists the module, metric, observation time, source, sensor and subject. The measurement value and quality appear alongside the detector's severity, confidence and suggested check. **Inspect finding observation** opens the original evidence in the selected view. [Finding review verification](../artifacts/finding-visuals.json)

Open a finding's **Review** dialog and expand **Correlated findings and hypotheses**. The timeline plots the finding, linked detections and counterevidence on separate lanes across the recorded lookback, with the finding at zero seconds. The evidence relationship graph connects each observation to the finding. Related findings show the stored relationship and weight. Counterevidence has a text label and a dashed connector. Hollow timeline markers and an unavailable label indicate observations that cannot be inspected at the selected cutoff. Use the graph’s evidence buttons to open the retained observations with the keyboard or pointer. The panel also shows alternative explanations and analyst revisions at the selected cutoff. Timeline events identify analyst revisions. Reports cite observation digests and count related findings and recorded counterevidence.

## Authorized dependencies

Register both assets in the same authorized scope and use their observation subject identifiers as asset IDs. Add or remove a directed dependency explicitly through the local CLI.

```sh
./overwatch register uplink "Office uplink" router office
./overwatch register access-point "Office access point" access-point office
./overwatch dependency access-point uplink add
./overwatch dependencies
./overwatch correlation-policy router 120
```

Use `dependency DEPENDENT UPSTREAM remove` to revoke a relationship. Edits reject cycles and cross-scope edges. Correlation considers direct upstream assets and peers that share an immediate upstream asset. Removing a relationship affects future analysis. Historical findings preserve the evaluated links. Each source starts with a 120-second lookback. `correlation-policy` lists the current settings and accepts 15–900 seconds per source.

## Evidence weighting

Links require eligible findings in the same source with an earlier observation sequence and measurement time within the lookback. The same subject can link observations across modules when they share a sensor or use a registered asset ID. Direct and shared dependencies allow different subjects. Results contain up to eight links, selected in relationship priority order and then by recency.

Each link receives a base weight of four for a direct dependency, three for shared upstream, or two for a shared subject. The detector adds one point for activity within half the lookback, one when it finds an earlier ordered pair of the same measurement series among the last eight eligible anchor findings in seven days, and one for supported metrics moving in a shared degradation direction. These weights describe the evidence. They carry no probability or causal claim.

When a network or Wi-Fi degradation follows an adverse gateway measurement at its registered upstream asset, it can be counted under the existing upstream alert. A good zero-loss reading from the same upstream source and sensor during the interval is counterevidence for ongoing loss. It preserves a separate downstream alert and cannot rule out a brief outage. Findings retain their own evidence in either case.

## Verified registry relationships in finding review

Finding review can relate differently named observations when operators have linked their exact digests to authorized registry assets. It looks for earlier findings in the same observation source and asset scope. Each match must verify against its stored digest. Direct upstream, shared upstream, and same-asset matches use the asset authorization, active evidence links, and dependency history at the selected cutoff. The review uses the recorded detector lookback, or 120 seconds when the finding has no recorded correlation.

The dashboard links each match to its retained observation. The same evidence appears in the `registry_relationships` field of `overwatch hypotheses SOURCE ID [UNTIL]` and the authenticated hypotheses API. The response includes up to eight matches and indicates when additional candidates were omitted. Synthetic sources have no registry relationships. Registry evidence is evaluated at review time. The recorded detector result and alert history remain historical records.

## Managing explanations

The detector proposes a shared change and an independent change or measurement artifact for linked findings. Each remains open for review. Confidence shows whether supporting measurements are insufficient, from one stream, from multiple distinct module/sensor/subject streams, or contested by retained observations. Independent confirmation of cause requires separate validation.

For a custom hypothesis or revision, supply a name, explanation, missing information, suggested validation, status, and up to four observation SHA-256 digests on either side. Each digest must refer to a retained observation from the finding's source. A supported resolution requires supporting evidence, while a rejected resolution requires counterevidence. A revision preserves previous versions, and the history distinguishes references whose observations are no longer retained.

```sh
./overwatch hypotheses synthetic 29
./overwatch hypothesis-revise synthetic 29 revision.json
```

Pass the same JSON body to `POST /api/v1/hypotheses?source=synthetic&id=29`. A new hypothesis or the first revision of a detector proposal uses revision `0`. Later changes supply the current revision ID returned by the read API.

```json
{
  "name": "independent-change",
  "revision": 0,
  "statement": "The workload change may account for the observed timing.",
  "supporting": [],
  "contradicting": [],
  "missing": "A workload log from the same interval.",
  "validation": "Compare both observations with the authorized workload log.",
  "resolution": "open"
}
```

Historical playback supports inspection. Changes require the current finding. Analyst revisions are retained with their primary finding.
