# Wi-Fi link diagnostics

Enable the Wi-Fi collector in **Collection modules** or through the CLI. With the measurement source selected, open **Wi-Fi link diagnostics** and choose an observed link and band. The panel displays the latest observed signal, preceding-window comparison, channel distribution, sample table and evidence-linked configuration changes.

```sh
./overwatch module wifi enable 60
./overwatch wifi local local workstation
./overwatch wifi local local workstation SINCE UNTIL 5
```

The macOS adapter reads the default Wi-Fi interface's currently associated link. Each successful poll uses one timestamp and commits together. Measured fields include signal and noise in dBm and negotiated link rate. Current channel, band, channel width, active PHY and security mode use the values CoreWLAN actually returns. Unavailable fields stay blank in storage and appear as unavailable in the panel. A power or RSSI query failure appears in module health and creates no observation. See [CoreWLAN interface](https://developer.apple.com/documentation/corewlan/cwinterface) and [channel](https://developer.apple.com/documentation/corewlan/cwchannel) references.

SNR is signal minus noise from the same poll when both agree with that ordering. Primary center frequency derives from the reported band and channel. The distribution counts observations. The overlap chart plots a 20 MHz interval around each known primary center on a separate frequency axis per band. Intervals that overlap represent same-band primary centers less than 20 MHz apart. The configured width appears separately. These measurements provide no estimate of airtime occupancy, concurrent transmitters, full-width channel geometry or confirmed interference. See the [channel frequency reference implementation](https://linux.googlesource.com/linux/kernel/git/torvalds/linux/+/4b11f2336e23d5c55b76591bd8ac39b059f68ad0/net/wireless/util.c).

The last 24 hours is the default window, anchored to the selected cutoff for live sources and to the last visible fixture reading for synthetic replay. An explicit window can span up to 31 days. Up to 200 good associated-link reads per window are used, with a preceding window of the same duration for comparison. The filter applies to retained samples, including bands that share a channel number. Legacy channel observations may have an unknown band. A configuration change compares consecutive good samples with a value on both sides. The timestamps bracket the observation of the change. They do not establish its exact time or which access point changed.

General link collection omits network identifiers. The remote sensor protocol and Citadel summary exchange retain their previous fields. Access point attribution uses the opt-in binding below.

## Nearby channel survey on macOS

In the current **Local** view, open **Wi-Fi link diagnostics** and choose **Read cached channels**. The table shows the CoreWLAN record count and primary frequency for each channel. **Band** filters the table and the primary channel overlap chart. The dashboard reads the default interface’s cache on request. Use the CLI to select a different interface or explicitly request a fresh scan.

```sh
./overwatch wifi-survey
./overwatch wifi-survey cache en0
./overwatch wifi-survey scan en0
```

`cache` is the default and reuses the operating system’s existing results without initiating a new scan. Those results may include older observations. `scan` requests one CoreWLAN broadcast scan. Run it only where you have permission to survey nearby networks. The time in `read_at` is when Overwatch read the results, expressed in Unix seconds. CoreWLAN provides the records and Overwatch derives each primary frequency from its band and channel. [Apple CoreWLAN interface](https://developer.apple.com/documentation/corewlan/cwinterface) · [Apple CoreWLAN scan method](https://developer.apple.com/documentation/corewlan/cwinterface/scanfornetworks(withname:includehidden:))

Overwatch reads channel metadata from the returned records and omits network names, access point addresses, and per-network signal values. Channel counts describe operating-system records. They do not establish the number of distinct transmitters, airtime utilization or interference. The overlap chart uses a fixed 20 MHz interval around each primary center. Results stay in the immediate CLI or dashboard response and are excluded from retained telemetry, playback, and exchange. The request reports empty results, unavailable interfaces or permissions, and adapter limits separately where CoreWLAN provides enough information. More than 512 source records exceeds the survey limit. `discarded_records` counts results without a usable band and channel.

## Authorized access point history

Register an access point in the asset registry. Write the BSSID from the owner's records to a private local file, then opt in to matching that address. The adapter reads the currently associated interface without performing a discovery scan. It retains a network name and interface name only after matching an approved binding. CoreWLAN may leave the association identifier or network name unavailable. The live aggregate metrics continue independently. [CoreWLAN BSSID](https://developer.apple.com/documentation/corewlan/cwinterface/bssid()) · [CoreWLAN SSID](https://developer.apple.com/documentation/corewlan/cwinterface/ssid())

```sh
./overwatch register lab-east "Lab East" access-point authorized-lab
./overwatch wifi-ap-bind lab-east /private/path/lab-east-bssid.txt
./overwatch wifi-aps
./overwatch wifi-ap lab-east
./overwatch wifi-ap-unbind lab-east
```

The binding is an exact, explicitly registered address. The native adapter checks that the association identifier agrees before and after sampling. The collector rechecks authorization when committing the poll. Revoking the binding or its registry asset ends attribution. Matched polls reference the original observation digests. Raw retention expires the access point metadata with the signal sample.

In **Wi-Fi link diagnostics**, select an authorized access point to inspect its signal history, reported network name, channel and security changes, and the original measurements. Select a second access point to compare the same period and band. A shared reported name keeps both identities separate. Network names and interfaces for unauthorized associations are omitted. The asset listing, regular Wi-Fi summaries and Citadel exports omit bound addresses and private access point metadata.

**Shared network name** appears when the selected access point and another authorized binding reported the same exact, nonempty name in their latest eligible polls. It uses the current time window across bands. Each access point has its own observation timestamp and signal evidence link. Historical playback applies both the ingestion cutoff and the binding and authorization state at that cutoff.

The signal arc shows the most recent good reading in the chosen view. A longer arc means stronger received signal, clipped to a range of −90 to −40 dBm. The arc conveys signal strength only. Its accessible description includes the source and recorded time. The link observations table names each signal evidence button by its value and recorded time.

The signal chart labels the actual period covered by the plotted good readings. Click a point or use **Recorded reading** with the keyboard to highlight that measurement. **Inspect selected reading** opens the underlying signal record.

A gap in the history means the workstation recorded no eligible association during that interval. It can also reflect a missing identifier, stopped collection or a connection elsewhere. Access point availability away from this workstation and airtime utilization require separate measurements.

## Quality score and channel advice

The quality score uses an engineering heuristic named `wifi-link-quality-v1`. A usable pair contains good signal and noise readings for the same observation timestamp and link. Authorized access point pairs come from the exact matched poll. For each pair, scale signal from −85 to −50 dBm and signal-to-noise ratio from 10 to 35 dB. Each scale runs from 0 to 100 and clips values outside its range. Apply equal weights, average across pairs and round to a whole number. Three pairs are required. The API and dashboard report coverage and the preceding score under the same rule. A count of pairs below 10 dB SNR can help identify periods with limited signal margin. The score characterizes the observed signal and noise, independently of traffic performance. Airtime utilization is unavailable from this collection path.

Channel advice applies to an active access point marked **Owned** in the asset registry at the selected cutoff. Overwatch compares previously observed 20 MHz primary channels for that same binding and band. Both the latest observed channel and each candidate need three paired samples. A prior channel enters the advice only if its rounded score exceeds the latest channel's score by at least 10 points. Eligible ties use the lower channel number. Channel samples reflect different collection times. A candidate is a channel to re-test if the router offers it, and channel changes remain manual. When no candidate qualifies, the panel advises automatic channel selection where supported. For an observed 2.4 GHz width above 20 MHz, it also suggests reviewing a 20 MHz setting. [Apple router and access point settings](https://support.apple.com/en-us/102766)

The workstation association history uses retained local collector transitions. A ready poll followed by an unavailable associated signal records an observed interruption, and a ready poll following that state records restored signal. Adapter failures and collection changes break the chain. The event projection spans all bands and stays separate from individual access point history. It gives no estimate of total connected time, and unavailable signal can include an OS or adapter reporting gap.

The association history highlights the largest group of three or more observed interruptions within 15 minutes and lists each recorded time. Interface changes, collection changes, and adapter failures start a new comparison. A playback cutoff restricts the calculation to the events available in that view.
