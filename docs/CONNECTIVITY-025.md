# The conveyor and robot demo (#25)

`embodiq demo --with-robot` tells the whole M4 story in about two minutes, against real processes. You watch a second machine, a fictional robot reporting over MQTT/Sparkplug B, sit next to the conveyor. You then see what Embodiq records when the robot faults, drops out, recovers, and when Embodiq itself restarts.

The plain `embodiq demo` is unchanged and still needs no Mosquitto.

## Run it

```sh
brew install mosquitto          # Ubuntu: sudo apt install mosquitto
uv run python -m embodiq demo --with-robot
```

Open the printed **Evidence page** URL. Each `Step N:` line is printed only after the demo has seen that step's evidence through the dashboard's public HTTP API. Each step is held for 20 s so you can look (`--step-seconds` changes this). After step 5 everything keeps running until Ctrl-C, or until `--duration` seconds have passed. The evidence directory is kept and its path is printed.

If Mosquitto is missing, the command exits at once with the install hint and starts nothing.

### What runs

| Process | What it is |
|---|---|
| Conveyor | The fictional OPC UA conveyor, in the demo process. Its values change every second, so it keeps reporting. |
| Conveyor collector | `collect`, in the demo process. |
| Mosquitto | The checked-in `examples/mosquitto` config (loopback, per-client passwords, ACL) on a free port. |
| Robot | The public simulated robot (`SimulatedRobot`, the same scripted behavior as `simulate-robot`), driven by the demo script (experimental input, not machine evidence). It waits for Embodiq's STATE online before it births. |
| MQTT recorder | `collect-mqtt --allow-publish state --allow-publish rebirth` as the robot's **Primary Host**. It runs as its own subprocess so it can really be restarted. |
| Dashboard | `/evidence`, on a free port. |

## The five steps

**1. Both machines appear.** On **Conveyor and robot · one timeline**, conveyor rows (OPC UA) and robot rows (Sparkplug B over MQTT) are listed together. They are ordered by Embodiq's receive time, because that is the only clock both sources share.

**2. Robot fault, then conveyor stop.** The robot reports `Mode = "faulted", FaultCode = 17`. About a second later the conveyor reports `Running = false`. Those two changes carry **"No causal link established; robot times are publisher-asserted."** No incident or conclusion is created from the robot data.

![Robot fault, then conveyor stop, with the caveat](images/robot-demo-step2-timeline.png)

**3. Robot drops out.** The robot loses its network connection abruptly, and the broker publishes its NDEATH Will. **Robot collection gaps** shows a *robot-only* gap with machine state *unknown*, which is not a fault. The conveyor keeps reporting. A window inside the gap shows conveyor rows only:

![Only conveyor rows during the robot gap](images/robot-demo-step3-timeline.png)

**4. Rebirth recovers it.** The robot reconnects, but its birth message is "lost". Embodiq receives data without a valid birth, so it cannot interpret it. It sends **one** Node Control/Rebirth request through the publish gate. The robot answers with a new birth. That birth closes the gap (`closed_by: mqtt_observed_recovery`) and marks the request **confirmed**. Sending the request alone proves nothing; the birth is the evidence.

![Outgoing publications: STATE and one rebirth](images/robot-demo-publications.png)

**5. Embodiq restarts.** The recorder stops cleanly and publishes STATE offline. The robot sees that, holds its reports in memory, and waits. When the recorder starts again (STATE online), the robot births and sends the held reports marked *historical*. They appear in **Arrived late · robot held data** at the robot's claimed time, labelled *time not verified*, with Embodiq's real receive time. The **collector gap** for the restart stays in **Robot collection gaps**: late data does not mean we were listening.

![Arrived late strip](images/robot-demo-late.png)
![Robot coverage: the robot dropout gap and the collector restart gap](images/robot-demo-coverage.png)

Screenshots are from a real run at default pacing (Chromium 1280 px, no page errors, no horizontal overflow). The story took about 1 min 50 s from start to step 5.

### Something to notice

In this demo both sources report every second, but only *changes* are compared: a new Running, FaultCode or Mode value, or a robot birth or death (see [CONNECTIVITY-024](CONNECTIVITY-024.md)). Periodic robot reports that repeat "picking" carry no caveat. The demo checks the robot's fault change and the conveyor's stop change as a pair. Even for that pair, closeness in time never implies cause.

## Checks

- `tests/test_robot_demo.py` runs `demo --with-robot --step-seconds 1.5` as a real subprocess (Mosquitto, robot, recorder, conveyor, dashboard). Through the demo's public `/api/evidence`, `/api/timeline` and `/api/incidents` it checks: both sources present; the robot fault followed by the conveyor stop, both with the caveat; a robot-only `robot_death` gap with conveyor rows inside it; exactly one allowed rebirth, confirmed, sent inside the gap; the gap closed by observed recovery; one closed `collector_stopped` gap; late reports labelled, received after the restart and inside a recorded gap, and absent from the live timeline; no robot data in incidents. A second test checks the clear error when Mosquitto is missing.
- The plain demo's tests are untouched. Full suite: `uv run python -m pytest -q` passed 125 tests.

## Learning note: the whole M4 milestone in plain English

You added a second kind of machine source and learned how to trust it only as far as the evidence allows.

- **MQTT**: a message bus. Machines *publish* messages to *topics* on a **broker** (here Mosquitto), and listeners *subscribe*. Nobody talks to the machine directly. The broker can enforce who may publish where (the ACL).
- **Sparkplug B**: a convention on top of MQTT. It fixes the topic layout (`spBv1.0/group/KIND/edge-node/device`) and the payload format (protobuf), and defines a lifecycle: **birth** (NBIRTH/DBIRTH, "here is what I will report"), **data** (NDATA/DDATA) and **death** (NDEATH/DDEATH, "my reports stopped").
- **Will**: a message the broker sends *for* a client that vanishes without saying goodbye. The robot's Will is its NDEATH. Embodiq's Will is STATE offline.
- **seq / bdSeq**: counters. A skipped `seq` means messages were missed. `bdSeq` ties a death to the birth it ends.
- **Rebirth**: Embodiq asking the robot to announce itself again. It is the *only* command Embodiq may send, and only through the publish gate (ADR 0004). It is never a machine control.
- **Primary Host and STATE**: the robot waits for its Primary Host (Embodiq) to say "online" before it reports. While the host is offline, the robot holds its data.
- **Historical / late data**: held data sent later. Its time is the robot's claim, so it goes in its own strip and never fills a gap.
- **Collection gap**: a period when reports are missing. It is not a fault or a stop. A robot gap (the robot stopped reporting) and a collector gap (Embodiq stopped listening) are different things.
- **Receive time vs. publisher-asserted time**: Embodiq's clock versus the robot's own claim. Only receive time puts both machines on one timeline, and even then closeness is not cause.

**Exercise:** run the demo. During step 3, write down the gap's start time and look at the conveyor rows inside it. Then, after step 5, open **Outgoing publications** and answer three questions. Which row proves the robot recovered: the rebirth request, or something else? Why does each recorder start record a STATE *offline* row just before STATE online? What would you lose if the late reports were merged into the live timeline?

## Not claimed

No Sparkplug conformance is claimed and the official TCK has not been run. Robot data creates no incidents, notifications or checklists.
