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
Window inputs use the browser's local time; the plotted axis and displayed evidence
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
are a separate increment in #10. These simulation results do not validate behavior
on a real conveyor or establish a physical failure cause.

## Learning checkpoint

The user can change the expected screen wording for the missing interval or help
write an assertion that recovery keeps the earlier gap visible. The important
distinction is between a newly received running report and evidence of running
throughout an unobserved interval.
