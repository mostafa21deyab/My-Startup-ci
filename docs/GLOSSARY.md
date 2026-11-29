# Embodiq Edge

Vocabulary for observing industrial machines and investigating their behavior.

## Language

**Simulated conveyor**:
A fictional machine used in experiments, with running state, motor temperature, motor current, and fault code signals. Its scripted behavior is experimental input, not evidence about a real machine.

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
_German_: Running: Läuft · Stopped: Gestoppt · Faulted: Störung

**Reporting status**:
Whether a machine's reports are reaching Embodiq: Reporting, Quiet, Silent or Not listening. It answers "are we hearing it?", separately from Reported state.
_German_: Reporting: Meldet · Quiet: Ruhig · Silent: Stumm · Not listening: Hört nicht zu

**Stopped**:
A machine's own report that it is not moving, whatever word the machine uses for it (such as a robot reporting idle). It does not establish a fault.
_Avoid_: Down

**Faulted**:
A machine's own report of an active fault code. It does not establish the physical cause.
_Avoid_: Down, broken
_German_: Störung
_Avoid (German)_: kaputt, defekt

**Silent**:
A reporting status: the machine's reports are not reaching Embodiq during a Collection gap, so its reported state is unknown. A Silent machine is not Stopped or Faulted.
_Avoid_: Down, offline (as a machine state)
_German_: Stumm
_Avoid (German)_: offline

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
A continuous source-scoped condition requiring operational review, anchored to its first supporting report. Repeated reports belong to the same episode until usable clearing evidence establishes a boundary. When a station stops while its warning episode is open, that warning episode becomes the incident episode: the fault report is its stop anchor, and what it held before the stop stays marked "before the stop".
_German_: Störungsepisode

**Observed recovery**:
A recorded restoration of collection or usable evidence that clears a reported condition. It does not establish what happened during missing coverage or complete the team's response.
_Avoid_: Resolution

**Incident resolution**:
An explicit team decision to close operational follow-up, with an actor and outcome note. Resolution is independent of observed recovery.

**CMMS**:
The plant's own maintenance management system, such as SAP PM or Maximo, holding work orders, spare parts and repair history. It stays the system of record for maintenance work; Embodiq connects to it and never replaces it.
_Avoid_: Maintenance module

**Work order**:
A CMMS record of maintenance work to be done on an asset, with its status from request to completion. It belongs to the CMMS; Embodiq keeps none of its own.

**Recorded import**:
Evidence already present when a dataset is attached to the workspace. It remains historical context rather than a new live alert.

**Automatic investigation allowance**:
The total number of new live incident episodes the team has permitted the investigator to attempt automatically. A failed or interrupted attempt still uses that allowance; it does not imply a completed report or a financial spending limit.

**Simulated packaging cell**:
A fictional cell of an infeed conveyor, a pneumatic pusher, a pneumatic case sealer and the simulated robot as palletizer, all on one shared air line. Its injected faults are experimental input, not evidence about a real machine. It is played by one of two simulators, chosen by name: "physics" (the default: published flow and cylinder equations and a real part set, docs/physics-cell.md) or "legacy" (the first, small invented physics; earlier runs reproduce on it). Either way its output is simulated, labelled "simulated, physics simplified".

**Healthy baseline**:
The range of a signal's behavior during known-healthy operation, for a stated operating condition such as line speed. Leaving it is a deviation, not a fault and not a cause.
_Avoid_: Normal (unqualified)
_German_: Normalband

**Health score**:
How unusual a machine's recent signals are next to its healthy baseline, scaled so 1 is the most any known-healthy run reached. Above 1 for long enough is a deviation. It is an inference, not a reported state.
_Avoid_: Anomaly score, health (unqualified)
_German_: Zustandswert
_Avoid (German)_: Anomaliewert

**Deviation**:
A banded signal outside its healthy baseline, or a health score above 1, for several reports in a row while the machine reports running. It is declared at the report that makes it a deviation; from then on it can be shown. It is an inference, not a fault and not a cause.
_Avoid_: Anomaly, alarm, fault
_German_: Abweichung
_Avoid (German)_: Anomalie, Alarm

**Known cause**:
A physical cause named as a component and a failure, such as "pusher P1 · fitting leak", that Embodiq can list among likely causes and that people pick when recording a confirmed cause.
_Avoid_: Failure code
_German_: Bekannte Ursache

**Known cause list**:
The fixed list of known causes a station can have, the same on every incident episode on that station whatever happened. People pick from it when recording a confirmed cause; it is static configuration, not an inference.
_Avoid_: Likely causes

**Likely causes**:
The short list of physical causes the evidence supports for one incident episode, with a stated confidence that the true cause is in the list. It is an inference, never an observation or a confirmed cause.
_Avoid_: Diagnosis, root cause
_German_: Wahrscheinliche Ursachen

