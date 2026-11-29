# A warning episode becomes the incident episode when its station stops

When a station stops while its warning episode is open, that same record becomes the incident episode instead of a new, linked record opening. The owner chose this on 2026-11-28 so a technician keeps one thread from "may stop" to "stopped": the explanation and follow-up questions from before the stop stay in place, marked "before the stop", and the conversation continues on a fresh evidence pack that includes the fault. The fault report becomes the record's stop anchor, so stop counts and the warning's lead time ("warned 14.8 h ahead") still come from real stops only. A warning episode that a person already closed is never reopened: a later stop opens a new incident episode that refers back to it, so the person's close outcome stands and shows when it was wrong.

Number note: 0006 is taken on the unmerged branch `mostafa21deyab/cmms-agents-grilling`. Warning-episode storage, drafted as 0007 on draft PR #77, is ADR 0009.

## Considered Options

- **Two linked records** (warning episode and incident episode, linked both ways). Tractian works this way: an Insight is separate from a Failure Event, and repair-time figures come from failure events only. It keeps "may stop" and "stopped" apart, but it splits the technician's conversation in two. Rejected for that reason.
- **One record that evolves** (chosen). Siemens Senseye keeps one case per asset problem through to the work order. The cost is that one record carries two anchors (the warning, an inference, and the fault report, an observation), which ADR 0001 requires to stay labelled apart.
