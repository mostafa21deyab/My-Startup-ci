# MQTT and Sparkplug B as a second evidence source

Research date: 2026-11-04. Primary sources only: OASIS specifications, the Eclipse Sparkplug 3.0.0 specification, Eclipse Mosquitto docs and repository, Eclipse Paho Python source, Eclipse Tahu source, PyPI/GitHub metadata, and OPC UA Part 4. Nothing was installed or run. "Spec says" sections report the sources. The last section is our recommendation. Section numbers refer to [MQTT 5.0](https://docs.oasis-open.org/mqtt/mqtt/v5.0/os/mqtt-v5.0-os.html), [MQTT 3.1.1](https://docs.oasis-open.org/mqtt/mqtt/v3.1.1/os/mqtt-v3.1.1-os.html) and [Sparkplug 3.0.0](https://sparkplug.eclipse.org/specification/version/3.0/documents/sparkplug-specification-3.0.0.pdf) (printed page numbers).

## 1. What a plain MQTT subscriber receives — spec says

**The fields of a PUBLISH packet.** The fixed header carries DUP, QoS and RETAIN (MQTT 5.0 §3.3.1). The variable header contains "Topic Name, Packet Identifier, and Properties", in that order (§3.3.2). The payload is "application specific" (§3.3.3). MQTT 3.1.1 has the same packet without Properties: its variable header contains only "Topic Name, Packet Identifier" (3.1.1 §3.3.2). The MQTT 5 PUBLISH properties are Payload Format Indicator, Message Expiry Interval, Topic Alias, Response Topic, Correlation Data, User Property, Subscription Identifier and Content Type (§3.3.2.3.2–3.3.2.3.9). Neither specification contains the word "timestamp".

**No timestamp and no publisher identity.** No PUBLISH field carries a send time, a broker receive time or the publisher's Client Identifier. The publisher's ClientID is mentioned only in the *No Local* subscription option, which the broker evaluates and does not forward (§3.8.3.1). The Topic Name does not reliably identify the source, for three reasons:

- The broker "is permitted to map the Topic Name to another name" (§3.3.2.1).
- Topic-level publish access control is only a recommended implementation feature (§5.4.2, "should provide access controls").
- Any client allowed to publish on a topic can write to it.

**Which fields are end-to-end and which are per hop.**

- **DUP is per hop.** The broker does not forward the publisher's DUP flag. It sets DUP only for its own retransmission to the subscriber (§3.3.1.1, [MQTT-3.3.1-3]). Under QoS 1, a duplicate application message can arrive with DUP=0 (§3.3.1.1 non-normative).
- **QoS is per hop.** A subscriber receives the lower of the published QoS and the QoS the broker granted for its subscription (§3.8.4, [MQTT-3.8.4-8]; §4.3).
- **RETAIN is 1 for messages sent because a new subscription was made.** On an established subscription, RETAIN is cleared unless the subscription set *Retain As Published* (MQTT 5 §3.3.1.3, §3.8.3.1). MQTT 3.1.1 always clears it on established subscriptions (3.1.1 §3.3.1.3).
- **Payload Format Indicator, Content Type, Response Topic, Correlation Data and User Properties are forwarded "unaltered"** (§3.3.2-4, -15, -16, -17, -20). These are publisher assertions. MQTT validates only UTF-8 well-formedness and does not interpret their meaning (§3.3.2.3.9).
- **Message Expiry Interval is rewritten by the broker.** The broker sets it to "the received value minus the time that the Application Message has been waiting in the Server" (§3.3.2-6). The subscriber never sees the original value, so it cannot work out how long the message waited unless the publisher sends the original value some other way.
- **Topic Alias is per hop and per connection only** (§3.3.2-7). **Subscription Identifier** echoes the subscriber's own subscription (§3.3.4).

**Client library behaviour.** Paho Python's `MQTTMessage` exposes `timestamp, state, dup, mid, topic, payload, qos, retain, info, properties`. Paho sets `timestamp` when the PUBLISH is received, from `time.monotonic()`, not from wall-clock time and not from the protocol ([client.py v2.1.0, `time_func` and `_handle_publish`](https://github.com/eclipse-paho/paho.mqtt.python/blob/v2.1.0/src/paho/mqtt/client.py)). It is a local receive time and cannot be compared across processes.

**Broker documentation.** The Mosquitto configuration reference documents no option that stamps forwarded messages. Its only timestamp option is `log_timestamp`, which applies to log lines ([mosquitto.conf(5)](https://mosquitto.org/man/mosquitto-conf-5.html)).

## 2. Disconnection, sessions, retained messages and freshness — spec says

- **Keep Alive.** The client must send a packet within the Keep Alive interval. If the broker hears nothing for 1.5× that interval, it "MUST close the Network Connection … as if the network had failed" (§3.1.2.10, [MQTT-3.1.2-22]). The broker can also disconnect clients for other reasons (non-normative note, same section).
- **Will message (LWT).** The broker stores the Will at CONNECT. It publishes the Will after a non-normal close, which includes I/O errors, a Keep Alive timeout, or a close without DISCONNECT 0x00. A normal DISCONNECT 0x00 deletes it (§3.1.2.5).
  - MQTT 5 adds a *Will Delay Interval*. If the client reconnects within that interval, the Will is not sent (§3.1.3.2.2, [MQTT-3.1.3-9]).
  - If the broker itself fails, it "MAY defer publication of Will Messages until a subsequent restart" (§3.1.2.5).
  - A Will reaches subscribers as an ordinary PUBLISH, with the topic, payload and retain setting the client chose (§3.1.2.5–3.1.2.7). It carries no time of death and no field that marks it as a Will.
- **Clean Start, Clean Session and Session Expiry.**
  - Clean Start=1 discards any existing session. Clean Start=0 resumes an existing session (§3.1.2.4).
  - Session Expiry 0, or absent, ends the session when the connection closes. 0xFFFFFFFF means the session never expires (§3.1.2.11.2).
  - Clean Start=1 with Session Expiry 0 is equivalent to 3.1.1 CleanSession=1 (non-normative note in §3.1.2.11.2; 3.1.1 §3.1.2.4).
  - A client whose session ends "will not receive Application Messages published before it connected" (same section).
  - The broker's session state includes pending QoS 1/2 messages. Queuing QoS 0 messages for a disconnected client is optional ("OPTIONALLY QoS 0", §4.1).
  - An administrator action or resource limits can discard stored state (§4.1.1 non-normative).
- **QoS levels.**
  - QoS 0: "either once or not at all" (§4.3.1).
  - QoS 1: "at least once" (§4.3.2).
  - QoS 2: exactly once (§4.3.3).
  - Each guarantee covers one sender-to-receiver hop. When delivering to several clients, "each Client is treated independently" (§4.3).
  - Ordering is guaranteed per topic, per publisher and per QoS on non-shared subscriptions. Duplicates can still be interleaved, for example 1,2,3,3,4 (§4.6).
- **Retained messages.**
  - The broker keeps the last retained message per topic. A zero-byte retained publish clears it (§3.3.1.3).
  - Retained messages are "not … part of the Session State" and survive the end of a session (§4.1).
  - Retained messages are sent to new subscribers with RETAIN=1. The *Retain Handling* option controls this (§3.3.1.3, §3.8.3.1).
  - A retained QoS 0 message "MAY" be discarded by the broker at any time (§3.3.1.3).
  - A retained message with a Message Expiry Interval disappears when it expires (§3.3.1.3).
  - Mosquitto's `retain_expiry_interval` is only a periodic clean-up check and "defaults to off" ([mosquitto.conf(5)](https://mosquitto.org/man/mosquitto-conf-5.html)).

**Implications derived from the above.** These are inferences from the clauses cited, not quoted text.

- **When the subscriber's own connection drops**, it learns only about its own link: it gets a socket error, a DISCONNECT reason code, or a missing PINGRESP (§3.1.2.10). It cannot tell what the publisher did in the meantime.
  - If the session did not persist, everything published during the gap is lost to it.
  - If the session persisted, QoS ≥1 messages may be queued. QoS 0 messages may or may not be queued (§4.1).
  - On reconnect, CONNACK *Session Present* reports whether queued state survived (§3.1.2.11.2 note).
  - Retained values received after resubscribing show the latest retained value of unknown age. They do not show the current value.
- **When the publisher drops**, the subscriber learns of it only if the publisher configured a Will, and only after Keep Alive ×1.5 plus any Will Delay. A broker restart can delay it further.
  - Without a Will, silence looks the same as "nothing changed".
  - A retained status topic stays at its last value until the Will overwrites it.
  - With no Will and no further publishes, the last retained value can stay indefinitely.
- **Freshness.** A RETAIN=1 delivery means "the broker held this value when you subscribed". The protocol gives it no time of production and no time of storage. Only a timestamp asserted by the publisher inside the payload or a User Property could state a production time, and nothing verifies that value.

## 3. Sparkplug B 3.0 — spec says

**Topics.** All Sparkplug clients "MUST use" the topic structure `namespace/group_id/message_type/edge_node_id/[device_id]` with namespace `spBv1.0` (§4.1, p.18). The message types are NBIRTH, NDEATH, DBIRTH, DDEATH, NDATA, DDATA, NCMD, DCMD and STATE (§4.1.3).

- `device_id` is mandatory for the D* messages and forbidden for N* messages and STATE (§4.1.5).
- `group_id/edge_node_id` must be unique (§4.1.4).
- The STATE topic does not follow the group pattern. It is `spBv1.0/STATE/sparkplug_host_id` (§4.2, STATE topic, p.28).

**Encoding.** Edge Node payloads are Google Protocol Buffers (§6.2, §6.4.1). NBIRTH and NDEATH "MUST be a Sparkplug Google Protobuf encoded payload" (§5.4, p.35–36). STATE payloads are JSON with keys `online` and `timestamp` (§5.3, p.34).

**State, identity and session tracking.**

- **Edge Node identity is asserted through the topic.** `group_id/edge_node_id` must be unique (§4.1.4). Security is left to MQTT TLS, authentication and ACLs (§7). Sparkplug adds no cryptographic source identity.
- **Births.**
  - NBIRTH "MUST include every metric the Edge Node will ever report on", each with name, datatype and current value (§4.2.1, p.21).
  - NBIRTH must carry `seq`=0, a `bdSeq` metric matching the bdSeq in the CONNECT Will, and `Node Control/Rebirth`=false (p.21–22).
  - Births and data are QoS 0 and not retained (p.21, p.23).
  - Edge Nodes must connect with Clean Start=1 and Session Expiry 0 (MQTT 5), or CleanSession=1 (3.1.1) (§2.5, p.14).
- **Deaths.**
  - NDEATH is the Edge Node's MQTT Will, QoS 1 and not retained, and contains only `bdSeq` so that it can be paired with the matching NBIRTH (p.23; §5.4, p.35–36).
  - Because the broker may send NDEATH on the Edge Node's behalf, "the Sparkplug payload timestamp does not represent the time that the Edge Node actually went offline". Host Applications "must use the timestamp of receipt" (§5.5, p.39–40).
  - A "Sparkplug Aware" broker "MAY replace" the NDEATH timestamp with its own delivery time (§10.1.4, p.107).
- **Sequence numbers.**
  - Every Edge Node message except NDEATH carries `seq`, which counts 0–255 and wraps (§6.4.5, p.66–67).
  - Host Applications "are required to validate the order of messages" because messages on different topics can arrive reordered (§5.9, p.45).
  - If a gap persists past a Reorder Timeout, the host "MUST send an NCMD … Rebirth request" (§5.9, `tck-id-operational-behavior-host-reordering-rebirth`).
- **Staleness.** On NDEATH, the host "MUST mark all metrics that were included in the previous NBIRTH as STALE using the current Host Application's system UTC time" (§5.5). The host must also mark data STALE when it loses its own broker connection (§5.3, p.35). A graceful DISCONNECT sends no death certificate, so values are then "Last Known Good" (§2.5, p.14).
- **Quality.** Quality is an optional metric property with values 0=BAD, 192=GOOD and 500=STALE. It is only required when quality is not GOOD (p.71). STALE is defined by the session rules above. Sparkplug quality is not an OPC UA StatusCode: it has three values against OPC UA's structured codes. In OPC UA, StatusCode "defines the Server's ability to access/provide the value" ([OPC UA Part 4 §7.11](https://reference.opcfoundation.org/Core/Part4/v105/docs/7.11)).
- **Primary Host Application.**
  - An Edge Node configured with a Primary Host waits until that host's STATE shows `online:true` before sending births (§5.4, p.36).
  - It disconnects when the host goes offline (§5.5, p.40–41).
  - Any "Sparkplug Host Application … MUST utilize the STATE messages to denote whether it is online" (§3.6, p.16–17).
  - A conformant Host Application therefore publishes STATE; it is not a purely passive subscriber.
- **Broker requirements.**
  - A "Sparkplug Compliant" broker needs QoS 0/1, full Will support (including retain and QoS 1) and the retain flag (§10.1.3, p.106). The spec says any full MQTT 3.1.1 or 5.0 broker qualifies.
  - A "Sparkplug Aware" broker additionally republishes the latest births as retained messages under `$sparkplug/certificates/...`. Their metric values "can not be expected to be the current values" (§10.1.4, p.107).

**Timestamps are asserted by the publisher.**

- The payload `timestamp` is UTC milliseconds since epoch and "represents the time at which the message was published" (§6.4.5, p.66).
- The metric `timestamp` is required on every metric in births and data. It is non-normatively "the time at which the value of a metric was captured" (§6.4.6, p.68).
- The spec's only safeguard is that Edge Nodes and hosts "must have an accurate mechanism for ensuring their clocks remain accurate", typically NTP (§5.1, p.31).
- Nothing in the protocol verifies either timestamp.
- The metric flags `is_historical` (store-and-forward, "not … a real time/current value"), `is_transient` and `is_null` are also set by the publisher (§6.4.6, p.68).

**Data types.** There is a protobuf `DataType` enum: Int8–UInt64, Float, Double, Boolean, String, DateTime, Text, UUID, DataSet, Bytes, File, Template, PropertySet, PropertySetList and array types (§6.4.16, p.76).

**What Sparkplug adds over plain MQTT:**

- a fixed topic namespace;
- a typed metric catalogue declared in the birth messages;
- per-metric and per-message timestamps asserted by the publisher;
- `seq` for detecting gaps and reordering;
- `bdSeq` for pairing births with deaths;
- defined offline and STALE semantics, with STALE timed by the receiver.

**What Sparkplug requires:**

- protobuf;
- an Edge Node that follows the strict session rules;
- a Host Application role that publishes STATE;
- NCMD commands to the Edge Node for rebirth and gap recovery;
- a broker with Will and retain support.

## 4. Tooling for a local Python experiment — sources say

- **Mosquitto.**
  - Latest release is 2.1.2 (2026-02-09). 2.1.0 (2026-01-29) deprecated `acl_file`, `password_file` and `per_listener_settings` for 3.0, and changed `max_packet_size` to default to 2,000,000 bytes ([Mosquitto blog](https://mosquitto.org/blog/), [download](https://mosquitto.org/download/), [mosquitto.conf(5)](https://mosquitto.org/man/mosquitto-conf-5.html)).
  - Install with `brew install mosquitto` ([download](https://mosquitto.org/download/)).
  - Since 2.0, with no configured listener the broker binds only to 127.0.0.1/::1 and allows anonymous clients. Once any `listener` is configured, `allow_anonymous` defaults to false ([migrating to 2.0](https://mosquitto.org/documentation/migrating-to-2-0/); [mosquitto.conf(5)](https://mosquitto.org/man/mosquitto-conf-5.html)).
  - The official `eclipse-mosquitto` 2.1 Docker image ships a default config with `listener 1883` and `allow_anonymous true`, plus an HTTP dashboard on 9883 ([docker/2.1-alpine](https://github.com/eclipse-mosquitto/mosquitto/tree/master/docker/2.1-alpine)). This is more open than the bare binary.
- **paho-mqtt.**
  - Latest release is 2.1.0 (2024-04-29), Python ≥3.7 ([PyPI](https://pypi.org/project/paho-mqtt/), [ChangeLog](https://github.com/eclipse-paho/paho.mqtt.python/blob/master/ChangeLog.txt)).
  - The repository is active, with a push on 2026-11-01, but there has been no release in about 2.5 years (GitHub API).
  - 2.0 made `callback_api_version` the first `Client()` argument. This "break[s] *ALL* users". `VERSION1` is deprecated and will be removed in 3.0. `VERSION2` gives one callback signature for MQTT 3 and 5, with `ReasonCode`/`Properties` ([ChangeLog](https://github.com/eclipse-paho/paho.mqtt.python/blob/master/ChangeLog.txt), [enums.py](https://github.com/eclipse-paho/paho.mqtt.python/blob/v2.1.0/src/paho/mqtt/enums.py), [migrations](https://eclipse.dev/paho/files/paho.mqtt.python/html/migrations.html)).
  - The default protocol is still `MQTTv311`, so MQTT 5 must be requested explicitly ([client.py](https://github.com/eclipse-paho/paho.mqtt.python/blob/v2.1.0/src/paho/mqtt/client.py)).
  - The migration page's own examples are partly mislabeled, so check the API reference before copying them.
- **amqtt (pure-Python broker).**
  - Version 0.12.1 (2026-09-16), Python ≥3.10, classified "Production/Stable", MIT licence, 219 GitHub stars ([PyPI](https://pypi.org/project/amqtt/), [GitHub](https://github.com/Yakifo/amqtt)).
  - Its README claims MQTT 3.1.1 only and does not mention MQTT 5. It cannot test MQTT 5 properties.
  - hbmqtt, its predecessor, was last released in 2020 and should not be used.
- **Sparkplug B in Python.**
  - [Eclipse Tahu `python/core`](https://github.com/eclipse-tahu/tahu/tree/master/python/core) is the reference implementation, but it is not published on PyPI. The `tahu` package on PyPI (0.1.2, 2022) has no verified link to Eclipse. The last Python change was in Feb 2023.
  - Tahu keeps `seq` and `bdSeq` in module globals.
  - Tahu's `addMetric(..., timestamp=int(round(time.time() * 1000)))` evaluates that default **once, at import**. Every metric added without an explicit timestamp therefore carries the module import time, which is a fabricated capture time ([sparkplug_b.py](https://github.com/eclipse-tahu/tahu/blob/master/python/core/sparkplug_b.py)).
  - [pysparkplug](https://github.com/matteosox/pysparkplug) 0.6.1 (2025-05-10) is classified "Pre-Alpha", has one maintainer and 24 stars, and is built on paho.
  - `mqtt-spb-wrapper` 2.1.2 (2025-07) is third-party and was not reviewed.

**Industry framing.** The Sparkplug Working Group site describes "'plug and play' IIoT" and claims influence over "hundreds of thousands of automation projects" ([sparkplug.eclipse.org](https://sparkplug.eclipse.org/)). That is a self-reported claim. Neither the Sparkplug 3.0 specification nor that site mentions "Unified Namespace". UNS descriptions found elsewhere are vendor or consultant material and are not cited here as fact.

## 5. Recommendation (ours, not the sources')

**Start with plain MQTT 5, using Mosquitto 2.1 locally (no listener config, loopback-only) and paho-mqtt 2.1 with `CallbackAPIVersion.VERSION2` and `protocol=MQTTv5`.**

- The experiment's priority is honest separation of known and unknown metadata.
- Plain MQTT makes the gaps explicit and imposes no publisher-side semantics we would have to trust or emulate.
- Sparkplug can follow later as a decoding layer.

For each message, record what was observed:

- topic;
- QoS as delivered;
- the RETAIN flag;
- DUP;
- all received properties, verbatim, including the *remaining* Message Expiry;
- the payload bytes;
- the collector's wall-clock receive time, taken from our own `time.time_ns()` and not from paho's monotonic `msg.timestamp`;
- the subscription and connection context: Clean Start, Session Present, connect and disconnect events with reason codes.

Mark these fields as **unknown** rather than estimating them:

- the publisher's identity, apart from what the topic convention claims;
- publish time;
- source capture time;
- quality;
- how long the message was queued.

If the simulated robot puts a timestamp or status in the payload or in User Properties, store it as a **publisher-asserted claim** and never as an OPC UA-style `SourceTimestamp` or StatusCode. OPC UA source timestamps also come from the data source, so they are not independent of the source either ([Part 4 §7.11](https://reference.opcfoundation.org/Core/Part4/v105/docs/7.11)). Their meaning is defined by a standard, whereas ours is defined only by our simulator.

Treat a RETAIN=1 delivery on subscribe as "last retained value, age unknown". To model liveness, have the simulator use a Will on a retained status topic. Record the Will's arrival as "the broker reported a session loss at or before receipt", not as the time the robot failed.

**Why not Sparkplug first.** These tradeoffs follow from the sources above.

1. **It conflicts with read-only.**
   - A conformant Host Application must publish STATE (§3.6).
   - Recovering from gaps requires sending NCMD rebirth commands to the Edge Node (§5.9).
   - A subscribe-only decoder is possible, but it is not a conformant Sparkplug host and cannot request rebirths. After missed births it would see aliases and seq values it cannot resolve.
2. **Its timestamps and quality are still publisher assertions.** Sparkplug makes them mandatory and well-typed, which helps, but it does not make them verified (§5.1, §6.4.5–6.4.6).
3. **It adds cost.** Sparkplug brings protobuf, strict Edge Node session rules, and a weak Python library situation (Tahu is unpackaged and has the import-time timestamp default; pysparkplug is pre-alpha).
4. **The cost is in our own simulator.** We would have to implement an Edge Node correctly before the evidence would mean anything.

**What Sparkplug would add later.** Its gains are real:

- a declared metric catalogue and datatypes (NBIRTH/DBIRTH);
- gap detection with `seq`;
- birth/death pairing with `bdSeq`;
- STALE semantics timed by the receiver, which matches our "collector observed at" stance (§5.5).

A sensible second experiment is a passive Sparkplug decoder over the same broker. It would record `seq` gaps and `bdSeq` mismatches as collection observations, keep Sparkplug timestamps and Quality as publisher-asserted fields, and state plainly that it is not a Host Application.

**Testing note.** amqtt is MQTT 3.1.1 only, so MQTT 5 integration tests should start a real `mosquitto` subprocess on loopback rather than an in-process Python broker.

## Sparkplug TCK

Added 2026-11-04 after the decision to implement the Primary Host Application role. Sources:

- the TCK source code in [eclipse-sparkplug/sparkplug `tck/`](https://github.com/eclipse-sparkplug/sparkplug/tree/develop/tck), read at `develop` and checked against the `v3.0.0` tag;
- the [TCK User Guide](https://github.com/eclipse-sparkplug/sparkplug/blob/develop/tck/UserGuide.adoc);
- the [Get Listed](https://sparkplug.eclipse.org/compatibility/get-listed/) page.

The TCK was **not downloaded, installed or run**. The binary download was started but stopped before it finished.

### Where it lives, version and licence — sources say

- **Binary.** Version 3.0.0, `https://download.eclipse.org/sparkplug/3.0.0/Eclipse-Sparkplug-TCK-3.0.0.zip` (about 22 MB, last modified 2024-01-18, per the HTTP headers). This build "must" be used for listing requests ([Get Listed](https://sparkplug.eclipse.org/compatibility/get-listed/); [tck/README.md](https://github.com/eclipse-sparkplug/sparkplug/blob/develop/tck/README.md)).
- **Source.**
  - The source is EPL-2.0 (GitHub API).
  - The binary is under the [Eclipse Foundation TCK License v1.0](https://www.eclipse.org/legal/tck.php). It permits use "solely for the purpose of testing compatibility" and forbids modifications except those the TCK documentation allows (`tck/eftckl-v10`).
  - The repository has tags `v3.0.0` and `v3.0.0-rc1`, and no GitHub releases.
  - The last change under `tck/` is dated 2024-02-05.
  - Test classes on `develop` declare `@SpecVersion(version = "4.0.0-SNAPSHOT")`, and the same six host test classes exist at `v3.0.0`.

### What it tests — sources say

The spec defines four conformance profiles: Edge Node, Host Application, Sparkplug Compliant MQTT Server and Sparkplug Aware MQTT Server (spec §10.1, p.106). The TCK groups them into three: Host Applications, Edge Nodes, and Brokers (compliant and aware) ([User Guide](https://github.com/eclipse-sparkplug/sparkplug/blob/develop/tck/UserGuide.adoc)).

The host profile has six test classes ([`tck/.../test/host/`](https://github.com/eclipse-sparkplug/sparkplug/tree/v3.0.0/tck/src/main/java/org/eclipse/sparkplug/tck/test/host)). The counts are of distinct assertion-ID constants referenced in each file, so they are approximate.

| Test | What it checks | Assertion IDs |
| --- | --- | --- |
| `SessionEstablishmentTest` | CONNECT flags, the Will (STATE death), subscriptions, and the STATE birth payload, QoS and retain | ~59 |
| `SessionTerminationTest` | The STATE death on clean and unclean disconnect: topic, payload, QoS, retain and timestamp | ~11 |
| `SendCommandTest` | Node and device rebirth requests and NCMD/DCMD commands | ~25 |
| `EdgeSessionTerminationTest` | Host marks the node or device offline and its metrics STALE on NDEATH/DDEATH | ~6 |
| `MessageOrderingTest` | Reorder timeout leads to a rebirth request | ~4 |
| `MultipleBrokerTest` | STATE behaviour across two brokers | ~3 |

Optional groups include "Host profile: message reordering". If any test in an optional group is run, "all the assertions in the group must be tested and passed" ([User Guide](https://github.com/eclipse-sparkplug/sparkplug/blob/develop/tck/UserGuide.adoc)).

**Store-and-forward is not covered.** None of the six host test files references `is_historical`, so no host test exercises store-and-forward or historical data handling (grep of the source).

### How it runs — sources say

- **Broker.** The TCK is a **HiveMQ broker extension**, `sparkplug-tck-3.0.0.jar`, which is unzipped into HiveMQ's `extensions/` folder. The User Guide says "A HiveMQ instance is needed", meaning HiveMQ Community Edition. The extension observes traffic through HiveMQ connect, publish, subscribe and disconnect interceptors (`SparkplugHiveMQExtension.java`). No other broker is supported.
- **Build versions.**
  - The extension is built against HiveMQ extension SDK 4.4.4, with Java 11 in the repo's CI (`tck/build.gradle.kts`, `.github/workflows/build.yml`).
  - The guide's example path is `hivemq-ce-2022.1`.
  - Current HiveMQ CE is 2026.5 (2026-05-27, Apache-2.0) and "requires at least Java 11 to run". A Docker image `hivemq/hivemq-ce` is available ([HiveMQ CE README](https://github.com/hivemq/hivemq-community-edition)).
  - Whether the 2022-era extension loads on HiveMQ CE 2026.x is **untested** here.
- **Broker configuration.** A WebSocket listener on port 8000 must be added for the console.
- **Web console.** Tests are driven from a Node.js/yarn (Nuxt) web console on `localhost:3000` (User Guide).
- **Results.** Results are appended to `SparkplugTCKResults.log` in HiveMQ's `bin/`. `report.py` turns the log into `summary.html`. The log must be deleted before a clean final run (User Guide).
- **Manual steps.** Host tests are partly manual by design ([`webconsole/components/Tck/Tests.vue`](https://github.com/eclipse-sparkplug/sparkplug/blob/master/tck/webconsole/components/Tck/Tests.vue)):
  - **Session establishment:** "Ensure the Host Application … is not running. Start this test. Start the Host Application."
  - **Session termination:** "Stop the Host Application to trigger the Sparkplug death messages."
  - **Send command:** follow a series of dialogs. The TCK prompts on `SPARKPLUG_TCK/CONSOLE_PROMPT` with messages such as "Send an edge rebirth to edge node …", and the operator must make the host send the command (`SendCommandTest.java`).
  - **Edge session termination:** "Answer each of the questions, having checked the Host Application responses." The TCK asks whether the host marked metrics STALE and devices offline, and takes a yes/no reply on `SPARKPLUG_TCK/CONSOLE_REPLY` (`EdgeSessionTerminationTest.java`). These STALE/offline assertions are **attested by the operator, not observed by the TCK**, because the TCK cannot see inside the host.
  - **Multiple brokers:** needs a second broker URI.
- **Control topics.** Under the console, control travels over MQTT topics:
  - `NEW_TEST <profile> <test> <params>` and `END_TEST` on `SPARKPLUG_TCK/TEST_CONTROL` (`PublishInterceptor.java`, `Constants.java`);
  - results on `SPARKPLUG_TCK/RESULT`;
  - prompts and replies on `SPARKPLUG_TCK/CONSOLE_PROMPT` and `SPARKPLUG_TCK/CONSOLE_REPLY`.
- **Headless mode is not documented.** The guide documents only the web console and no CI or headless mode. The repo's own CI builds the extension but does not run conformance tests against an implementation (`.github/workflows/build.yml`).
- **Known limitation.** `SessionEstablishmentTest` "works if the first MQTT client to connect is the host application" (class comment).

### Primary vs non-primary hosts and partial implementations — sources say

- **Primary and non-primary.** The host tests assume a host that publishes STATE under a configured Host ID. Every host test takes the Host Application ID as a parameter (Tests.vue; User Guide "this is always needed"). The spec requires STATE from every Host Application, primary or not (§3.6). A subscribe-only consumer therefore cannot pass the host profile.
- **Partial implementations.** Optional groups may be skipped, but the rest must pass. A host that does not implement commands or rebirth would fail `SendCommandTest`, which is not optional.

### "Sparkplug Compatible" listing — sources say

The [Get Listed](https://sparkplug.eclipse.org/compatibility/get-listed/) page sets these requirements:

1. Run and pass the official binary TCK.
2. Be "a contributing or strategic member" of the Eclipse Foundation **and** of the Sparkplug Working Group. These memberships "require the payment of annual fees determined according to your organization's worldwide revenue".
3. Sign the membership, working-group participation and **Sparkplug Compatibility Trademark License** agreements.
4. File a GitHub "Get Listed" issue in [sparkplug.listings](https://github.com/eclipse-sparkplug/sparkplug.listings). Publish the report at a public URL and email it to tck@eclipse.org. Allow at least two weeks.

The TCK README calls Sparkplug "a self-certification ecosystem". Results are "valid only for a specific version of a product and of the Sparkplug specification". Running the TCK itself is free under the TCK licence. Only listing and logo use need membership.

### Recommendation (ours)

**Do not put the TCK in this milestone's acceptance criteria or in CI. Run it once, manually, in a follow-up ticket after the host implements STATE and rebirth.**

**Why not in CI.**

- The TCK needs Java 11+, HiveMQ CE with a 2022-era extension (compatibility with current HiveMQ is unverified), and a Node/yarn console.
- Four of the six host tests need someone to start or stop the host, trigger commands, or answer STALE/offline questions.
- No headless mode is documented.
- A CI harness is technically possible, because control and prompts travel over MQTT topics. It would mean writing and maintaining unofficial automation. The STALE/offline answers would then be self-attested by our own script, which is weak evidence.

**What a manual run would look like.** We estimate it as a half-day to a day-long local session on a Mac: Docker HiveMQ CE plus the extension, the console, and the host app, with results kept as a `report.py` summary. It would prove only:

- MQTT session behaviour;
- STATE behaviour;
- command and rebirth behaviour;
- operator-attested STALE handling.

It would not prove store-and-forward or historical handling.

**What to do in the meantime.** Track our own tests against the spec's `tck-id-*` assertion IDs. These are listed in spec Appendix B, so our pytest names can reuse the same IDs.

**Listing.** Not relevant to a learning project. It needs paid Eclipse membership.