**Confidence level**:
The stated chance that the true known cause is in the likely causes, such as 90%, held on incidents like the training ones. A higher level lists more causes. It is a setting, not how sure Embodiq is about one episode. The measured confidence level is how often the list held the true cause on held-out incidents, stated with its count and interval. Always say which one is meant.
_Avoid_: Coverage (for this setting; coverage is about collection), accuracy, certainty
_German_: Konfidenzniveau

**Unfamiliar pattern**:
Evidence for an incident episode that resembles neither a known cause nor any case. It means Embodiq has no basis to name a cause, not that the cause is new.
_Avoid_: Unknown fault, new fault
_German_: Unbekanntes Muster
_Avoid (German)_: unbekannter Fehler

**Unlisted fault**:
An injected fault whose cause is not on the known cause list. It is experiment ground truth, hidden like any injected fault; whether Embodiq shows an unfamiliar pattern for it is what gets scored.
_Avoid_: Unknown fault, unfamiliar pattern (for the truth)

**Early warning**:
A forecast that a known kind of incident is likely within a stated horizon, such as "timeouts likely within 4 h". Like any forecast, it is an inference. The straight-line trend's estimate is its headline; the Chronos forecast is shown beside it as a comparison. A chance from the Chronos forecast is always shown marked "(Chronos forecast, not calibrated)": its quantiles were never calibrated on the cell, so the chance is the model's, not a measured frequency. It is the largest single-step chance read off the quantiles, not the chance of a timeout at any point within the horizon, and is labelled so ("<10%" at its floor).
_Avoid_: Alarm, prediction
_German_: Frühwarnung
_Avoid (German)_: Alarm

**Warning episode**:
The team's record of an early warning on one station: "may stop", before any stop. It opens when an early warning opens for that station and is anchored to that warning (an inference, never an observation). Repeat warnings on the station join it while it is open. When the forecast clears it shows "forecast cleared" but stays open until a person closes it with an outcome: fixed (with a confirmed cause), false warning, sensor issue, change of operation, or other (with a note). If the station stops while it is open, it becomes the incident episode. A closed warning episode is never reopened; a later stop opens a new incident episode that refers back to it.
_Avoid_: Alarm, warning incident, prediction
_German_: Warnepisode
_Avoid (German)_: Alarm

**Incident explanation**:
A plain-language account of one incident episode or warning episode, in the team's chosen language, written only from its evidence, likely causes and incident checklist. Every statement cites evidence; it adds no facts of its own. A warning episode's says the machine may stop within the warning's horizon and that it has not stopped.
_Avoid_: Diagnosis, AI answer

**Evidence pack**:
Everything an incident explanation may say about one incident episode or warning episode, fixed when it is built: key observations with their evidence IDs, deviations, likely causes, where to fix, and the incident checklist. An incident episode's holds only what was known when the fault was reported; a warning episode's only what was known when its warning opened, with the warning itself in place of a fault report. An explanation that states anything not in it is rejected. Code builds it; like incident explanations and follow-up answers, it is kept in the inference store, never with the team's records.
_German_: Evidenzpaket

**Template fallback**:
The fixed template's incident explanation, shown when the local model's text fails the check against the evidence pack or the model gives no answer, including when it did not answer within the run's time limit, or its run was refused a queue place (the run claims one only once the evidence pack exists). It is labelled as a fallback and says why; the rejected text is never shown. The template is also the yardstick the model's text is scored against. A template the model was never asked to replace (another language not yet requested) is shown as the template, not as a fallback.
Each path is shown by its exact name, the same in the workspace, the API, the scorecard and the demo log: "Model text"; "Template (model text rejected: <reason>)"; "Template (model did not answer: <reason>)"; "Template (model not asked: <reason>)" (its run got no queue place); "Template" (the model was not asked to word this language). In German: "Modelltext", "Vorlage (Modelltext abgelehnt: …)", "Vorlage (Modell hat nicht geantwortet: …)", "Vorlage (Modell nicht gefragt: …)", "Vorlage". No label says a bare "fallback".
_Avoid_: Default answer, error message

**Explanation language**:
The language a viewer reads incident explanations in, English or German. The site has a default language; each viewer can switch in the header. Both languages word the same evidence pack: the same numbers (German with a decimal comma), IDs and citations. The local model words the site's language as soon as the episode opens; it words another language only when a viewer asks for it. Everything else Embodiq writes follows the viewer's language too: state words, machine names, deviation and warning labels, cause names, suggested questions and scorecard labels. What a machine reported (a fault code, its own word for its state) and signal IDs stay exactly as sent.

