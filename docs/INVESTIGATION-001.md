# Recorded conveyor investigation

Ticket #9 extends the existing collector into a recorded evidence investigation.
This increment shows missing coverage without claiming live machine health.

## Wireframe and design choice

The wireframe was shared before the UI rewrite. The user chose **timeline and
missing coverage** as the most prominent information. It uses the light industrial
palette recorded in design issue #4, with text and patterns alongside colors.

```text
Conveyor investigation                         [Evidence window]
Recorded evidence / current health unverified

Aligned signal observations ── [missing coverage] ── observations
Collection events: interruption detected → subscription restored

What the evidence supports / what remains unknown
Last reports in selected window, with quality and timestamps
Source observations                            [Inspect]
Collection diagnostics                         [Expand]
```

Signal dots represent actual reports; they are not interpolated into a complete
machine history. Each source/endpoint gets its own timeline. A reported stopped
state is not automatically labelled failure. Gray hatching marks missing coverage
and the label states that machine behavior there is unknown.

## Inspect the result

Run the existing simulator and collector, then start the dashboard against their
database. Select **Latest recorded window** to inspect the latest 15 minutes of
stored evidence. This also works for a saved experiment whose last evidence is old.
Short experiments automatically fit their actual recorded extent, up to the latest
15 minutes. Explicitly entered windows are preserved. Window inputs use the browser's local time; the plotted axis and displayed evidence
timestamps identify UTC and their clock domain.

The evidence HTTP response preserves its existing fields and adds an
`investigation` containing the selected window, source-separated observations,
diagnostics and detected gaps. Optional `start` and `end` are timezone-aware ISO
timestamps. `limit` defaults to 500 and accepts 1–2000, independently bounding the
observation and diagnostic rows returned. Truncation is explicit; a narrowed window
can recover detail omitted by the cap. Context preserves an already-open gap's
first known boundary even if the selected window starts during it.

Select an observation's dot or **Inspect** to retrieve its source metadata,
decoded OPC UA DataValue fields and serialized DataValue in base64. This is decoded
source evidence, not original network packets. Missing timestamps remain missing.
Source text is rendered as text, not HTML. Inspection is read-only.

## Experiment and limits

The automated public-HTTP walkthrough uses a real OPC UA connection through a
test-owned TCP link. It cuts that link while leaving the simulator running, changes
a simulated value during the cut, and verifies that the unseen update is not
invented in the investigation. It then restores the connection, closes collection
and reopens the evidence through a new HTTP server. The missing interval remains
inspectable with machine behavior unknown.

Focused HTTP checks cover source separation, bad-quality/null values, decoded
timestamp/picosecond inspection, read-only handling, response truncation, invalid
windows and an interruption that began before the requested window. They build on
the existing transport, restart and metadata-preservation checks.

An interruption starts at its recorded detection boundary. A recorded subscription
restoration closes this diagnostic interval; it is not proof that all machine
observations had arrived by then or that coverage was complete. There is no
backfill, exact interruption-start measurement, atomic signal snapshot or guarantee
of complete change history. Current collector liveness and recovery eligibility
are implemented separately in #10 as described below. These simulation results do not validate behavior
on a real conveyor or establish a physical failure cause.

## Learning checkpoint

The user can change the expected screen wording for the missing interval or help
write an assertion that recovery keeps the earlier gap visible. The important
distinction is between a newly received running report and evidence of running
throughout an unobserved interval.

## Live collection and recovery · ticket #10

The evidence response now also provides a separate `live` assessment. It is not an
interpretation of the selected historical window. Collection and machine state are
shown separately, with the assessment time and inspectable supporting report IDs.

Each connection attempt has a new subscription-session identity. Observations and
diagnostics retain this identity in nullable additive columns; the dashboard can
still inspect older saved databases read-only without migrating them. Reports from
an earlier session cannot establish machine state after a recovered connection.

