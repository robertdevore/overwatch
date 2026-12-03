# Command center layouts

Use **Go to** to reach a module, evidence, reports, or collection diagnostics. The radio destination opens synthetic spectrum replay. Wi-Fi, Bluetooth, network, assets and sensors select their applicable source and module settings. The source, module and time filters remain available in every layout.

Open **Layout settings** to choose a display density and motion preference. Use the keyboard or the on-screen arrows to move a panel. **Show**, **Full width** and **Expand** control visibility, width and the initial expanded state. At small window widths, all panels use a single column. From the navigation menu you can open a panel for the current visit, even if the applied layout hides or collapses it. The selected source and playback time still determine which panels have data.

Unlocking moves keyboard focus to **Go to**. Press Shift+Tab to reach **Skip to observation filters**, then Enter to jump to the filters and Tab to reach **Source**. **Go** moves focus to the selected panel heading or disclosure. Escape closes an evidence record and returns focus to its opener when it is still present.

Six layouts are built in.

| Layout | Focus |
| --- | --- |
| Operations | All dashboard panels in the standard order |
| Wireless diagnostics | Wi-Fi, Bluetooth, readings and baselines |
| Network administration | Topology, router snapshots, equipment and sensors |
| Radio analysis | Synthetic spectrum, measurement history and archived readings |
| Intelligence review | Findings, alerts, timeline, baselines and reports |
| Minimal monitoring | Module health, alerts and recent measurements |

Load a preset or saved layout to edit a draft. Enter a name under **Save as** to keep a copy of its panel settings and choose **Apply layout** to save and activate the draft. Up to eight named layouts are available. Saving under the same name replaces that layout. Density and motion apply across layouts. Remove a saved layout and apply the change to remove it from storage. The dashboard loads the saved active layout after unlocking or restarting. Settings live in the workstation database alongside other local configuration.

Dashboard layouts contain display preferences. Collectors, authorization, data-source and playback filters, and workflow schedules are controlled elsewhere in the command center. If another dashboard window saves a newer revision, reopen Layout settings to load that revision before applying a new draft.

## Intelligence timeline filters

Open **Filter timeline** to narrow events by type, finding severity or confidence, sensor, subject, metric, exact evidence SHA-256, asset ID, authorized scope, or asset tag. Apply filters to the current source, module and time window. Overwatch applies the filters before selecting the latest 250 matching events. **Inspect evidence** opens the observation referenced by an event. **Clear filters** returns to the full timeline for the current view.

Reviews and hypothesis revisions use their parent finding’s severity, confidence, sensor, subject and metric. A review that links new evidence matches the linked digest. Operational events can match their recorded subject, and sensor enrollment and revocation events can match the enrollment ID. A metric filter selects observation-based or baseline events that carry that metric. The observation activity view retains its own source and time scope.

Asset, scope and tag filters use the same registry entry and the profile revision at the playback cutoff. Observation events match through exact evidence links active at that cutoff on an owned or authorized asset. Local registry audit events, including revocations, remain visible within their archived asset history. Sensor and router lifecycle events also match explicit associations on authorized asset profiles. A scope-only filter on **Enrolled sensors** also matches recorded events from sensors enrolled in that scope when the event occurred. Synthetic replay stays separate from the authorized registry.

```sh
./overwatch timeline synthetic 1780000000 1780000700 --module wifi --kind finding --severity advisory --metric signal
./overwatch timeline local --digest SHA256
./overwatch timeline local --asset lab-workstation --scope authorized-lab --tag workstation
```

## Measurement history charts

Select one measurement series, then choose **Time series**, **Area**, **Distribution**, **Paired scatter**, or **Time and value heatmap**. Each view uses the same bounded observation page and global filters. Quality can restrict the plot to good or limited readings. Zoom can show the last five minutes or hour ending at the selected playback cutoff or the latest displayed series time. The legend shows the source, actual measurement times and counts.

Time series and area views plot observations against measurement time. The area fill ends at the lower displayed bound. Recorded categorical codes use separate points and frequency bars. Numeric distributions group values into equal-width bins, with the upper endpoint included in the last bin. A heatmap groups numeric readings by time and value. Populated cells remain distinct from empty cells, and higher counts appear brighter. Hover over a bar or heatmap cell to see its range, count and quality. Clicking selects the latest retained reading represented in that group.

Paired scatter uses a second numeric series from the same source, subject and sensor. It pairs exact timestamps and uses the last retained sequence for each series when more than one reading shares that time. The plot shows how the measured values vary together at those timestamps. Select a point or use the keyboard-accessible **Reading** picker and **Inspect** buttons to open either underlying observation. Changing chart settings leaves the original samples intact.

## Observation activity

Open **Observation activity** inside Measurement history to see a radial timeline for the selected source and module. Choose a five-minute, fifteen-minute, or one-hour window. Live views end at the current time, synthetic replay ends at the latest loaded sample, and historical playback ends at the selected cutoff. The global start filter can shorten the interval.

The four fixed directions distinguish modules. Radius shows age, with the newest time near the center. Dots increase in size with the number of observations in each time bin. Diamonds indicate recorded events. Older marks fade while remaining visible against the plot background. A brief expanding ring highlights new activity when motion is enabled. The view honors both the OS preference and the dashboard's **Reduced** setting.

The activity table shows good and limited observation counts and event counts. Select a module's latest observation to inspect its retained evidence. The all-module local view can show registered assets whose verified evidence falls in the interval. Asset labels link to the registry. The scope and time interval appear above the chart, along with a notice when the latest-250 response cap is reached.

## Availability history

Open **Availability history** under Measurement history. Select **Live workstation** for registered Bluetooth equipment, **Enrolled sensors** for contact evidence, or **Router telemetry** for monitored gateways. The matrix covers six hours by default. Use the dashboard time filters to change the window or play back a cutoff. Each column shows the newest retained sample in its time bucket and the number and quality of samples. Select a populated cell to inspect the original measurement. The table scrolls horizontally on smaller screens. If keyboard focus is in the table, the dashboard applies refreshed rows after focus leaves.

Select **Live workstation** and the **Network** module to compare active-interface readings and ICMP reachability. Each cell also counts samples with no active interface or with some or all echo replies missing, so a recovery within the same time bucket leaves the earlier impairment visible. ICMP rows use opaque series labels.

When a selected interface is missing, its matrix cell shows **Interface missing** and links to the retained observation. When an explicit state and an active-interface count describe the same poll, the matrix counts the state once. Older counts and counts collected with interface state disabled still contribute history.

A Bluetooth miss means the registered device was not detected during that scan. Sensor contact reflects authenticated measurements or a recorded outage or recovery, so heartbeat-only traffic can leave a gap. Router cells report the configured gateway's monitored state. An empty cell means no sample was retained for that interval. Use alert history for policy-level availability decisions and recovery.
