# Robot collection gaps and safe rebirth recovery (#22)

The MQTT recorder now notices when robot reports go missing, records that as a robot-only **collection gap**, and can ask the robot to re-announce itself (a *rebirth*). It does that through a single **publish gate** that refuses anything else. Nothing that controls machinery can be sent.

## Try it

```sh
uv run python -m embodiq broker --port 1883                                  # terminal 1
uv run python -m embodiq collect-mqtt --allow-publish rebirth                # terminal 2
uv run python -m embodiq simulate-robot --scenario skip_seq --ticks 10       # terminal 3
uv run python -m embodiq dashboard                                           # /evidence → "Robot collection gaps", "Outgoing publications"
```

Without `--allow-publish rebirth` the recorder still notices the gap, but the gate refuses the rebirth and records the refusal.

## What was built

- **Publish gate** (`embodiq/publish_gate.py`): this is the only code that publishes. It classifies each attempt from its topic and payload. `rebirth` means a node NCMD whose payload has exactly one metric, `Node Control/Rebirth`=true. `state` means the host's own STATE JSON. Everything else (DCMD, any other NCMD metric, edge node topics) is `not_permitted` and always refused. The allowlist is the repeatable `--allow-publish {state,rebirth}` option, and it is **empty by default**. Every attempt goes into a new `outgoing_publications` table with time, topic, kind, reason, decision, refusal reason and outcome (`not_sent`, `unconfirmed`, `confirmed` with the id of the birth report that confirmed it, `sent` or `send_failed`). The broker ACL is still the independent second layer, but only for topics: it lets the host write the robot's NCMD topic at all, because rebirth travels there.
- **Coverage diagnostics** go into the existing `collection_diagnostics` table with MQTT-only kinds. `detail` is JSON (`message` plus facts such as `edge_node`).
  - Robot: `mqtt_robot_birth`, `mqtt_robot_death` (NDEATH with matching bdSeq, or DDEATH), `mqtt_stale_marked` (the metrics whose last values are now stale, at our clock), `mqtt_sequence_gap` (expected vs received seq, the seq numbers still missing, and `noticed_at`, when the hole was first seen), `mqtt_data_without_birth`, `mqtt_rebirth_requested` / `mqtt_rebirth_refused`, `mqtt_observed_recovery` (a new valid NBIRTH while a gap was open).
  - Collector: `mqtt_host_connected`, `mqtt_host_interrupted` (we lost the broker; this is **not** robot offline), `mqtt_host_stopped`, `mqtt_host_stop_unrecorded` (found at start: the previous session ended without a recorded stop, e.g. a crash; carries `last_activity_at`). The kind strings are module constants in `embodiq/robot_store.py`.
- **Collection gaps** are derived only from these diagnostics, never from reports. A robot gap opens on a death, a persisting sequence hole (from `noticed_at`) or data without a birth, and closes only on `mqtt_observed_recovery`. A collector gap opens on `mqtt_host_interrupted` or `mqtt_host_stopped` and closes on the next connection; an unrecorded stop opens one from the dead session's last recorded activity, closed only by the start that found it. Every gap has `machine_state: "unknown"`.
- **Our outage is not the robot's**: when Embodiq's own broker connection comes back, sequence tracking restarts from each robot's next report, so messages missed while we were away stay inside the collector gap and never become a robot sequence gap. With `rebirth` allowed, one rebirth (reason: Embodiq resumed listening) re-establishes the robot's state without opening a robot gap.
- **Rebirth rule**: data without a valid birth triggers a rebirth request at once. A sequence mismatch starts the **reorder timeout** (Sparkplug §5.9; `--reorder-timeout`, default 2 s, 0.5 s in tests): the missing seq numbers may still arrive out of order. If they do, nothing is recorded and no rebirth is sent. Only if the hole persists past the timeout is the gap recorded and one request sent. Each gap gets at most one attempt, allowed or refused.
- **Isolation**: the conveyor's diagnostics list, live state, recorded investigation and workspace skip every `mqtt://` endpoint. Workflow sync ignores `mqtt_*` kinds, so a robot gap never creates an incident. The recorder subscribes with MQTT 5 **No Local**, so its own NCMD is never recorded as a robot report.
- **API** (additive): `GET /api/evidence` gains `robot_coverage` (`diagnostics` newest first with parsed `facts`, plus `gaps`) and `outgoing_publications`. The evidence page has two new panels.
- **Robot simulator**: two new scenarios. In `dropout` the network drops abruptly, the broker sends the NDEATH Will, and the robot reconnects with the next bdSeq. In `skip_seq` one seq is skipped. (Review fix: `fault` reports Mode faulted with FaultCode 17 and then clears it, `stopped` reports Mode stopped, and `held` replays held data and needs `--primary-host`.) The robot answers `Node Control/Rebirth` with new births and ignores every other command.

## Safe publishing (spec test 7)

Two independent layers refuse machine commands, and they cover different things (ADR 0004):

- **The broker ACL** rejects anything Embodiq publishes outside its own STATE topic and the robot's own NCMD topic: a DCMD, or an NCMD to another node, never reaches anyone even from a client that bypasses the gate.
- **On the robot's own NCMD topic only the publish gate refuses non-rebirth metrics.** The ACL must allow that topic because a rebirth request travels there, and an ACL cannot look inside a payload. So an NCMD carrying any metric other than a single `Node Control/Rebirth`=true is stopped by the gate alone, before sending, and recorded as refused.

## Deferred

The recorder does not retry a rebirth that is never confirmed. STATE publishing and the robot waiting for the host are in #23, the shared timeline in #24, and the demo in #25. The broker ACL only knows the default robot identity.

## Learning note

- **Collection gap**: a period when we know reports are missing. It says nothing about what the robot did during that time.
- **Sequence number (seq)**: counts 0–255 on every message. If 4 arrives when we expected 3, at least one message was lost.
- **Rebirth**: a host asks an edge node to send its births (NBIRTH/DBIRTH) again so that it can learn the full current state. It is the only command Embodiq may send.
- **Reorder timeout**: a short wait before acting on a sequence gap, in case the missing message was only late.
- **Allowlist**: a list of what is permitted. Anything not on it is refused. Ours starts empty.

**Exercise:** run the recorder **without** `--allow-publish`, then run `simulate-robot --scenario skip_seq --ticks 10`. On `/evidence`, find the refused rebirth under *Outgoing publications* and the open gap under *Robot collection gaps*. Restart the recorder with `--allow-publish rebirth` and run the robot again. Which report confirmed the request, and why does the gap close at that birth and not at the moment the request was sent?