The collector records monitoring liveness every two seconds while checking its
subscription. The display expires monitoring after six seconds. These are display
parameters, not guarantees of exact detection or complete observation coverage.
An unchanged signal can remain a usable latest report while collection monitoring
continues; its age is distinct from collector liveness. Missing, bad, uncertain or
conflicting state reports remain unresolved. Stopped is distinct from a reported
fault, and a reported fault does not identify its physical cause.

The compact live summary refreshes independently every two seconds while the
recorded timeline stays on the chosen window. A local expiry timer prevents a
connected badge from surviving indefinitely if requests stall. Failed status
requests clear any current-state implication while leaving earlier evidence
inspectable. Recovery never fills or removes the prior collection gap.

The real TCP interruption check now verifies unknown state during loss, usable
running reports after recovery, and a changed session identity. A separate test
starts a real collector process, kills it without a shutdown report and checks
expiry through the public HTTP interface using controlled display time. Focused
HTTP cases cover awaiting recovered-session data, bad/uncertain quality, normal
stopped and explicit fault reports, quiet signals with fresh monitoring, separate
sources, conflicting identities and old saved-database compatibility.

For a manageable coding contribution, the user can add an assertion to the
recovery walkthrough that an awaiting-data assessment has no supporting report
IDs. This checks that earlier-session evidence has not silently become evidence
for a recovered machine state. Predict the result first, then run that test.

## Downstream-blocked conveyor · ticket #11

Run the simulator with `--scenario downstream`, then collect into a fresh database
and open the dashboard against it. The existing default `fault` scenario is still
available and keeps its original ten-step fault pattern.

In the downstream scenario, steps 1–3 move parcels. The counter reads 3 at step 3.
Steps 4–6 report DownstreamAvailable false, Running false and FaultCode zero; the
counter remains 3. At step 7 downstream availability and reported running recover,
and the counter reaches 4. These steps are declared deterministic experimental
input, not a physical machine model. The UInt64 counter is cumulative within the
simulator process and resets on process restart.

The aligned timeline includes both new signals. **Rule explanations**, separate
from observations, shows a downstream-interlock interpretation with inspectable
Running, DownstreamAvailable and FaultCode report IDs. The live assessment can
label it **Downstream blocked (simulator rule)**. A stopped or flat-count report
alone does not establish motor failure. The reports are not an atomic snapshot;
the interpretation is consistency with the declared simulator rule, not proof of
a physical root cause.

The recorded interpretation clears its working evidence at a collection-gap
boundary or subscription change. It never emits an explanation inside a detected
gap, and bad or uncertain supporting reports do not qualify. Actual initial
subscription deliveries remain inspectable and can support a later interpretation
after subscription restoration. Truncated history does not produce rule
explanations. Counter decreases and changed subscription sessions produce explicit
continuity notices with supporting observations, without inferred negative
throughput. No throughput rate is calculated in this milestone.

The end-to-end test uses a real OPC UA subscription and public HTTP inspection to
follow progress, block and recovery, inspect decoded supporting reports, and reopen
the persisted investigation after collection stops. Focused HTTP cases also cover
initial delivery timing, missing coverage, bad/uncertain evidence, response caps,
counter resets and session discontinuities.

Local validation after this increment: **31 Python tests passed in 33.69 seconds**.
The new end-to-end case initially failed because the downstream scenario was not
available; it passed after the path from simulator to investigation was added.
Separate red/green checks added the visible explanation section and handled source
reports delivered before the subscription-completed diagnostic.

For a small learning task, predict why the counter stays at 3 during steps 4–6.
Then change the downstream test's expected recovery counter to 3, run the test and
read its failure; restore the expected value to 4 and run it again. The assertion
checks reported parcel progress, not a diagnosis of the motor.

## Command / feedback mismatch · ticket #12

Run `uv run python -m embodiq simulate --scenario no-feedback-a`, collect into a
fresh database and inspect it with the dashboard. With the default one-second
period, steps 0 and 3 are intentional command-off stops, steps 1–2 run, steps 4–7
report a command with false motor feedback and false Running, and steps 8–9
recover. FaultCode stays zero and downstream stays available. Parcel progress
pauses while stopped. These are experimental inputs, not a physical model.

