# Environmental baseline policies

A series is identified by source, module, sensor, subject and metric. For example, workstation Wi-Fi signal and readings from an enrolled sensor use distinct baselines. A series starts with a seven-day rolling window. The detector uses at most 32 preceding good samples and requires at least five. It excludes prior deviations and readings of limited quality. Channel is a categorical measurement.

Select a numeric series in **Measurement history** and open **Environmental baseline**. The panel shows the current and previous policies, each policy's sample count and maturity, and its mean when enough evidence is available. An authenticated operator can approve a rolling policy, freeze samples or reset the series. Historical playback shows the policies known by the cutoff and disables changes. The **Baseline Comparison Report** evaluates up to 12 series at their latest measurements in the selected report interval.

Open **Current baseline statistics** or **Previous baseline statistics** for the selected policy’s median, 10th and 90th percentiles, median absolute deviation, sample standard deviation and median trend per hour. **Inspect latest baseline sample** opens the retained evidence. The API and CLI also return sample variance, the exact sample time bounds and the ordered digests, newest first. Each summary uses the same eligible observations as its policy’s mean. Statistics require a mature baseline and a common measurement unit.

Percentiles use linear interpolation at rank `(n − 1) × percentile` after sorting, with ranks starting at zero. Median absolute deviation is the median distance from the median. Sample variance divides squared deviations from the mean by `n − 1`. The median trend groups samples at the same timestamp by their median, then takes the median slope across pairs of distinct timestamps. A trend requires at least three distinct timestamps and describes the observed span. The rolling-deviation detector continues to use its existing mean and standard deviation rule.

The installed Intel CLI and authenticated API returned the same summaries for the synthetic fixture and verified the linked sample. The labeled detector fixture produced byte-identical classification and replay results before and after the change. [Verification receipt](../artifacts/baseline-statistics.json)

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

## Schedule a baseline evaluation

```sh
./overwatch schedule baseline-health baseline-evaluation local 60
./overwatch job-runs baseline-health
./overwatch job-result RUN_ID
```

Choose `local`, `sensor`, `router`, or `synthetic` to evaluate separately retained measurements every 5 minutes to 30 days. A run examines the most recent 1,024 stored observations in the selected source and evaluates the latest good numeric reading in up to 32 eligible series from the preceding 24 hours. Synthetic replay uses its latest retained measurement as the window endpoint. Modules in rules-only mode are excluded.

The receipt uses the current baseline policy, including frozen membership, calendar grouping, and the configured minimum. Each assessment identifies the measured observation and its policy version. A reset can yield `awaiting-new-reading`. A series below its sample minimum yields `insufficient-data`. The remaining assessments give the mean, delta, and threshold used for the comparison. The result indicates when the bounded observation window contains more candidate series than the run can assess.

The scheduled evaluation reads retained observations and policies and writes to private workflow history. Findings, alert handling, and policy changes have their own controls. Read the JSON result from the CLI or open the completed run in the authenticated **Reports and workflows** panel. [Scheduled baseline evaluation verification](../artifacts/scheduled-baseline-evaluation.json)

## Finding deviation plot

Open a rolling-deviation finding for review and select **Reproduce analysis**. The plot shows the original baseline observations and the finding observation against a zero line at the reproduced mean. Dashed lines show the detector's positive and negative trigger bounds. The horizontal axis uses measurement time and the vertical axis expresses deviation in the series unit. Hover on a point or select a reading from the evidence table to inspect the underlying observation.

The plot is available after the retained inputs and detector result verify. Expired or inconsistent evidence leaves the reproduction result visible in the finding review. Historical playback uses the same source and cutoff as the opened finding. The plot reuses the detector's persisted sample membership and threshold across later baseline policy edits.

Finding review reports measurement quality from the verified primary observation and evidence completeness from replay. Evidence can be complete when all required inputs verify and the recomputed result differs. Missing retained measurements make it incomplete, and invalid lineage or integrity makes it inconsistent. Unsupported replay methods leave completeness unverified. Detector severity and analytical confidence remain separate.