**Approved wording**:
An SOP step's text exactly as the approved SOP states it, in the SOP's own language. When a viewer reads another language, a non-safety step may be phrased in that language; a safety step is always shown only in its approved wording, word for word, never phrased by a model. The model names a safety step by its step ID only; code inserts the approved wording, in incident explanations and follow-up answers alike.
_Avoid_: Translation, original text

**Follow-up answer**:
The answer to one question a person asks about an incident episode under its incident explanation. It draws only on the episode's evidence pack, cites evidence like the explanation, and passes the same check. With no support in the pack it says "not in the evidence". It is answered in the language the question is asked in, and keeps that wording when a viewer later reads another language.

**Retrieval fallback**:
The evidence pack's own lines and SOP steps that share words with a follow-up question, shown when the local model's answer fails the check or the model gives no answer. It is labelled as a fallback and says why; the rejected answer is never shown. It is also the yardstick model answers are scored against.
Each path is shown by its exact name, the same in the workspace, the API and the scorecard: "Model answer"; "Evidence lines (model answer rejected: <reason>)"; "Evidence lines (model did not answer: <reason>)" (also when the local model is off or busy); "Not in the evidence" (when the evidence lines find nothing after the model's answer was not shown, the same reason follows in brackets). In German: "Modellantwort", "Belegzeilen (Modellantwort abgelehnt: …)", "Belegzeilen (Modell hat nicht geantwortet: …)", "Nicht in der Evidenz". No label says a bare "fallback".
_Avoid_: Search result, default answer

**Machine map**:
Static configuration that names each component a known cause can hit and where to find it on the machine, such as "fitting P1-F2, behind guard door 2". It is the same whatever fault occurs.

**Confirmed cause**:
The physical cause or causes, and the fix, that a named member of the response team recorded after the machine was checked or fixed. It is a human record and may differ from the likely causes; incident resolution does not require one. A mistaken one is corrected by a new linked record, never overwritten. Case memory and any training learn only from these records, never from AI-made text.
_Avoid_: Diagnosis, label, ground truth

**Case**:
A past incident episode with a confirmed cause, kept so later episodes can be compared with it. An episode resolved without a confirmed cause is not a case.

**Case match**:
An inference that a new incident episode's evidence closely resembles a case. It points to that case's confirmed cause; it does not confirm the new episode's cause.
_Avoid_: Confirmed diagnosis
_German_: Falltreffer

**Similar episode**:
A past incident episode whose evidence resembles the current one but that has no confirmed cause. It is shown as context ("no cause found last time"), never as a case match.
_German_: Ähnliche Episode

**Recurrence**:
A new incident episode that resembles a case and starts soon after that case's fix. It suggests the fix did not hold; it does not establish that the confirmed cause was wrong.
_German_: Wiederkehr

**Case memory**:
The layer that compares a new incident episode with earlier ones on its station: it shows case matches, similar episodes and recurrences. It uses only what the team had recorded before the episode opened.
_Avoid_: Diagnosis history, learned labels
_German_: Fallgedächtnis

**Recorded fault**:
What a data source states really went wrong, where, when it began and when it was repaired, such as a maintenance report's "air leak, 28 Feb" in a public dataset. It is ground truth for scoring, kept apart from observations, hidden while incidents are handled and read only afterwards. It is never evidence a model may see.
_Avoid_: Label (unqualified), confirmed cause

**Out of spec**:
The condition of a part once it crosses a stated limit for its kind, such as a valve whose switch-off delay exceeds 2.5 times its catalog value. It is recorded-fault truth, not an inference; a part can be out of spec for a long time before the machine stops.
_Avoid_: Faulty, worn out

**Not detectable**:
A recorded fault that none of the available signals or tests could show, such as an internal leak too small for any running sensor. It is counted apart from missed warnings, with the sensor or test that would show it.

**Leak-down test**:
A check at an idle time that shuts off a station's air and times how fast its pressure falls; a faster fall means a bigger leak. Its readings are observations like any other.

**Injected fault**:
The recorded fault of a simulated run: the fault the simulated packaging cell was scripted to produce. It is the experiment's ground truth, hidden while the incident is handled and used only to score Embodiq afterwards.
_Avoid_: Confirmed cause

**Fault scenario**:
The starting point a simulated run plays from: each part's starting age, the injected faults and when they begin, and operating conditions such as line speed or lubrication. The presenter picks one before a run; how fast a part then wears follows from its use, not from the scenario, and no fault is injected by hand during the run.

**Scorecard**:
The page shown only after a simulated run ends that scores each injected fault against what Embodiq showed: incident episodes, deviations, likely causes, early warnings and case matches, each beside its simple baseline. It holds measured values only, with no pass marks, and is not evidence about a real machine.
_Avoid_: Report card, accuracy (unqualified)
