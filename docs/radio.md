# Radio replay and receiver qualification

Select **Synthetic replay**, then **Radio**. Use the frame slider or **Play** to step through the validated demonstration. With the slider focused, use the arrow keys to step or Home and End to jump to the first and last frames. **From** and **Playback through** constrain the visible frames and their comparison history. The summary gives the current frame number within that window and its UTC timestamp. The panel title, accessibility labels and exported image identify the source as synthetic.

Use the band presets or enter a custom frequency range. The custom range snaps inward to the captured bin centers and requires at least two bins. The pan controls move that window by roughly one quarter of its width. A comparison overlays the previous frame or the first frame within the selected playback interval. The waterfall supports thermal and grayscale palettes and configurable dark and bright power levels.

Values are relative dBFS. Set an occupancy threshold to count bins at or above it. The per-frequency chart shows the fraction of visible frames above that threshold for each bin. The noise-floor estimate is the lower quartile of the selected frame's power bins. Changes compare the chosen reference frame; threshold crossings compare the preceding visible frame. Peaks mark up to three local maxima above the threshold. These calculations describe the synthetic fixture and provide no calibrated receiver measurements or transmitter attribution.

**Export PNG** pauses playback and locally downloads the current spectrum, waterfall, occupancy and noise-floor charts. The header includes the synthetic label, selected frame timestamp, frequency range, intensity scale, threshold and fixture digest. The waterfall displays up to 60 visible frames, newest first. Graphics calculations stay in the browser.

```sh
./overwatch radio-replay
./overwatch radio
```

The first command verifies and returns the bundled fixture. The second runs the native IOKit USB candidate probe. Only counts for recognized RTL-SDR and Airspy vendor/product pairs are shown. A USB match leaves frequency range, gain controls, bandwidth, sample rate, calibration and usable measurements unqualified until the receiver and driver can be checked together. This host had zero matching receivers and no RTL-SDR, Airspy or SoapySDR command tools on PATH. The application makes no live RF measurements on this setup.

The candidate probe is receive-oriented discovery through OS metadata. Driver capability and capture remain separate qualification work. RTL-SDR has a dedicated measurement library, Airspy publishes the checked USB identifiers in its receive library, and SoapySDR provides a driver-dependent abstraction. See the [RTL-SDR source](https://github.com/osmocom/rtl-sdr), [Airspy receiver library](https://github.com/airspy/airspyone_host/blob/master/libairspy/src/airspy.c), and [SoapySDR library](https://github.com/pothosware/SoapySDR).
