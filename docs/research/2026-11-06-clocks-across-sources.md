# Clocks that disagree across data sources

## Plain-English summary

Every machine on a factory floor keeps its own clock, and those clocks are rarely identical. If the conveyor's clock says 10:00:00.0 and the robot's says 10:00:00.5, nobody can tell from those two numbers alone which event came first. The difference could be real, or one clock could simply be half a second off.

Plants deal with this in three ways. They synchronise clocks over the network: NTP gets to around a millisecond, and PTP gets below a microsecond with suitable hardware. They attach a "how good was this clock" flag to each timestamp. And their history databases record both the device's time and the time the data arrived.

Embodiq Edge cannot rely on any of that, so it does the honest thing: it lists reports in the order they reached its own clock. That is arrival order, not event order, and the two can differ.

Software can check some of this, but only partly. If a message arrives 2 seconds after the time written inside it, that could be a slow network or a clock that runs 2 seconds behind. With one-way messages the two cannot be separated. The one thing one-way data can prove is that a message "arrived before it was sent", which means two clocks disagree.

**Our recommendation:** keep arrival order, label it as arrival order, and treat Embodiq's own clock as a clock that can also be wrong. Show a per-source "apparent lag" that says what it does and does not prove. Never call it a measured offset, and never use it to adjust a recorded time.

---

