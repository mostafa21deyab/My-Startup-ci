# Embodiq Edge

Vocabulary for observing industrial machines and investigating their behavior.

## Language

**Simulated conveyor**:
A fictional machine used in experiments, with running state, motor temperature, and fault code signals. Its scripted behavior is experimental input, not evidence about a real machine.

**Simulated robot**:
A fictional pick-and-place robot at the simulated conveyor's infeed, reporting its mode, fault code, pick-cycle count and liveness. Like the simulated conveyor, its scripted behavior is experimental input, not evidence about a real machine.

**Signal**:
A named property reported by a machine or its interface, such as running state or motor temperature.

**Observation**:
A recorded report of a signal, with its source identity, available timestamps, and reported quality. An observation records what was reported; it does not establish why the machine behaved that way.
_Avoid_: Explanation, diagnosis

**Signal quality**:
The source's reported assessment of a signal value's usability. A reported value and a usable value are not necessarily the same. When a source reports no quality, quality is unknown; it is neither good nor bad.

**Publisher-asserted time**:
A time a source includes inside its own report, such as a timestamp in a message payload, that the collector cannot verify. It is recorded as the source's claim, never as a verified source timestamp or as the collector's receive time.
_Avoid_: Source timestamp (unless the protocol defines one)

**Data-change notification**:
A source report that a monitored signal's value or quality has changed, or an initial report when monitoring starts. It is distinct from a structured alarm or an explanation of a machine failure.

**Collection gap**:
A period for which observation coverage is known to be interrupted or incomplete. It does not establish that the machine stopped or that no signal changed.

**Reported state**:
What a machine last said about itself: Running, Stopped or Faulted. It answers "what does the machine say?", separately from Reporting status. When the machine is Silent, its reported state is unknown; the last reported state is stale.

**Reporting status**:
Whether a machine's reports are reaching Embodiq: Reporting, Quiet, Silent or Not listening. It answers "are we hearing it?", separately from Reported state.

**Stopped**:
A machine's own report that it is not moving, whatever word the machine uses for it (such as a robot reporting idle). It does not establish a fault.
_Avoid_: Down

**Faulted**:
A machine's own report of an active fault code. It does not establish the physical cause.
_Avoid_: Down, broken

**Silent**:
A reporting status: the machine's reports are not reaching Embodiq during a Collection gap, so its reported state is unknown. A Silent machine is not Stopped or Faulted.
_Avoid_: Down, offline (as a machine state)

**Quiet**:
A monitored machine sending no reports because none of its signals changed. Collection continues, so a Quiet period is not a Collection gap.
_Avoid_: Silent

**Not listening**:
A reporting status: Embodiq's own collector was not listening for this machine (a collector-side Collection gap), so we cannot say what the machine reported. It is shown once as an "Embodiq not listening" band and counted as its own status, never as Silent. It does not establish that the machine stopped or went quiet.
_Avoid_: Silent, offline (for our own outage)

**Unknown time**:
Time during which a machine was Silent, so its reported state is unknown. It is counted as neither running nor stopped, which is why figures such as availability are shown as a range.

**Late report**:
An observation delivered after the period it describes, such as data a source held while nobody was listening. It is shown as arrived late (historical) at the source's claimed time, beside the time it was actually received, and never fills a collection gap.
_Avoid_: Backfill, recovered data

**Stale**:
The status of a source's last reported values once its reports have become unavailable. A stale value is what was last reported, not what is true now.

**Machine communication**:
Reading and interpreting what machines report, across protocols such as OPC UA and Sparkplug B. It never includes sending machine control.
_Avoid_: Machine control

**Primary host application**:
The listener a source is configured to depend on. The source reports only while that listener declares itself online, and holds its reports until it sees it online again.

**Rebirth request**:
A request asking a source to re-announce its full current state after reports were missed or could not be interpreted. Sending it does not establish that the source responded; only a new announcement does.

**Outgoing publication**:
Any message the observing system attempts to send toward a source, whether allowed or refused. Its effect remains unconfirmed until the source's own reports show it.

**Standard operating procedure (SOP)**:
A reusable, approved set of instructions for a recurring operational activity.

**Incident checklist**:
A set of follow-up steps for one particular operational incident, drawn from an applicable approved SOP. Preparing a checklist does not create or approve a new SOP.
_Avoid_: Generated SOP, new SOP

**Incident stakeholder**:
A person or role that needs visibility into an operational incident or participates in its response. An incident can have multiple stakeholders.

**Response team**:
The group of incident stakeholders that collectively handles an incident. Shared team ownership does not require a single named incident coordinator.

**Throughput**:
The number of parcels processed per unit of time, for a stated process boundary and measurement window.

**Forecast**:
An estimate of a future signal value or machine condition based on available evidence and stated assumptions. A forecast is an inference, not a source observation.
_Avoid_: Observed fact, guaranteed outcome

**Remaining useful life (RUL)**:
The time or usage remaining until an asset reaches a defined end-of-life condition. A predicted RUL depends on available evidence and assumptions about future operation.

**Incident episode**:
A continuous source-scoped condition requiring operational review, anchored to its first supporting report. Repeated reports belong to the same episode until usable clearing evidence establishes a boundary.

**Observed recovery**:
A recorded restoration of collection or usable evidence that clears a reported condition. It does not establish what happened during missing coverage or complete the team's response.
_Avoid_: Resolution

**Incident resolution**:
An explicit team decision to close operational follow-up, with an actor and outcome note. Resolution is independent of observed recovery.

**Recorded import**:
Evidence already present when a dataset is attached to the workspace. It remains historical context rather than a new live alert.

**Automatic investigation allowance**:
The total number of new live incident episodes the team has permitted the investigator to attempt automatically. A failed or interrupted attempt still uses that allowance; it does not imply a completed report or a financial spending limit.