The command / feedback interpretation uses a declared two-second receive-time
settling window measured from the most recently delivered command, feedback or
running-state report. It requires usable Boolean reports, zero fault, downstream
available, a single source signal identity and one subscription session. Separate
reports are not treated as an atomic snapshot. Feedback arriving within the
window clears the candidate. Missing feedback evidence is insufficient; the
scenario instead reports a usable explicit false feedback value.

Live interpretation additionally requires current monitored collection. Recorded
interpretation uses a later delivered observation or an actual same-session
collector monitoring record after the settling window. Monitoring records are
timing evidence, not additional machine observations: their diagnostic IDs are
kept separate from the supporting report IDs. Replay resets across gaps,
subscription changes and expired monitoring, and emits nothing on truncated
history. Bad or uncertain feedback cannot support the interpretation. An
intentional command-off stop remains stopped, while an explicit fault report
retains fault precedence even if the running-state report is unusable.

Repeat with `--scenario no-feedback-b`. The first mode stands for unavailable
drive power and the second for a mechanical blockage. They deliberately emit
identical observations, and those hidden causes are never transmitted or saved as
machine evidence. The resulting assessment is identical: **Command / feedback
mismatch (simulator rule)**, with **physical cause unknown**. The simulator does
not claim to model the distinct physics of either cause. A faster simulator period
may resolve the mismatch before two seconds and produce no classification.

The real transport test runs both modes through collection, public HTTP inspection,
settling, recovery and reopened storage, then compares observed values and the
unresolved explanation. Focused HTTP checks cover transient delivery ordering,
intentional stops, bad/uncertain feedback, a gap followed by a new session, and
reported-fault precedence. The first test failed because the two scenarios were
unsupported, then passed after the complete signal-to-investigation path was
implemented.

For a small learning exercise, open the settling-window test and change the
pre-feedback time from 1.999 seconds to 2.001 seconds. Predict which first
assertion should fail, then run it and inspect the evidence. Restore the original
time afterward. This explores the declared display rule; it does not discover a
physical failure threshold.

Local validation after this increment: **37 Python tests passed in 49.42 seconds**;
the extracted browser JavaScript and the diff whitespace check also passed.

## Review corrections

The spec review reproduced two public HTTP failures. A settled mismatch disappeared
from recorded history if the subscribed values stayed unchanged until recovery;
and a usable FaultCode=42 report was hidden by an unusable Running report. New
regressions failed before the fixes and passed afterward. Recorded replay now
uses actual collector heartbeat timing records without inventing machine samples.
A usable fault remains visible with running state and physical cause explicitly
unknown where the independent evidence is insufficient.

The standards review found duplicated gap/session replay in the two rule paths.
They now share report selection and contiguous recorded replay while retaining
separate downstream and feedback predicates. Existing transport/HTTP checks cover
the refactoring; additional boundary checks prevent monitoring after a gap, session
change or liveness expiry from settling old evidence.

Local validation after review corrections: **43 Python tests passed in 51.76
seconds**. Final integrated browser checks and CI are recorded with PR #13.

## Final integrated browser walkthrough

On 2026-11-02, Chromium 156.0.8078.4 passed the committed browser checks against
fresh real downstream observations: recorded timeline rendering, decoded source
inspection, window refresh, visible gaps and truncation, quality and missing
timestamps, overflow notices, escaping, empty/error states, mobile width and no
JavaScript errors. Desktop and mobile captures were visually inspected. The main
dashboard screenshot shows actual collected reports; quality/error fixtures in
the browser checks are explicitly synthetic test inputs.

A separate 24-second collection produced 59 reports, two detected coverage
intervals and two downstream rule explanations, with no response truncation.
After the collector stopped, the live assessment correctly showed collector
stopped and machine unknown, while retaining the earlier running reports and
interlock explanations. This is a recorded simulated experiment, not current
machine health or a physical failure diagnosis.

The user has not yet performed the personal coding exercise or demo walkthrough.
Use the exercises above as the next small learning step.