Research date: 2026-11-06. Sources are specifications, standards bodies, first-party vendor documentation and source code, plus peer-reviewed papers for the measurement limits. Nothing was installed or run, and no Embodiq process was started or stopped; the code was only read. Sections headed "sources say" report the sources. Text labelled **Our inference** and all of section 6 are ours. Sparkplug page numbers are the printed ones in the [Sparkplug 3.0.0 specification](https://sparkplug.eclipse.org/specification/version/3.0/documents/sparkplug-specification-3.0.0.pdf). OPC UA references are to the v1.05 text on the [OPC Foundation reference site](https://reference.opcfoundation.org/). Section 7 lists what could not be read or verified.

Terms used below:

- **Offset**: the difference between two clocks at one moment.
- **Skew** or **drift**: how fast that difference changes.
- **ppm**: parts per million. 1 ppm is about 0.086 s per day.

## 1. What the specs define — sources say

### OPC UA

**Two timestamps, two owners** ([Part 4 §7.11](https://reference.opcfoundation.org/Core/Part4/v105/docs/7.11)).

- `sourceTimestamp` reflects "the timestamp that was applied to a Variable value by the data source". It "shall be UTC time and should indicate the time of the last change of the value or statusCode" (§7.11.3).
- Once assigned, it "never changes", and a Server relaying a value "shall always pass the source timestamp without changes" (§7.11.3). "[O]nly the originator of the data is allowed to apply the sourceTimestamp" (§7.11.4).
- It "should be generated as close as possible to the source of the value but the timestamp needs to be set always by the same physical clock". Only for redundant sources does it say "the clocks of the sources should be synchronized" (§7.11.3).
- If the source that applies the timestamp is unavailable, it "is set to null" (§7.11.3). The spec does not tell a client to substitute another time.
- For bad or uncertain status it reflects "the time that the source recognized the non-good status or the time the Server last tried to recover" (§7.11.3).
- `serverTimestamp` reflects "the time that the Server received a Variable value or knew it to be accurate" (§7.11.4). Each Server in a chain applies its own. It can keep moving while the value stands still: with an exception-based device it "would be updated every 0,5 seconds" although the last update came 3 minutes ago (§7.11.4).

**Synchronisation.**

- [Part 6 §6.3](https://reference.opcfoundation.org/Core/Part6/v105/docs/6.3) says security needs clocks "reasonably synchronized" for certificate expiry checks, and that "incorrect Timestamps on Data and Events could create interoperability issues".
- It adds: "Devices running embedded operating systems should support NTP."
- Failing that, an application can set its clock from the `ResponseHeader` timestamp of a Discovery Server, repeated "because clocks can drift over time".
- "Applications should log possible time synchronization errors." (same clause)
- Servers in a redundant set "shall be synchronized with respect to time", possibly through "a NTP service or a PTP service" ([Part 4 §6.6.2.2](https://reference.opcfoundation.org/Core/Part4/v105/docs/6.6.2.2)).
- No clause we found requires a Server, device and Client in a non-redundant setup to agree.

**UTC.** "All times in OPC UA are in UTC", but UTC has leap-second discontinuities, so some Servers use TAI internally and "shall convert" before exchange ([Part 6 §6.4](https://reference.opcfoundation.org/Core/Part6/v105/docs/6.4)).

**Other clocks OPC UA exposes.** These matter for section 4.

- `ServerStatus.currentTime`: "The current time (UTC) as known by the Server" ([Part 5 §12.10](https://reference.opcfoundation.org/Core/Part5/v105/docs/12.10)).
- `ResponseHeader.timestamp`: "The time the Server sent the response" ([Part 4 §7.33](https://reference.opcfoundation.org/Core/Part4/v105/docs/7.33)).
- `NotificationMessage.publishTime`: "The time that this Message was sent to the Client" ([§7.26](https://reference.opcfoundation.org/Core/Part4/v105/docs/7.26)).
- `RequestHeader.timestamp`: "The time the Client sent the request", used only for "diagnostic and logging purposes" ([§7.32](https://reference.opcfoundation.org/Core/Part4/v105/docs/7.32)).

**Events** repeat the pattern ([Part 5 §6.4.2](https://reference.opcfoundation.org/Core/Part5/v105/docs/6.4.2)). `Time` is "set as close to the event generator as possible" and intermediate Servers "shall not alter" it. `ReceiveTime` is "analogous to ServerTimestamp".

**Sampling delay.** "[T]he sampling by the OPC UA Server and the update cycle of the underlying system are usually not synchronized", which "can cause additional delays in change detection" ([Part 4 §5.13.1.2](https://reference.opcfoundation.org/Core/Part4/v105/docs/5.13.1.2)).

### Sparkplug B 3.0

- **Payload `timestamp`:** milliseconds since epoch, "MUST be in UTC", and "represents the time at which the message was published" (§6.4.5, p.66). The protobuf comment says "Timestamp at message sending time" (p.64).
- **Metric `timestamp`:** required on every metric in NBIRTH, DBIRTH, NDATA and DDATA, and "MUST be in UTC". Non-normatively, it is "the time at which the value of a metric was captured" (§6.4.6, p.68). The protobuf comment says "data acquisition time" (p.64).
- **Who sets them:** the publisher. Nothing in the protocol checks them.
- **Synchronisation rule:** all Edge Nodes and Host Applications "must have an accurate mechanism for ensuring their clocks remain accurate", "typically left to the system operating system using technologies such as Network Time Protocol" (§5.1, p.31). It names no accuracy figure and defines no way to verify the requirement.
- **NDEATH:** because the broker may send it, its payload timestamp "does not represent the time that the Edge Node actually went offline". Hosts must use "the timestamp of receipt", which "is in part why" clocks must be synced (§5.5, p.40). The host marks the node offline and metrics STALE "using the current Host Application's system UTC time" (§5.5).
- **DDEATH:** the opposite rule. The Edge Node sends it, so its payload timestamp "is considered accurate and must be used", and hosts "MUST" mark the device offline and metrics STALE "using the timestamp in the DDEATH payload" (§5.7, p.44–45).
- **Order:** hosts validate order with `seq`, not time, using a configurable Reorder Timeout (§5.9, p.45). Within one payload, non-historical metrics must stay "in chronological order" (§5.16, p.55–56).
- **`is_historical`:** the metric "should not be considered a real time/current value" (§6.4.6, p.68).

### Side by side

| | OPC UA `sourceTimestamp` | OPC UA `serverTimestamp` | Sparkplug payload `timestamp` | Sparkplug metric `timestamp` |
| --- | --- | --- | --- | --- |
| Means | Last change of value or status | Server received it or knew it was accurate | Message published | Value captured (non-normative) |
| Set by | Data source | Each Server | Publisher | Publisher |
| Can be absent | Yes: null, and a [presence bit](https://reference.opcfoundation.org/Core/Part6/v105/docs/5.2.2.17) in the binary encoding | Yes: same [presence bit](https://reference.opcfoundation.org/Core/Part6/v105/docs/5.2.2.17) | Required on births and data | Required on births and data |
| Clock rule | Same physical clock; UTC | None stated | Accurate clock; UTC | Accurate clock; UTC |
| Quality of the clock itself | Not carried | Not carried | Not carried | Not carried |

**Our inference.**

- Both protocols ask for good clocks. Neither lets a receiver check that a report's clock was good, because `DataValue` and the Sparkplug payload have no clock-quality field. That contrasts with section 3.
- OPC UA's standardised meaning does not make its timestamp more accurate than Sparkplug's. The glossary's "Publisher-asserted time" is right for the robot, and a conveyor `sourceTimestamp` is also unverified, though its meaning is better defined.
- The "same physical clock" rule means times from one source are comparable with each other. So within one source, source time can show sequence better than arrival order. Across sources it cannot.

## 2. How plants align clocks — sources say

### Accuracy

| Method | Stated figure | Source |
| --- | --- | --- |
| NTP, fast LAN | "within a few hundred microseconds" | [RFC 5905 §1](https://www.rfc-editor.org/rfc/rfc5905.txt) |
| NTP, polls up to 36 hours | "a few tens of milliseconds" | same |
| NTP/SNTP, as Beckhoff describes it for automation | "ms range" | [Beckhoff EL6692 docs](https://infosys.beckhoff.com/content/1033/el6692/2460103435.html) |
| NTP with hardware timestamps and good switches | "sub-microsecond accuracy ... might be possible" | [chrony FAQ](https://chrony-project.org/faq.html) |
| PTP (IEEE 1588), as Beckhoff describes it | "< 1 µs" | [Beckhoff EL6692 docs](https://infosys.beckhoff.com/content/1033/el6692/2460103435.html) |
| PTP on a Beckhoff EL6688 terminal | "typ. less than ±1000 ns"; "up to ±350 ns" depending on hardware | [EL6688 docs](https://infosys.beckhoff.com/content/1033/el6688/2149793163.html) |
| CIP Sync (IEEE 1588 on EtherNet/IP) | "fewer than 100 nanoseconds" between two devices (vendor body's claim) | [ODVA](https://www.odva.org/?p=173) |
| EtherCAT distributed clocks, inside one bus | "<100 ns", relative to a reference clock, not UTC | [Beckhoff](https://infosys.beckhoff.com/content/1033/ethercatsystem/2481002251.html) |

Three cautions from the sources:

- Stability is not accuracy. A chrony-disciplined clock can be stable to nanoseconds and still be "off by milliseconds due to asymmetric network delay" ([chrony FAQ](https://chrony-project.org/faq.html)).
- SNTP, a reduced form of NTP, skips NTP's mitigation algorithms and is meant for clients "with a single upstream server" ([RFC 5905 §14](https://www.rfc-editor.org/rfc/rfc5905.txt)). Embedded devices "may not have a persistent battery-backed clock" ([RFC 8633 §6](https://www.rfc-editor.org/rfc/rfc8633.txt)).
- NTP keeps good long-term time by adjusting clocks, so it "does not eliminate" errors over short measurements, and clock adjustments can still appear in the data ([Paxson 1998](https://www.eecis.udel.edu/~mills/fractal/p11-paxson.pdf)).

### What controllers support

- **Siemens S7-1500.** The clock has 1 ms resolution, up to four NTP servers can be configured, and the update interval runs from 10 s to one day ([system manual, ManualsLib copy](https://manualslib.com/manual/1934619/Siemens-Simatic-S7-1500.html?page=216)). A CPU datasheet lists "on Ethernet via NTP: Yes" ([CPU 1516pro F-2, distributor copy](https://docs.rs-online.com/a092/A700000015330544.pdf)). From firmware V2.9 it can use NTP server names and pools ([Siemens application note](https://cache.industry.siemens.com/dl/files/548/109800548/att_1075570/v1/109800548_Time_synchronization_with_an_online_NTP_server_en.pdf)).
- **Beckhoff TwinCAT.** It supports distributed clocks and a PTP terminal (above). Beckhoff notes that the bus's time base "is rarely the same as" UTC, so bus-level sync does not imply wall-clock correctness ([docs](https://infosys.beckhoff.com/content/1033/ethercatsystem/2481002251.html)).
- **ABB OmniCore robot controller.** "Network Time" configures "automatic time synchronization using the NTP protocol"; "Manual Time" is for when no time server is reachable ([operating manual 3HAC065036-001, ManualsLib copy](https://www.manualslib.com/manual/2131954/Abb-Omnicore.html?page=36)).
- **Universal Robots.** RTDE's `timestamp` is "Time elapsed since the controller was started [s]" ([RTDE guide](https://docs.universal-robots.com/tutorials/communication-protocol-tutorials/rtde-guide.html)). It is an uptime counter, not a date.
- **Gateways and OPC servers.** Some OPC servers send the time of the last read, so the time "changes even if the value does not". Others send the last change ([PI Interface for OPC DA](https://docs.aveva.com/bundle/pi-interface-for-opc-da/page/1011987.html)). That manual covers classic OPC DA, not UA.

### How far unsynchronised clocks drift

- **Siemens:** "Deviation per day, max. 10 s; Typ.: 2 s" ([CPU 1516pro F-2 datasheet](https://docs.rs-online.com/a092/A700000015330544.pdf)). By our arithmetic that is about 116 ppm maximum and 23 ppm typical.
- **NTP's model:** frequency tolerance "typically 15 ppm" ([RFC 5905 §4](https://www.rfc-editor.org/rfc/rfc5905.txt)), or about 1.3 s per day.
- **Google Spanner:** assumes a conservative worst case of 200 µs per second ([OSDI 2012, §3](https://research.google.com/archive/spanner-osdi2012.pdf)), or about 17 s per day. That is data-centre hardware, shown only for scale.

**Our inference.** At the Siemens figures, a clock with no sync passes Embodiq's 5 s `NEARBY_SECONDS` in 2.5 days typical or 12 hours worst case. We found no published measurement of drift across a real plant fleet; these are datasheet limits and engineering assumptions. An unconfigured device may also be off by a fixed amount from the day someone set it by hand, or by whole hours if set to local time.

## 3. How historians and SCADA order events — sources say

### Sequence of Events recording

Sequence of Events (SoE) recording gets its order from synchronised clocks at the device, and it demands evidence of that synchronisation.

- **NERC PRC-002-5** requires SER (Sequence of Events Recording) data to be synchronised to UTC, with "device clock accuracy within ± 2 milliseconds of UTC" (R10). Compliance evidence may include "time synchronization indication or status" (M10) ([PRC-002-5](https://www.nerc.com/globalassets/standards/reliability-standards/prc/prc-002-5.pdf)). This is a North American bulk-power rule, not a factory rule, but it is public and specific.
- **IEC 61850** carries quality with the time. Timestamps carry clock-failure, clock-not-synchronised, leap-seconds-known and accuracy-class fields. We could only read this through code: in one library's documentation, clock failure means the time source "is unreliable. The value of the TimeStamp shall be ignored" ([IEC61850bean](https://www.beanit.com/iec-61850/javadoc/com/beanit/iec61850bean/BdaTimestamp.html); [libiec61850 API](https://github.com/mz-automation/libiec61850/blob/v1.6/src/iec61850/inc/iec61850_common.h)).
- **DNP3:** an open-source implementation marks each time as synchronised, possibly unsynchronised, or invalid. For invalid it says "ignore the value and use a local timestamp" ([opendnp3](https://github.com/dnp3/opendnp3/blob/release/cpp/lib/include/opendnp3/gen/TimestampQuality.h)).
- **IEC 60870-5:** its 7-byte time format has an invalid flag ([lib60870 API](https://github.com/mz-automation/lib60870/blob/master/lib60870-C/src/inc/api/iec60870_common.h)).

### ISA-18.2 and alarm systems

We could not read [ISA-18.2](https://www.isa.org/products/ansi-isa-18-2-2016-management-of-alarm-systems-for), which is paywalled. The [IEC 62682 preview](https://www.vde-verlag.de/iec-normen/preview-pdf/info_iec62682%7Bed2.0.CMV%7Den.pdf) shows that an "alarm and event log" and "an alarm historian" are in scope, and it lists an "Alarm log displays" clause. The preview stops before that clause, so we make no claim about what either standard requires for timestamps.

### Historians and SCADA

| Product | Which time it stores | Clock correction | Late or out-of-order data |
| --- | --- | --- | --- |
| [AVEVA PI Interface for OPC DA](https://docs.aveva.com/bundle/pi-interface-for-opc-da/page/1011983.html) | Default `/ts=N`: "time stamps each value as it is received". `/ts=Y`: uses the OPC server's time | `/ts=Y` applies the "Difference between Data Archive node and OPC server node"; `/ts=U` applies none | `/ts=U` warns that "data loss occurs" if a timestamp is "10 minutes or more later" than the archive's time |
| AVEVA PI Data Archive | Not read in full | Not read | Tracks [`OutOfOrderSnapshots/sec`](https://docs.aveva.com/bundle/pi-server-s-da-reference/page/1021237.html). AVEVA slides say out-of-order data "[bypasses compression](https://cdn.osisoft.com/osi/presentations/2023-AVEVA-San-Francisco/UC23NA-3PGK04-AVEVA_Bregenzer_Brent-Exception-Compression-and-their-Impacts-On-PI-System-Performance.pdf)" and is "[one of the most common causes](https://cdn.osisoft.com/osi/presentations/2023-AVEVA-San-Francisco/UC23NA-2PGK02-AVEVA-Sick-Optimizing-data-archive-performance-for--PI-System.pdf)" of archive performance problems |
| [Proficy Historian](https://gevernova.com/software/documentation/historian/version2024/r_collectorsGeneralTab.html) | "Time Assigned By": collector or data source | "Synchronize Timestamps to Server" adds or subtracts "the relative difference between the clocks of the server and collector"; "not applicable" to data-source timestamps | If the collector clock is "greater than 15 minutes ahead" with sync off, "data will not be written" |
| [Ignition 8.3.1+](https://docs.inductiveautomation.com/docs/8.3/ignition-modules/opc-ua/opc-ua-connections.md) | "Timestamp Source": `IGNITION`, `OPC_PREFER_SERVER` or `OPC_PREFER_SOURCE` | None documented | Forum reply: preference falls through Source, Server, Ignition, and "[There is no indication which one was chosen](https://forum.inductiveautomation.com/t/default-timestamp-source-for-new-opc-ua-connections/114206)". A [forum post quoting the 8.1.2 notes](https://forum.inductiveautomation.com/t/ignition-8-1-2-managedtag-doesnt-accept-update-value-in-the-past/43431) says older-stamped data goes to history as "backfill" but is not published as the current value |
| [Cirrus Link MQTT modules](https://docs.chariot.io/display/CLD80/Timestamps+and+the+MQTT+modules) | "the Edge is the source of truth for tag timestamps" | None documented | On loss, the host stales the tag at "the Central Gateway's system clock". Store-and-forward history can flush in order or interleaved with live data. A [Reordering Timeout](https://docs.chariot.io/display/CLD80/ME:+Configuration) waits for missing Sparkplug messages |
| [OPC UA Part 11](https://reference.opcfoundation.org/Core/Part11/v105/docs/4.5) (the historian standard) | "SourceTimestamp is used to determine which historical data values are to be returned" | None | After an interruption, if the initial value's SourceTimestamp is later than the last stored one, the historian "has no way of knowing if any data was lost" and "shall record a bad status" ([§4.3](https://reference.opcfoundation.org/Core/Part11/v105/docs/4.3)) |

**Our inference.**

- **Two times, then a choice.** Historians hold a device time and a receipt time, then pick one per tag, because a trend needs one time axis. Embodiq is an evidence record, so it can keep all of them. Its choice to show one axis while retaining the others is sound.
- **Corrections exist but target the data path.** PI and Proficy subtract a measured difference from stored times. That suits a trend. For evidence it would replace what the source reported, which [ADR 0001](../adr/0001-preserve-observations-without-diagnoses.md) rules out.
- **Clock errors can lose data silently.** The 10- and 15-minute limits mean a wrong clock can stop data being stored. Embodiq should not gain a rule like that.
- **Silent fallback is the anti-pattern.** Ignition's undisclosed fallback is reasonable for a tag system that must have a timestamp, and is exactly what ADR 0001 forbids Embodiq to do.
- **Late data handling is already standard.** Ignition's backfill treatment and Sparkplug's `is_historical` both match Embodiq's Late report: it goes into the record, not into "current".

## 4. Detecting clock offset from software — sources say

**One-way measurement cannot separate offset from delay.** "One-way measurements alone are not enough to infer the clock offset, and we cannot distinguish the clock offset from the fixed portion of end-to-end delay" ([Moon, Skelly, Towsley 1998, §2](https://web.cs.umass.edu/publication/docs/1998/UM-CS-1998-043.pdf)). Skew can still be estimated, and their method estimates it from one-way delays by fitting a line under the measurements.

**Two-way measurement needs an assumption.**

- NTP computes `theta = 1/2 * [(T2-T1) + (T3-T4)]` and `delta = (T4-T1) - (T3-T2)` ([RFC 5905 §8](https://www.rfc-editor.org/rfc/rfc5905.txt)). That offset is exact only if both directions take equal time.
- "Half of the root delay is the maximum error due to asymmetric delays" ([chrony FAQ](https://chrony-project.org/faq.html)).
- This limit is proved. Even with infinitely many noiseless exchanges, skew and round-trip delay can be determined but offset and one-way delays cannot. Adding causality, "that packets cannot be received before they are sent", reduces offset uncertainty to "an interval, whose length is proportional to the round-trip delay" ([Freris, Graham, Kumar 2011, Theorems 1–2](https://cs.nyu.edu/~apanda/classes/sp25/papers/time-sync-limits.pdf)).

**Clock changes mislead.** An undetected rate mismatch looks like "a gradual buildup of queues". An undetected clock adjustment can give "completely erroneous conclusions" ([Paxson 1998](https://www.eecis.udel.edu/~mills/fractal/p11-paxson.pdf)).

**Bounds beat point values.** Spanner's TrueTime returns an interval "guaranteed to contain the absolute time" ([OSDI 2012, §3](https://research.google.com/archive/spanner-osdi2012.pdf)). `chronyc tracking` gives a bound of `|system_time_offset| + root_dispersion + (0.5 * root_delay)` ([chronyc docs](https://chrony-project.org/doc/4.6/chronyc.html)).

**Order without clocks.** Events are ordered only when a chain of messages links them; "happened before" is "only a partial ordering" ([Lamport 1978](https://lamport.azurewebsites.net/pubs/time-clocks.pdf)).

### Our inference: what Embodiq can actually derive

**The one-way equation.** Let `lag = received_at − asserted_time`, and let `c = collector clock − source clock`. Then `lag = delay + c`, with `delay ≥ 0`. So `c ≤ lag`, and the smallest lag in a window is the tightest bound.

| Observed | What it proves | What it does not prove |
| --- | --- | --- |
| Lag is negative, say −0.3 s | The two clocks disagree by at least 0.3 s, assuming the time was stamped before sending | Which clock is wrong |
| Lag is positive, say +2 s | Nothing about the clocks | Whether it was delay, or the source running behind |
| Lag floor stays flat for hours | Relative rate looks stable on that path | That the clocks agree: a constant offset stays hidden |
| Lag floor slopes steadily | Probable skew between the clocks (Moon; Freris Theorem 2) | The offset itself |
| Lag floor steps | A clock was adjusted, or the path changed | Which of these happened; a monotonic collector clock can rule out only the collector's side |

The test is one-sided. **A source clock running ahead can be caught; one running behind cannot**, because it looks exactly like delay.

**What each available signal offers.**

| Signal | Kind | Gives | Limit |
| --- | --- | --- | --- |
| Robot payload `timestamp` | One-way | Lag on live reports | Exclude NDEATH (not the publisher's clock) and `is_historical` (held data) |
| Conveyor `sourceTimestamp` | One-way | Lag on a fresh change only | It marks the last *change*, so the initial report after subscribing is arbitrarily old; not a clock signal |
| Conveyor `serverTimestamp` | One-way | Weak | May be a refresh time, and may be a different clock from the source's |
| OPC UA Read of `CurrentTime` | Two-way | Offset estimate, bounded by ± half the round trip | Measures the **Server's** clock, which may not be the clock stamping `sourceTimestamp` |
| `ResponseHeader.timestamp`, `publishTime` | One-way | A sample of the Server's clock | Same limits as lag; asyncua 2.1.0's client and subscription modules do not read `PublishTime` (our grep) |
| Rebirth request followed by NBIRTH | Causal bracket | Two-sided bound with no symmetry assumption: robot minus collector lies in `[R − T4, R − T1]`, where T1 is send, R is the birth's time, T4 is receipt | Only as often as rebirths happen; assumes the birth really was the reply |
| Robot's own `seq` | Order within the robot | Publish order, independent of any clock | Nothing across sources |

A Sparkplug birth bracket fits Freris's Theorem 2 part 4. Embodiq already records what it needs: `outgoing_publications` holds `attempted_at`, `confirmed_at` and `confirmed_by_report_id` ([`robot_store.py`](../../embodiq/robot_store.py)).

No signal in this list gives the order of a conveyor event against a robot event. The conveyor and robot exchange no messages that Embodiq can see, so by Lamport's reasoning clocks are the only route to that order, and those clocks are unverified.

## 5. What Embodiq does today — read from the code

Read at commit `e38c406`, read-only.

- **`received_at` is a wall clock read in application code**, from `utc_now()` in the OPC UA handler ([`collector.py`](../../embodiq/collector.py)) and the MQTT path ([`mqtt_recorder.py`](../../embodiq/mqtt_recorder.py)). It is when our code ran, not when the packet arrived. A wall clock can move backwards if the system clock is set back; a monotonic clock "cannot go backwards" ([Python `time`](https://docs.python.org/3/library/time.html)).
- **"The only clock both share" depends on deployment.** The conveyor collector and MQTT recorder are separate code paths, and the demo runs them on one host ([`robot_demo.py`](../../embodiq/robot_demo.py)). On two hosts, there would be two clocks. No host or clock identity is recorded.
- **The simulators share that clock too.** The conveyor sets both OPC UA timestamps to one `datetime.now` value ([`simulator.py`](../../embodiq/simulator.py)), and the robot uses `now_ms()`. So today's demo cannot show clock disagreement. Any lag it shows is delivery delay.
- **Delivery differs by source.** The conveyor subscription requests 100 ms publishing and 50 ms sampling ([`collector.py`](../../embodiq/collector.py)). One OPC UA message can carry several notifications, and each is stamped as the handler reaches it, so sub-millisecond order inside a batch is an artefact (our reading of the handler).
- **Times are preserved.** Source and server timestamps, payload and metric publisher-asserted times are stored, and missing values stay null.

Two things to look at:

1. **`during_recorded_gap` compares two clocks without saying so.** [`robot_store.py`](../../embodiq/robot_store.py) tests a robot-claimed time against gap bounds from the collector's clock. The page then says "Claimed time falls inside a recorded collection gap". A wrong robot clock would make that flag wrong either way. [CONNECTIVITY-REVIEW](../CONNECTIVITY-REVIEW.md) already records an 11 ms edge case on a single shared clock, and it was caused by message order, not drift.
2. **DDEATH staleness differs from the Sparkplug rule.** `mark_stale` records staleness "as of the collector's time" for both NDEATH and DDEATH. §5.7 says hosts "MUST" use the DDEATH payload timestamp (`tck-id-operational-behavior-edge-node-termination-host-action-ddeath-devices-tags-stale`). The payload time is still stored on the report, so no evidence is lost, and collector time is arguably the more honest choice. It is still a spec deviation worth a deliberate decision.

## 6. Recommendation (ours, not the sources')

**Keep receive-time ordering. Call it arrival order. Treat every clock, including Embodiq's, as a named clock with a stated status. Report disagreement; never correct it.**

This fits [ADR 0001](../adr/0001-preserve-observations-without-diagnoses.md): it makes no synchronised-clocks claim, and anything derived sits beside the reports without rewriting them. It also fits [ADR 0004](../adr/0004-restricted-sparkplug-host-publishing.md), because nothing here publishes anything new. We see no ADR conflict.

### Do now, with the conveyor and robot

1. **Say "arrival order, not event order"** in the timeline's `ORDER` text and panel. The page says "ordered by collector receive time", but the point that this may differ from event order is only in [CONNECTIVITY-024](../CONNECTIVITY-024.md)'s learning note.
2. **Name the clock in cross-clock labels.** Change the gap line to something like "By the robot's unverified clock, this falls inside a recorded collection gap". Keep the check; a robot-claimed time is still useful context.
3. **Record the collector's clock status per session**, as a collection diagnostic rather than a change to observation rows, following [RFC 3227 §2](https://www.rfc-editor.org/rfc/rfc3227.txt) ("Note the difference between the system clock and UTC") and §3.2 ("Record the extent of the system's clock drift"):
   - which host stamped the reports;
   - paired wall-clock and monotonic readings at start and periodically, so a step in Embodiq's own clock is detectable;
   - sync status if the OS exposes it, otherwise the literal status `unknown`.
4. **Add an "apparent lag" per source**, computed at read time and stored in no evidence row. Use the eligibility rules in section 4, and reset the window at a new session or birth.
5. **Add a test-only simulated clock offset**, such as a robot running 2 s ahead and 2 s behind. Without it, the feature only ever shows delivery delay. It also demonstrates the one-sided result, which is the main thing to teach. Keep it out of the default demo.
6. **Decide the DDEATH question** and record the decision in the Sparkplug docs.

If you adopt these, "apparent lag" and "clock domain" are new vocabulary for the glossary through the `domain-modeling` skill. This report does not add them.

### Should the UI show measured offset per source?

**No, not as "offset". Show apparent lag, once per source, away from the timeline rows.** One-way data cannot measure offset, so any number labelled that way would be an invented measurement. Do not colour it green, because an unremarkable lag does not mean a clock is right. Suggested wording:

> **Robot clock check (last 10 min).** Reports arrived 12–48 ms after their stated time. That mixes delivery delay with any clock difference, so it does not show the robot's clock is right.

> **Clocks disagree.** A robot report's stated time was 0.30 s later than Embodiq's clock when it arrived. At least one of the two clocks is off. Recorded times are unchanged.

> **Conveyor clock check.** Not enough fresh changes to compare. Unknown.

The second message is the only one that states a finding, and it never says which clock is wrong.

### Wait for real hardware

- **Two-way OPC UA clock check.** Periodically Read `CurrentTime` (`Server_ServerStatus_CurrentTime`, id 2258 in [asyncua](https://github.com/FreeOpcUa/opcua-asyncio)) and store T1, server time and T4 as a clock check. It is read-only and is the only true two-way measure available. On one host it reads near zero and teaches nothing. Whether it describes the device depends on whether the server and the stamping clock are the same, which only hardware can answer.
- **Birth brackets**, from rebirths that already happen. Do not trigger a rebirth for measurement. Rebirth shares the NCMD topic with physical commands ([ADR 0004](../adr/0004-restricted-sparkplug-host-publishing.md)), and the glossary defines it as recovery after missed reports.
- **Re-deriving `NEARBY_SECONDS`.** 5 s is a label window, not a measured property. Real gateways and queues may exceed it, and a missing caveat must never read as "unrelated".
- **Thresholds and warnings for "clock suspect"**, set from observed lag on real paths.
- **Site clock facts.** Record what the plant states, attributed as stated: time source, NTP or PTP, and the controller's configuration. Some timestamps may be uptime counters like UR's, or set to local time.
- **Ordering within one source by its own time**, in Inspect, once a real device shows whether its `sourceTimestamp` is a change time or a read time.
- **Clock-quality fields.** Keep them verbatim if a source ever carries them (IEC 61850, DNP3).

PTP and SoE-grade timing are out of scope unless Embodiq someday needs to claim millisecond order across machines.

### Never claim

- That one event came before another across sources, or that arrival order is event order.
- That clocks are synchronised, or that a source time is accurate or verified.
- That a one-way difference is a "measured offset", or that a small or stable lag shows clocks agree.
- That Embodiq's receive time is true time or UTC-traceable, unless a clock check shows it.
- A "corrected" or "adjusted" time. A stored time is never rewritten, and no corrected time appears as if a source reported it.
- A time for something with none. A null `sourceTimestamp` stays visibly null and is never filled from `serverTimestamp`, `received_at` or an estimate.
- Which clock is wrong when two disagree, without independent evidence.
- That a missing proximity caveat means two events are unrelated.

## 7. What could not be verified

**Standards we could not read.**

- **IEC 61850, IEC 62682, ISA-18.2, IEEE 1588.** Paywalled. For IEC 61850 we read code and library documentation, not the standard. IEC 61850's time-performance classes are not cited for that reason. The IEEE 1588 page returned 403, and a UCA-hosted IEC 61850-7-2 extract also returned 403. PTP figures above are vendor statements, not the standard's.
- **DNP3 (IEEE 1815) and IEC 60870-5.** Seen only through open-source code.

**Vendor gaps.**

- **Rockwell.** Its documentation returned 403 to both fetch tools. Search excerpts indicated that the 1756-IB16ISOE module has a CIP Sync timestamp option, but we did not read the page, so it is not cited above.
- **FANUC and KUKA.** No first-party time-sync documentation was reachable; only third-party blogs were found, and they are not used. Robot-controller coverage here is ABB and UR only.
- **Siemens.** No first-party NTP accuracy figure was found. Manual pages came through ManualsLib and a datasheet through a distributor. Both are copies of Siemens documents, not `siemens.com`. The 10 s per day figure was read for the CPU 1516pro F-2 only. Siemens's PCS 7 NTP paper returned 403.
- **How real OPC UA servers fill `sourceTimestamp`.** We found no first-party documentation for S7-1500, B&R or Kepware. Two community threads are leads only: a [B&R forum reply](https://community.br-automation.com/t/opc-ua-sourcetimestamp-and-servertimestamp/4998) ("As far as I know" source and server times are the same), and a [PTC community answer](https://community.ptc.com/kepware-396/question-regarding-servertimestamp-and-sourcetimestamp-175527) that many Kepware drivers get no device timestamp. If true, `sourceTimestamp` on such setups is a server time, which is why section 6 defers this question to hardware.
- **AVEVA PI Data Archive.** The official pages on out-of-order handling and the future-data rejection were not found. The 10-minute figure is from the interface manual, and "bypasses compression" is from conference slides. Forum figures were not used. AVEVA's docs need JavaScript, so we fetched their pre-rendered public HTML.
- **Proficy.** A GE support article on how often the collector rechecks its offset needed a login, so that interval is not cited.
- **Ignition.** The timestamp fallback and backfill behaviour come from Inductive Automation forum threads, not the manual. We took the fallback reply to be from staff based on the poster's reply about internal tracking, and did not confirm their role. The forum also shows an unresolved question over the default setting for new connections.

**Claims resting on a weaker read.**

- The ABB manual and the Siemens system manual were read through a summarising fetch tool because direct download was blocked. The quotes are as that tool returned them, not checked against raw text, and those two links may refuse automated clients.
- The Paxson copy is a scan, so we checked quotes against imperfect OCR and give no section numbers. Moon et al. is the 1998 technical report, not the INFOCOM 1999 paper.
- OPC UA conformance rules (Part 7) and PubSub (Part 14) were not surveyed. Either might have further clock requirements for specific profiles.

**No data.** We found no published measurement of clock offsets across a real plant. All drift figures are datasheet limits, protocol constants or assumptions. Nothing in this report was measured on hardware or on Embodiq.
