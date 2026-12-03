# Radio replay and receiver qualification

Select **Synthetic replay**, then **Radio**. Use the frame slider or **Play** to step through the validated demonstration. With the slider focused, use the arrow keys to step or Home and End to jump to the first and last frames. **From** and **Playback through** constrain the visible frames and their comparison history. The summary gives the current frame number within that window and its UTC timestamp. The panel title, accessibility labels and exported image identify the source as synthetic.

Use the band presets or enter a custom frequency range. The custom range snaps inward to the captured bin centers and requires at least two bins. The pan controls move that window by roughly one quarter of its width. A comparison overlays the previous frame or the first frame within the selected playback interval. The waterfall supports thermal and grayscale palettes and configurable dark and bright power levels.

Values are relative dBFS. Set an occupancy threshold to count bins at or above it. The per-frequency chart shows the fraction of visible frames above that threshold for each bin. The noise-floor estimate is the lower quartile of the selected frame's power bins. Changes compare the chosen reference frame; threshold crossings compare the preceding visible frame. Peaks mark up to three local maxima above the threshold. These calculations describe the synthetic fixture and provide no calibrated receiver measurements or transmitter attribution.

**Export PNG** pauses playback and locally downloads the current spectrum, waterfall, occupancy and noise-floor charts. The header includes the synthetic label, selected frame timestamp, frequency range, intensity scale, threshold and fixture digest. The waterfall displays up to 60 frames, newest first, with frequency and UTC labels. Each row represents one recorded frame, so time gaps do not expand the row spacing. Select a cell to pause playback and inspect its timestamp, frequency and measured power. From the keyboard, use **Waterfall frequency** to inspect a bin, then move the **Frame** slider to read that frequency at a different time. Incoming receiver frames preserve the inspected time while that frame is still retained. The **Spectrum bin values** table lists each bin for the selected frame. Graphics calculations stay in the browser.

Open **Spectrum bin values** to read the plotted power at each frequency in the selected band and frame. The table includes the reference frame when comparison is active and the percentage of visible frames at or above the occupancy threshold when history is available. Its caption identifies the active source and UTC timestamp. [Spectrum table verification](../artifacts/radio-bin-accessibility.json)

Select **Threshold crossings only** to find the frequencies that reached or exceeded the threshold or fell below it between the previous visible frame and the selected frame. Each row shows both power readings. The table gives the previous frame's timestamp even when the overlay compares a different frame. The first frame has no earlier comparison, and a standalone capture has no crossing filter. These changes are derived from the retained power bins and describe transitions across the chosen threshold.

```sh
./overwatch radio-replay
./overwatch radio
```

The first command verifies and returns the bundled fixture. The second runs the native USB candidate probe through IOKit on macOS and sysfs on Linux. Only counts for recognized RTL-SDR and Airspy vendor/product pairs are shown. A USB match leaves frequency range, gain controls, bandwidth, sample rate, calibration and usable measurements unqualified until the receiver and driver can be checked together. This host had zero matching receivers and no RTL-SDR, Airspy or SoapySDR command tools on PATH. The application makes no live RF measurements on this setup.

