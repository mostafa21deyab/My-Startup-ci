# Embodiq as Primary Host, and late data (#23)

Embodiq can now be the robot's Sparkplug **Primary Host**: the one listener the robot waits for before it reports. While Embodiq is away, the robot holds its reports and sends them later marked *historical*. Embodiq shows those in a separate **"Arrived late"** strip at the robot's claimed time, labelled **time not verified**. The gap while we were not listening stays recorded (ADR 0002).

## Try it

```sh
uv run python -m embodiq broker --port 1883                                                      # terminal 1
uv run python -m embodiq collect-mqtt --allow-publish state --allow-publish rebirth              # terminal 2
uv run python -m embodiq simulate-robot --primary-host embodiq-host --period 0.5                 # terminal 3
uv run python -m embodiq dashboard                                                               # /evidence
```

Stop terminal 2 with Ctrl-C, wait a few seconds, then start it again. Open `/evidence` and look at **Arrived late · robot held data**.

## Implemented Primary Host behaviors

The recorder is the Primary Host only when `--allow-publish state` is set. The allowlist is still empty by default, and without it nothing is published (ADR 0004). `--host-id` sets the STATE topic and defaults to `embodiq-host`, which is already in the broker ACL.

- **Will** (`…-connect-will`, `-will-topic`, `-will-payload`, `-will-qos`, `-will-retained`): on connect, Embodiq registers `spBv1.0/STATE/<host_id>` with payload `{"online":false,"timestamp":T}`, QoS 1, retained. The gate records this as an outgoing publication with outcome `registered_as_will`.
- **Birth** (`…-connect-birth*`, `tck-id-message-flow-phid-sparkplug-subscription`, `-state-publish-payload-timestamp`): once the `spBv1.0/#` subscription is acknowledged (and again after every reconnect), Embodiq publishes `{"online":true,"timestamp":T}`, QoS 1, retained. `T` is the same timestamp as the Will.
- **Clean stop** (`…-host-application-termination`, `-death-payload`, `-death-qos`, `-death-retained`): Embodiq publishes `{"online":false,"timestamp":now}`, QoS 1, retained, and then sends DISCONNECT. On an unclean exit (for example `kill -9`), the broker publishes the Will instead.
- All STATE traffic goes through the publish gate and appears under *Outgoing publications*.
- **Robot side** (`--primary-host`):
  - It subscribes to the host's STATE topic and sends no NBIRTH/DBIRTH until it sees `online:true` (`tck-id-message-flow-edge-node-birth-publish-phid-wait`, `-edge-node-birth-sequence-wait`).
  - It ignores any STATE whose timestamp is older than the last one it saw.
  - When the host goes offline, it publishes NDEATH, disconnects, and reconnects with the next bdSeq to wait again (`…-phid-offline`).
  - While the host is offline it holds each tick's values **in memory**. After its next births it sends them as DDATA, one message per held tick, with `is_historical=true` and the original capture time on each metric.
- **Late data**:
  - `GET /api/evidence` gains `late_reports`: reports with historical metrics, sorted by their claimed time. Each one has `claimed_time`/`claimed_until` (publisher-asserted), `received_at` (our clock), `label: "arrived late"`, `time_label: "time not verified"`, `during_recorded_gap` and `inspect`.
  - Late reports stay out of `/api/timeline`.
  - A clean stop now opens a **collector_stopped** gap. It closes only when the next session connects. Historical reports never close or fill it.
  - `during_recorded_gap` is true only when the claimed time is inside a gap. The robot holds until it *sees* STATE online, and Embodiq publishes that only after it is listening, so a held report can be claimed just after the gap ended, or before Embodiq first started. Those are still late, but not inside a gap.

## Not done / no conformance claim

The official Sparkplug TCK has **not** been run, and no Sparkplug conformance or "Sparkplug Compatible" status is claimed. The `tck-id-*` names in `tests/test_primary_host.py` map our tests to spec assertions; they are not TCK results. The TCK host profile has no store-and-forward assertion.

Deferred:

- Republishing STATE online when Embodiq sees its own STATE offline (`tck-id-message-flow-hid-sparkplug-state-message-delivered`).
- Multiple brokers.
- A persistent robot buffer: held reports are lost if the robot stops.
- A gap for a recorder that dies without recording a stop (`kill -9`). Its Will is sent, but no `collector_*` gap is derived yet.
- `demo --with-robot` (#25).
- A served-browser check of the late strip. The API and page markup are tested over public HTTP.

## Learning note

- **Primary Host**: the application an edge node treats as "the one that must be listening". If it is not listening, the node keeps quiet instead of reporting into the void.
- **STATE**: the host's retained "I'm online/offline" message. Because it is *retained*, a robot that connects later learns the host's status immediately.
- **Will**: a STATE offline message Embodiq gives the broker in advance. The broker publishes it only if Embodiq vanishes without saying goodbye.
- **Store-and-forward / `is_historical`**: data held during an outage and sent later. The robot flags it as not current, and its times are the robot's claim.
- **Late is not live**: late data tells us what the robot *says* happened while we were away. It does not mean we were listening, so the gap stays.

**Exercise:** run the "Try it" steps, but stop the recorder with `kill -9 <pid>` instead of Ctrl-C. Subscribe with `mosquitto_sub -h 127.0.0.1 -p 1883 -u robot-sim -P robot-sim-demo -t spBv1.0/STATE/embodiq-host -v`. Which timestamp does the offline message carry, and why does it match the earlier online message? Then compare `/evidence`: which gap is missing compared with a Ctrl-C stop, and what would you need to record to derive it?
