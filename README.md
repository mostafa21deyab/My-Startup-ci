# Embodiq Edge

A local industrial observation and team-response experiment. One simulated conveyor reports signals over OPC UA; a read-only subscription collector retains evidence in SQLite; a compact workspace keeps team incidents and local notifications in a separate workflow database. No machine actuation or safety-system control.

**Working software establishes technical feasibility. Integration savings and faster failure investigation remain unvalidated hypotheses.**

[Specification #1](https://github.com/mostafa21deyab/My-Startup/issues/1) · [First slice #2](https://github.com/mostafa21deyab/My-Startup/issues/2) · [Quality and recovery #3](https://github.com/mostafa21deyab/My-Startup/issues/3) · [Dashboard #4](https://github.com/mostafa21deyab/My-Startup/issues/4)

```mermaid
flowchart LR
    S[Simulated conveyor] -->|OPC UA change reports| C[Read-only collector]
    C -->|Values + identity + times + quality| D[(SQLite evidence)]
    C -->|Separate collection diagnostics| D
    D --> T[Recent-observations CLI]
    D --> B[Operations workspace]
    B <-->|Explicit local team workflow| W[(Workflow SQLite)]
```

Picture a conveyor operator's logbook: the machine reports “fault code 42,” and we keep that report with its origin and time. “The motor overheated” would be an explanation requiring evidence; we do not silently turn the report into that conclusion.

## Run on your laptop

Requires Python 3.10+ and [uv](https://docs.astral.sh/uv/). From this repository:

```sh
uv sync --locked --group dev
```

For the complete beginner walkthrough, run one command:

```sh
uv run python -m embodiq demo
```

Open its printed URL. The command owns a real fictional simulator, collector and dashboard on free ports, with fresh temporary data/config. Open Notifications → the fault incident → Plans, enter a local actor label, inspect the fictional source, create a shared checklist and complete the first review step. The fault clears after twelve seconds while team response stays open. **Exercise:** explain why source recovery does not resolve the incident or complete its remaining checklist; record your conclusion in the outcome note. The default investigator shows **Not configured**, ignores inherited provider settings and makes no provider calls. Ctrl-C stops its owned resources and retains the printed evidence directory. See the [connected walkthrough and automatic-mode contract](docs/OPERATIONS-017.md).

For the conveyor plus a fictional MQTT/Sparkplug B robot, run `uv run python -m embodiq demo --with-robot` (needs `mosquitto` installed). In about two minutes it shows both machines on one timeline, a robot fault next to a conveyor stop with the no-causal-link caveat, a robot-only gap, rebirth recovery, and held data arriving late after Embodiq restarts. See the [robot demo walkthrough and M4 learning note](docs/CONNECTIVITY-025.md).

### Packaging cell demo (spec #43)

`uv run python -m embodiq demo --packaging` plays the simulated packaging cell (infeed, pusher, case sealer, palletizer robot, shared air line; needs `mosquitto`), labelled "simulated, physics simplified". The default simulator is the physics cell (`--simulator physics`, docs/physics-cell.md) and its default fault scenario `physics-demo`: worn parts at their starting ages (a pusher guide wearing to a stop, a sticking sealer valve, an end sensor near its end of life), a mis-set flow control after maintenance and a weak compressor, about 48 h of machine time in about 60 s (`physics-story`, the benchmark's story, adds a clogging filter on the pusher); its recorded faults (② out of spec, ③ stop) go to the truth store only. `--simulator legacy` plays the first, fictional cell and its own scenarios unchanged; its default `full-story` has six stops on the pusher and the sealer, each its own fault 104 incident episode, covering all five causes (A fitting leak, B end sensor, C guide friction, D compressor drop, E valve sticking twice; E is never trained, so it shows as an unfamiliar pattern). Likely causes and case memory learn from the selected cell's own generated incidents (known causes only; the unlisted faults never). Every model runs on this machine, with no internet (ADR 0005), and every model output is labelled an inference:

- deviations from the healthy bands, with the TSPulse health score beside them;
- an early warning, signal-only (owner Q7): it opens when the chance of a timeout at any point within 8 h reaches its level two checks in a row; each level is tuned to the false-warning budget (`--warning-budget`, default 1 per 40 healthy h) on held-out healthy seeds and cached. The straight-line trend (bootstrapped residual paths) is the headline, the Chronos forecast beside it as a comparison (its path chance shown as the bounds its quantiles allow); likely causes are shown only as context;
- likely causes with their confidence level (setting) beside the measured value;
- case memory (case matches, similar episodes, recurrences) once a confirmed cause is recorded;
- the incident explanation and follow-up answers, by the template, or by the local model with `--live-investigation`;
- the scorecard, after the run ends, scoring each injected fault against what was shown and against each simple baseline.

Injected faults go only to `truth.sqlite` in the printed demo directory; nothing shows them while the run is live. A model that is not set up is switched off visibly and the run says which path ran. Options: `--simulator physics|legacy`, `--fault-scenario` (built in: `physics-demo`, `physics-story`, `healthy` on the physics cell; `full-story`, `air-leak`, `healthy` on the legacy cell; or a JSON file), `--seed`, `--run-seconds`, `--likely-causes-model`, `--confidence-level`, `--warning-budget`, `--language en|de`, `--live-investigation`.

⚠️ Changed earlier results (owner-approved, 2026-11-24): with TSPulse loaded the vendor's way (no random masking, P56) the legacy demo's first deviation from the air leak comes about 3.7 h earlier (seeds 45-49: 13.0-13.6 h instead of 15.6-17.6 h; fault 104 at 30.4-31.6 h), and every score repeats exactly. With the signal-only gate (review S1) early warnings open later than under the old one-check rule and are no longer hidden by the gradual/sudden table.

One-time setup with the network on (sizes and the Ollama step in [docs/REHEARSAL.md](docs/REHEARSAL.md)):

1. Run `uv sync --group dev --group tspulse --group chronos`.
2. Run `uv run python -m embodiq setup-model` (5.2 GB) and serve the model from Ollama.
3. Run `uv run --group tspulse python -m embodiq setup-tspulse`.
4. Run `uv run --group chronos python -m embodiq setup-chronos`.
5. Run `uv run python -m embodiq train-likely-causes` (physics cell, 1500 generated incidents, about 25 min on 9 cores) and `uv run python -m embodiq train-likely-causes --simulator legacy` (about a minute; the rehearsal plays the legacy full story).
6. Run `uv run --group tspulse python -m embodiq calibrate-case-memory` (the physics cell's case memory; minutes). Without it the physics demo runs with case memory off and says so.
7. Run `uv run python -m embodiq rehearse --check-only`.

Model files live under `data/models/`. A git worktree without them reads the main checkout's copy. `EMBODIQ_TSPULSE_DIR`, `EMBODIQ_CHRONOS_DIR`, `EMBODIQ_LIKELY_CAUSES_DIR` (legacy), `EMBODIQ_LIKELY_CAUSES_PHYSICS_DIR` and `EMBODIQ_CASE_MEMORY_DIR` move them.

Before presenting offline, run `uv run python -m embodiq rehearse`: it blocks outbound network at OS level, plays the full story with the real local models and writes a pass/fail checklist. The presenter checklist is in [docs/REHEARSAL.md](docs/REHEARSAL.md).

The separate-process commands below are useful when inspecting collection independently.

Terminal 1 — start the simulated conveyor:

```sh
uv run python -m embodiq simulate
```

Terminal 2 — collect initial reports and subsequent changes:

```sh
uv run python -m embodiq collect
```

Terminal 3 — inspect the latest 20 stored observations and collection diagnostics:

```sh
uv run python -m embodiq recent --limit 20
uv run python -m embodiq diagnostics --limit 20
```

Or open the operations workspace:

```sh
uv run python -m embodiq dashboard
```

Visit [http://127.0.0.1:8080](http://127.0.0.1:8080). **Sync reports** explicitly imports bounded source records into saved **Team incidents**; **Refresh** only reads. Existing history creates no live alerts. New monitored episodes can notify multiple configured stakeholders, and the team can acknowledge or resolve with a local actor label and outcome note. Recovery remains separate from team resolution. **Notifications** deep-link to incidents and retain read state. **Overview** shows configured assets, current known/unknown assessment and full workflow attention/progress counts; **Recorded source events** keeps the recorded evidence view; **Plans** and **Checklists** show saved incident response and shared procedure-linked steps. Add `--procedure-catalog examples/procedures.demo.json` to review the clearly fictional demo source; missing/unsuitable sources show **Procedure needed**. **Agents** exposes explicit server-owned detection and an optional persistent automatic attempt allowance, off by default. Enabling automatic mode excludes earlier history and uses each eligible live episode at most once; failures consume its allowance. Manual starts run bounded real investigations through the local model on this machine (ADR 0005): no hosted model API is used. Run `uv run python -m embodiq setup-model` once to download the model file and check the local runtime (llama.cpp `llama-server` or Ollama) serves it; `EMBODIQ_MODEL` picks `gemma-4-e4b` (default) or the backup `qwen3-4b-instruct-2507`, and `EMBODIQ_MODEL_URL` the loopback runtime (default `http://127.0.0.1:11434/v1`). `EMBODIQ_MODEL_CONCURRENCY` (default 1) is how many requests the runtime answers at once. Without a running runtime, a run fails visibly and names the setup command. Reports retain scoped citations and source-linked suggestions awaiting human action. See [the checklist walkthrough](docs/OPERATIONS-016.md) and [investigator setup and opt-in live smoke](docs/OPERATIONS-008.md). No model result is simulated.

For labelled fictional machine/location/team metadata and two notification recipients, run `uv run python -m embodiq dashboard --workspace-config examples/workspace.demo.json`. Set `--workflow-db PATH` to reuse a specific workflow file; the default is `<evidence-db>.workflow.sqlite`. See the [team incident walkthrough, HTTP contracts and learning exercise](docs/OPERATIONS-015.md).

**Machine evidence** opens the dedicated timeline at `/evidence`; report links include the selected window and open quality, timestamps and decoded DataValue inspection. Existing `/api/evidence` and `/api/observations/{id}` remain read only; `/api/workspace` adds a bounded recorded-event projection with the same `start`, `end` and `limit` query parameters. These recorded events are not persisted workflow incidents. See the [visual walkthrough and review exercise](docs/OPERATIONS-014.md).

No frontend build or external assets are needed. The dashboard reads source SQLite with a read-only connection and writes team actions only to separate workflow storage; it does not connect to the simulator or control collection. Historical connection records do not prove the collector is currently running. GET inspection handles missing storage without creating either database.

Stop each process with Ctrl-C. Observations remain in `data/observations.sqlite`. To collect for a fixed duration:

```sh
uv run python -m embodiq collect --seconds 120
```

All commands that read/write evidence accept `--db PATH`. The simulator and collector accept `--endpoint opc.tcp://127.0.0.1:PORT/embodiq/`; both must use the same address. `collect --source NAME` identifies the configured source. `dashboard --port PORT` changes the browser port. Only loopback addresses are accepted by the CLI for this experiment; OPC UA uses an explicit simulation-only NoSecurity policy and anonymous read access. Loopback does not authenticate other local processes. Cross-machine access, certificates, and Pi deployment are a later increment.

## Repeat the experiment

```sh
uv run python -m pytest -q
uv run python scripts/experiment.py
```

For a fast local lane, skip the demo end-to-end runs with `uv run python -m pytest -q -m "not slow"`. The default run and CI include them. To match CI exactly (Python 3.12, fresh venv, no model files), run `scripts/ci-local.sh`. Each worktree gets its own venv by default (a cache path keyed by the worktree's top-level directory); `CI_LOCAL_VENV` moves it. If you write its output to a log file, use your own file: never share one with another run or agent.

GitHub CI runs on a public mirror, `mostafa21deyab/My-Startup-ci`: this repo's own Actions do not start (billing). `scripts/ci-mirror.sh <commit>` pushes a filtered snapshot of that commit to the mirror's `ci/<short-sha>` branch (without `docs/demo/`, `docs/pitch/`, `docs/HYPOTHESES.md` and research notes the mirror does not already have), starts `tests.yml` there and prints the run id. Watch it with `gh run watch <id> -R mostafa21deyab/My-Startup-ci --exit-status`. That full run is the merge gate for an integration branch or `main`; locally, run the tests the change affects. Push nothing else to the mirror.

Instant checks (ruff with pyflakes rules, `node --check` on the browser JS, and the fast word guards such as the glossary guard) run first in CI. Run them with `scripts/quick-check.sh`. To run them before every commit, turn on the repo's hook once per clone:

```sh
git config core.hooksPath .githooks
```

The automated two-minute experiment uses separate simulator and collector processes and a fresh database under `data/experiments/`. It stops the simulator around 40 seconds, restarts around 45 seconds, then restarts the collector around 85 seconds. It verifies no invented observations during detected downtime, recovery, retained evidence, and scripted fault reports. A timestamped `summary.json`, database, and process logs remain for review. It selects an unused local port and stops its processes at the end. The test suite also uses real OPC UA connections on temporary ports.

To examine an experiment in the dashboard, pass its database path:

```sh
uv run python -m embodiq dashboard --db data/experiments/YOUR-RUN/observations.sqlite
```

For a manual interruption experiment, stop Terminal 1 while leaving the collector running. Check `diagnostics`, restart the simulator, then check `recent`. No machine values are synthesized to fill the gap.

## What the simulator means

| Signal | OPC UA type | Scripted meaning |
| --- | --- | --- |
| Running | Boolean | False during the scripted fault |
| MotorTemperature | Double | Fictional °C, 35–40 while healthy and 80 during fault; computed by a thermal model in the overheat scenario |
| FaultCode | UInt16 | 0 = none; 42 = scripted fault; 31 = overheat scenario's temperature trip |
| DownstreamAvailable | Boolean | False during the downstream-interlock scenario's blocked steps |
| ParcelCount | UInt64 | Cumulative scripted parcels in this simulator process; resets on restart |
| RunCommand | Boolean | Whether operation is commanded in the declared scenario |
| MotorFeedback | Boolean | Reported motor-running feedback; false is a value, not a missing observation |
| MotorCurrent | Double | Simulated drive current, A: 0.92 A (healthy load, small seeded noise) while MotorFeedback is true, 0 A while false; follows the load in the overheat scenario. Parameters in `docs/conveyor-motor.md` |

The simulator advances once per second. Steps 6 and 7 of each ten-step cycle represent the scripted fault. This is repeatable experimental input, not a physical model or a causal diagnosis. External clients cannot write these variables; internal simulator code can update them. Namespace URI `urn:embodiq:simulated-conveyor` and string node identifiers are stable; the collector resolves the namespace index on each connection.

### Investigate a downstream block

The default `--scenario fault` preserves that original fault cycle. For a repeatable
downstream interlock, start the simulator with:

```sh
uv run python -m embodiq simulate --scenario downstream
```

Use the existing collector and dashboard commands with a fresh evidence database,
for example `--db data/downstream.sqlite`. Run one simulator on the chosen endpoint.
The downstream scenario reports availability false and Running false at steps 4,
5 and 6 of each ten-step cycle, with FaultCode zero. At step 3 the parcel counter
is 3; it stays 3 through the block, then reaches 4 at recovery step 7.

In the investigation, **Rule explanations** links the observed stopped state,
downstream condition and zero fault report. This is consistency with a declared
simulator rule, not proof of a physical motor failure. Missing coverage, unusable
supporting reports or truncated history suppress unsupported explanations. A flat
counter alone never establishes a failure. Counter decreases and subscription
session changes are labelled as continuity questions; no negative throughput or
rate is calculated. See [the investigation walkthrough](docs/INVESTIGATION-001.md).

### Investigate a command / feedback mismatch

```sh
uv run python -m embodiq simulate --scenario no-feedback-a
```

Collect and inspect a fresh database using the same commands above. Use the default
one-second period for the walkthrough. Steps 0 and 3 are intentional commanded-off
stops. Steps 1–2 run normally. Steps 4–7 report RunCommand true, MotorFeedback false,
Running false, FaultCode zero and downstream available. Steps 8–9 recover.

The investigation waits **two seconds after the latest received command, feedback
or running-state report** before showing a mismatch. This conservative receive-time
rule avoids diagnosing transient delivery ordering; it is not a physical motor
timing standard. With a faster simulator period, the absence may resolve before
the settling window and correctly remain unclassified. A connected collector with
a missing or unusable feedback report cannot establish this mismatch.

Repeat with `--scenario no-feedback-b` and another fresh database. The two modes
stand for different hidden simulated causes (unavailable drive power versus a
mechanical blockage) but deliberately emit identical observations. Hidden cause
labels are not transmitted or stored as machine evidence. Both must produce the
same **Command / feedback mismatch (simulator rule)** assessment with **physical
cause unknown**, not a definite failure diagnosis. No automatic corrective action
is taken. Actual fault reports remain separately labelled faults.

### Watch a motor overheat (physics)

```sh
uv run python -m embodiq simulate --scenario overheat
```

Simulated, physics simplified. Unlike the four fixed cycles above, this scenario
computes MotorTemperature from a first-order motor thermal model and trips on its
limit; equations and every parameter, with sources, are in
[`docs/conveyor-motor.md`](docs/conveyor-motor.md). One report covers one machine
minute. With the defaults the injected fault (belt load 1.5 × rated from machine
minute 5) shows as: MotorCurrent 0.92 → 1.98 A on report 5; MotorTemperature
climbing from 64 °C on reports 6–21; fault code 31 and RunCommand false on report 22
(the 150 °C limit); Running and MotorFeedback false and 0 A on report 23. The
conveyor then stays Faulted and Stopped while the temperature falls; nothing
restarts it. `--overload-multiple`, `--overload-start` and `--seed` change the
injected fault and the sensor noise; none of them appears in a report. The reports
are observations only: they do not say what caused the stop.

To play this as the 60-second presenter story, run
`uv run python -m embodiq demo --conveyor-scenario overheat`. It starts the
simulator, collector and dashboard, prints the board URL, and then prints four
moments (Motor current up, Temperature rising, Fault code reported, Conveyor
Stopped), each only after the dashboard API shows it, with its source time,
collector receive time, gap from the previous moment and machine time since the
run began. The demo finds each moment from the reports received so far only; it
never reads or prints the injected fault. "Motor current up" is the first current
report above every earlier one plus 0.06 A (6 × the current sensor sd); "Temperature
rising" is the first temperature report above every one received before the
current-up report plus 1.8 °C (6 × the temperature sensor sd). A moment the
dashboard does not show within 60 s of the previous one stops the demo with an
error; the evidence stays on disk. Presenter steps: [docs/REHEARSAL.md](docs/REHEARSAL.md).

## Evidence and limits

An observation contains configured source name, endpoint, namespace URI, node identifier, signal identifier, typed value, numeric status/quality, source/server timestamps when supplied, collector receive time, and a binary serialization of the decoded OPC UA `DataValue`. Missing timestamps stay null. Bad/uncertain values remain evidence and must not be treated as valid machine state. Original decoded picosecond fields remain in the binary evidence.

`raw_datavalue` is decoded source evidence, not the original network bytes. Its fidelity is limited by the library's decoding, including timestamp precision. JSON fields cover this simulator's scalar types; nonfinite doubles appear as the strings `NaN`, `+Infinity`, or `-Infinity` alongside `value_type=Double`, while binary evidence retains the numeric value. This is not a general arbitrary-OPC-UA-type adapter.

Subscriptions request 100 ms publishing, 50 ms sampling, and a queue of 100 notifications per signal. Servers may revise these parameters. Brief changes can still be missed; finite queues, crashes, and interruptions can lose evidence. The collector preserves reported overflow flags and records an overflow diagnostic when one is received. We do not detect every possible loss, deduplicate reports, backfill history, or provide exactly-once delivery. Reconnection creates fresh subscriptions and initial reports. The SQLite write happens in a small synchronous callback; high-rate throughput and multi-collector concurrency are not established.

Source time describes the source report, server time the server's handling, and receive time the collector callback's entry. They are different clock domains and need not agree. Signals are stored individually, not as an atomic machine snapshot.

Collection diagnostics are separate from machine reports. A server-status read checks connection liveness every 0.5 seconds, independently of signal changes. Interruptions are recorded when detected, not at the exact time they began. There is no proof of continuous coverage between notifications. A gracefully stopped collector records its stop; a crash may leave no stop record. The dashboard therefore shows historical collector reports and observation age without claiming current process health. Storage failures stop collection visibly instead of being swallowed by the subscription callback.

## Reuse and next questions

We reuse [asyncua 2.1.0](https://pypi.org/project/asyncua/) for both OPC UA roles (LGPLv3+), plus Python's SQLite, argument parser, and local HTTP server. No broker, ORM, separate API service, or frontend framework is needed for this slice. SQLite is the shared local evidence store, not a new machine protocol.

Primary references: [OPC UA monitored items and queues](https://reference.opcfoundation.org/specs/OPC-10000-4/5.13.1), [DataValue and timestamps](https://reference.opcfoundation.org/specs/OPC-10000-4/7.11), [security modes](https://reference.opcfoundation.org/specs/OPC-10000-2/4.8), and [asyncua source](https://github.com/FreeOpcUa/opcua-asyncio/tree/v2.1.0).

Use the [glossary](docs/GLOSSARY.md), [evidence decision](docs/adr/0001-preserve-observations-without-diagnoses.md), and [hypothesis ledger](docs/HYPOTHESES.md) to keep vocabulary, irreversible choices, and claims explicit. Work in small research → design → code → test → review increments. Next: review the laptop evidence, select a representative engineer task and baseline, then confirm the Pi model and deploy the relevant components. Investigate MQTT, ROS 2, semantics, correlation, replay, verification, and AI interfaces only when the next experiment needs them. The current local operations slice uses an explicitly configured hosted model for read-only investigation; foundation model training is out of scope.

See [Experiment 001](docs/EXPERIMENT-001.md) for measured results, a dashboard screenshot, and optional isolated browser QA commands. GitHub Actions runs the Python suite on Ubuntu / Python 3.12 for pushed changes and pull requests.
