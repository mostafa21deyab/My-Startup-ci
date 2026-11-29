# Robot reports on the evidence page (#21)

A fictional pick-and-place robot now reports over MQTT using Sparkplug B 3.0. Embodiq records every report it sees as evidence, in new tables in the same SQLite file, and shows them on the evidence page. The conveyor (OPC UA) path is unchanged.

## Try it

Needs Mosquitto 2.x (`brew install mosquitto`; Ubuntu `apt install mosquitto`). `embodiq broker` looks for `$MOSQUITTO`, then `PATH`, then `/opt/homebrew/sbin`, `/usr/local/sbin` and `/usr/sbin`. If it finds nothing, it exits with an install hint.

```sh
uv run python -m embodiq broker --port 1883            # terminal 1: demo broker
uv run python -m embodiq collect-mqtt                  # terminal 2: recorder (records only, publishes nothing)
uv run python -m embodiq simulate-robot --ticks 10     # terminal 3: robot
uv run python -m embodiq dashboard                     # open /evidence → "Robot reports"
```

## What was built

- **Broker config** (`examples/mosquitto/`): it listens only on `127.0.0.1` and refuses anonymous clients. There are two users with public demo passwords: `robot-sim/robot-sim-demo` and `embodiq-host/embodiq-host-demo`. The ACL lets the robot publish only to its own `spBv1.0/embodiq-demo/{N,D}{BIRTH,DEATH,DATA}/robot-cell-1[/+]` topics. It lets the host read `spBv1.0/#` and write only its STATE topic and the robot's NCMD topic. `embodiq broker` copies these files into a temp directory (owner-only permissions) and sets the port. The hashes are `sha512-pbkdf2` with a 12-byte salt, because Mosquitto 2.0 (Ubuntu apt 2.0.18 in CI) drops any entry whose salt is not 12 bytes. The first version was made with 2.1.2's `mosquitto_passwd`, which writes 64-byte salts, so CI refused every login. `tests/test_broker_config.py` now checks the salt length.
- **MQTT version**: MQTT 5, using paho-mqtt 2.1.0 with the `VERSION2` callbacks. Every client connects with Clean Start=1 and Session Expiry 0, which matches Sparkplug §2.5. MQTT 5 was the recommendation in the research note, and it gives us the Will/session rules the later tickets need.
- **Robot** (`embodiq/robot.py`, `simulate-robot`): it sets NDEATH (QoS 1, carrying only bdSeq) as its MQTT Will. It then sends NBIRTH (seq 0, bdSeq, `Node Control/Rebirth`=false) and DBIRTH (Mode, FaultCode, PickCount), followed by DDATA with seq counting up modulo 256. When it stops on purpose, it publishes NDEATH before disconnecting. The only scenario is `normal`. It does not wait for a Primary Host yet.
- **Encoding**: payloads are built and parsed with the official Eclipse Tahu `sparkplug_b.proto` and `protobuf==7.36.2`, with no third-party Sparkplug library. The generated `embodiq/sparkplug_b_pb2.py` is checked in, and the command that regenerates it is in `embodiq/sparkplug.py`.
- **Recorder** (`collect-mqtt`): it subscribes to `spBv1.0/#` and inserts one row per message into `sparkplug_reports` (source, broker endpoint, topic, message type, group/edge node/device, raw bytes, decode status, birth status, seq, bdSeq, QoS/retain, receive time, session id). Each metric goes into `sparkplug_metrics` (name, datatype, value, is_historical, publisher-asserted time, Sparkplug quality or NULL). Reports that cannot be decoded, and data that arrives before any birth, are still stored, labelled `undecodable` or `before_birth`. The recorder does not write `collection_diagnostics` yet.
- **API**: `GET /api/evidence` gains `robot_reports` (latest 100, newest first, metrics included). `GET /api/robot-reports/<id>` returns the raw payload (hex and base64), the decoded metrics, `time_basis` and `evidence_kind`. Existing fields and `/api/observations/<id>` are unchanged.

## Deferred to later tickets

Robot coverage gaps and deaths as diagnostics, rebirth requests and the publish gate (#22). STATE, Primary Host and late data (#23). A shared timeline (#24). `demo --with-robot` (#25). Aliases, templates and datasets are not decoded. No Sparkplug conformance is claimed and the TCK has not been run.

## Learning note

- **MQTT broker**: a post office for messages. Clients publish to a *topic* (an address such as `spBv1.0/embodiq-demo/DDATA/robot-cell-1/robot-1`), and the broker forwards each message to everyone subscribed. The broker does not stamp messages with a time or say who sent them.
- **Sparkplug B**: a set of rules on top of MQTT for industrial devices. It fixes the topic layout, encodes payloads as protobuf, and says the device must announce itself first (**birth**) and be announced as gone at the end (**death**).
- **seq / bdSeq**: `seq` counts 0–255 on every message so a listener can spot a missing one. `bdSeq` pairs a birth with its matching death.
- **Will (Last Will and Testament)**: a message the robot hands to the broker in advance. The broker publishes it if the robot vanishes without saying goodbye, and that is how NDEATH can arrive even when the robot has crashed.
- **Publisher-asserted time**: a time written inside the payload by the robot itself. It is the robot's claim and nobody checks it. Only `received_at` comes from our own clock.

**Exercise:** start the broker and recorder, then run `simulate-robot --ticks 3` twice. On `/evidence`, open the robot reports. Why does each NBIRTH show `seq` 0 while NDEATH has no `seq`? Then inspect one DDATA report and compare `received_at` with `publisher_asserted_time`. Which one would you trust if the robot's clock were wrong?
