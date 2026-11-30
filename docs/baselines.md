# Environmental baseline policies

A series is identified by source, module, sensor, subject and metric. For example, workstation Wi-Fi signal and readings from an enrolled sensor use distinct baselines. A series starts with a seven-day rolling window. The detector uses at most 32 preceding good samples and requires at least five. It excludes prior deviations and readings of limited quality. Channel is a categorical measurement.

Select a numeric series in **Measurement history** and open **Environmental baseline**. The panel shows the current and previous policies, each policy's sample count and maturity, and its mean when enough evidence is available. An authenticated operator can approve a rolling policy, freeze samples or reset the series. Historical playback shows the policies known by the cutoff and disables changes. The **Baseline Comparison Report** evaluates up to 12 series at their latest measurements in the selected report interval.

| Action | Result |
|---|---|
| Approve rolling policy | Choose a 1–720-hour window, a minimum of 5–32 good samples, and either all hours, the same UTC hour of day, or the same UTC day of week. The series adapts as eligible samples enter or age out of the window. |
| Freeze samples | Keep the exact eligible set of up to 32 samples in each mature time group. The detector evaluates later measurements against the retained members. Samples still expire on the normal retention schedule. |
| Reset baseline | Begin gathering a new baseline with the previous window, sample minimum and time grouping. Measurements arriving after the reset may qualify for the new baseline. |

Every change makes a new version and appears in the timeline. Approval against a stale version fails. Approving a rolling policy resumes adaptation after a freeze and honors the last reset. Freezing requires at least one mature group. If a group has too few retained samples, the detector waits for sufficient evidence before issuing new deviations for that group. For a frozen group, approving a rolling policy allows new eligible measurements to contribute again.

The CLI accepts the same series identity and the last observed version ID. Use version `0` when the default is still active.

```sh
./overwatch baseline local wifi local workstation signal
./overwatch baseline-approve local wifi local workstation signal 0 168 5 all
./overwatch baseline local wifi local workstation signal
```

Consult the returned version for `baseline-freeze` or `baseline-reset`, which take the same series identity followed by that version. An optional Unix observation timestamp on `baseline` evaluates the current and previous policy against that timestamp. The API also accepts a policy cutoff for historical comparison.

The finding records the policy version and selected observation digests. Reproduction checks the policy active at the observation sequence and recomputes the same detector. Retention can make evidence unavailable later. Early readings can include abnormal conditions before a series matures. Review initial samples and reset the baseline after a confirmed environmental change.