The candidate probe is receive-oriented discovery through OS metadata. RTL-SDR has a dedicated measurement library, Airspy publishes the checked USB identifiers in its receive library, and SoapySDR provides a driver-dependent abstraction. See the [RTL-SDR source](https://github.com/osmocom/rtl-sdr), [Airspy receiver library](https://github.com/airspy/airspyone_host/blob/master/libairspy/src/airspy.c), and [SoapySDR library](https://github.com/pothosware/SoapySDR).

In **Local measurements → Radio**, choose **Check connected receivers** to run the same USB discovery. The dashboard reports the candidate counts, an empty result, or an unavailable probe. The control is available in the current workstation view. USB identity alone leaves operating ranges and calibration unverified.

The Linux x86-64 package passed real adapter execution and isolated sysfs fixtures on Debian 12. The fixtures verified both receiver families and invalid attributes. The guest had no USB sysfs tree, so its ordinary probe reported discovery unavailable. Run the same isolated USB cases with `sudo unshare --mount --propagation private python3 tests/linux_resolvers.py .build/workstation`. The fixture switches the private namespace's sysfs view and runs the adapter as the invoking user. [Linux USB discovery receipt](../artifacts/linux-stream-package.json)

## Capture an RTL-SDR spectrum

On macOS or Linux, install the trusted `rtl_power` driver tool and connect an authorized receiver. Request one capture over a permitted frequency range. The example selects device index 0 and a 100 kHz span with a maximum 25 kHz bin width. Use `auto` or request a tuner gain in dB. The tuner determines the actual available gain and effective frequency range. [Upstream rtl_power implementation](https://github.com/osmocom/rtl-sdr/blob/master/src/rtl_power.c)

```sh
./overwatch radio-capture rtl_power 0 100000000 100100000 25000 auto
./overwatch radio-capture-clear
```

Use `rtl_power` from `PATH` or its absolute executable path. Select an index from 0 through 15, a band of 100 kHz through 2.8 MHz within 24 MHz through 1.7 GHz, and a maximum bin width of at least 1 kHz that yields two through 256 requested bins. The command asks the driver for one second of integration and allows at most 6.5 seconds and 16 KiB of output. Overwatch retains the latest successful set of averaged power bins in the private state directory. A failed acquisition preserves the previous capture. Capture clearance removes the saved snapshot.

Add `--no-store` before the driver to return the same validated spectrum JSON on standard output without saving a snapshot. Overwatch leaves any existing snapshot and radio history untouched. The one-off result does not appear in the dashboard or reports.

```sh
./overwatch radio-capture --no-store rtl_power 0 100000000 100100000 25000 auto
```

Choose **Local measurements → Radio** to display the latest capture with its timestamp, range, peak power and lower-quartile noise-floor estimate. Axis labels and PNG exports identify uncalibrated relative dB. A single capture shows the proportion of bins above the chosen threshold. The API and UI keep receiver snapshots separate from the synthetic replay.

The selected receiver frame shows its requested band, maximum bin width and tuner gain alongside the bin width reported by the driver. These settings come from the saved capture, including during historical playback. A requested gain describes the command sent to the driver.

## Preview a receiver in the dashboard

To enable one-shot previews, launch the local dashboard with `OVERWATCH_RTL_POWER` set to the absolute path to an installed `rtl_power` executable. The macOS desktop also accepts this setting when launched from that environment. An unset path leaves preview disabled.

```sh
OVERWATCH_RTL_POWER="$(command -v rtl_power)" ./overwatch dashboard
```

In the current **Live workstation → Radio** view, open **Receiver controls**. Choose the receiver index, start and end frequencies in Hz, maximum bin width, and tuner gain. **Measure spectrum** requests one bounded power frame. The preview displays uncalibrated relative dB and can be discarded in the same view. It does not add a snapshot, history frame, or report evidence. Export PNG remains available as a separate user action.

A dashboard request runs in the background, while commands and the monitor share a short receiver-access lease. An active monitor rejects a new preview. The result is held in process memory for one authenticated retrieval within 20 seconds. [Radio API contract](contracts.md#loopback-http-v1)

## Record rolling RTL-SDR power history

To allow finite recordings from the current writable **Radio** view, launch the dashboard with the configured driver and `OVERWATCH_RADIO_RECORDING=1`:

```sh
OVERWATCH_RTL_POWER="$(command -v rtl_power)" OVERWATCH_RADIO_RECORDING=1 ./overwatch dashboard
```

The macOS desktop accepts the same settings when launched from that environment. Keep the dashboard backend running during acquisition. Use a fixed gain in **Receiver controls**, choose an interval of 10–120 seconds and a total of 2–60 frames, then choose **Start recording**. The first saved frame replaces previous recording history. The run stops after the requested frame count, on capture failure, or when you choose **Stop spectrum recording**. The recording retains averaged power bins. With the opt-in unset, the dashboard can still preview with a configured driver.

Run the monitor in a terminal to retain recent spectrum frames. Use the same device and frequency arguments as a snapshot, specify a fixed tuner gain, then choose the interval in seconds (10–120) and the number of frames to retain (2–60). This example requests 12.5 dB gain every 15 seconds and retains the latest 40 frames.

```sh
./overwatch radio-monitor rtl_power 0 100000000 100100000 25000 12.5 15 40
```

In **Local measurements → Radio**, the latest frame and waterfall update with the dashboard. Use the time range and frame slider to inspect earlier retained frames. The history uses one frequency grid and its power remains uncalibrated. A newer explicit snapshot takes precedence in the current view. Time-filtered playback uses the retained frames.

During playback, incoming frames on the same frequency grid preserve the selected frame while it remains in retention. Playback stops at the frame that was newest when you pressed **Play**. Press **Play** again to include newly retained frames.

The Chromium integration check covers the rollover case. It expires an older fixture frame, appends a new one and verifies that playback advances from the same timestamp to the original endpoint.

The current Radio view shows the monitor state, the retained frame count and the latest retained frame time, including when no spectrum is available. Run `./overwatch radio-monitor-status` for the same information as JSON. An expired monitor lease means the previous process stopped renewing its recording lease. The monitor state describes the local recording process.

The monitor saves the most recent clean stop or application error code with its completion time. A failed acquisition leaves retained frames available. Clearing frames preserves this exit diagnostic. Forced exits that prevented a final write leave the lease to expire. Driver output stays out of the diagnostic.

Choose **Stop spectrum recording** in the current writable Radio view, or run `./overwatch radio-monitor-stop` from another terminal. The monitor stops cooperatively and its retained frames remain available. Use `./overwatch radio-monitor-clear` after the monitor stops to remove its frames. Only one monitor can write to the private history database. A new session replaces the existing history when it saves its first successful frame. A failed acquisition leaves prior data available. The monitor retains averaged power bins exclusively.

Once recording has stopped, choose **Delete retained spectrum history** and confirm the displayed frame count. The dashboard verifies the confirmed selection before deleting it. If another recording starts or the history changes, review the current view before confirming again. Standalone captures, saved reports, exports and backups have separate retention.

The subprocess, parsing, storage, display and source boundaries were checked with a simulated driver. Physical receiver operating range, gain and bandwidth behavior, calibration, and signal accuracy still require qualification. See the [receiver history verification receipt](../artifacts/rtl-sdr-receiver-history.json).

## Download and verify radio evidence

Choose **Download evidence JSON** in the Radio panel. The dashboard’s **From** and **Playback through** fields define the inclusive time window. Evidence contains the original recorded frequency grid and power bins. Use **Export PNG** to save the displayed frequency range and chart settings.

Local evidence includes up to 60 retained frames in timestamp order and the latest standalone snapshot if its timestamp falls in the window. The snapshot has its own entry and may use a different frequency grid. Each capture includes the exact JSON used to compute its original digest. For synthetic replay, the bundle includes the complete original fixture and identifies the requested time window. The verifier counts the synthetic frames in that window.

```sh
./overwatch radio-evidence local SINCE UNTIL > local-radio.json
./overwatch radio-evidence synthetic 1780000030 1780000090 > replay-radio.json
./overwatch radio-evidence-verify replay-radio.json
```

`SINCE` and `UNTIL` are inclusive Unix seconds and default to zero and the current time. The verifier reads the bundle without opening the workstation database. It checks the exact `evidence_json` bytes against the outer SHA-256 digest, then checks the attached digests, schemas, source, time bounds and history grid. The hashes check integrity. They carry no signature or claim about physical measurement accuracy. Verify a report’s radio evidence digest against the matching capture or fixture digest inside the bundle.
