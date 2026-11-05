# Conveyor and robot on one timeline (#24)

The evidence page now has a **Conveyor and robot · one timeline** panel. It lists conveyor (OPC UA) and robot (Sparkplug) reports together, ordered by the time Embodiq received each one. Each row keeps its own source's time meaning. Rows from different sources that arrived close together carry the label **"No causal link established; robot times are publisher-asserted."** Nothing else is derived across sources: no conclusion, incident or assessment.

## What was built

- **`GET /api/timeline`** (new, read-only; `embodiq/timeline.py`). It takes optional `start`, `end` (ISO) and `limit` (default 200 per source, max 2000) and returns `order`, `nearby_seconds`, `caveat`, `window`, `truncated` and `entries`. Each entry has `source_kind` (`opc_ua`/`sparkplug`), `source_label`, `time_semantics`, `received_at`, `summary`, `own_times`, `inspect` (the existing inspection URL), `state_change`, `nearby_other_source` and `caveat`. If the database is missing it returns an empty list and creates no file.
- **Which rows get the caveat.** Only *changes* are compared. A change (`state_change: true`) is a report with a new value of a state signal (`Running`, `FaultCode` or `Mode`) compared with the same source's previous report of that signal (or its first report), or a robot birth or death. Periodic reports that repeat a state, and continuous readings such as `MotorTemperature` or `PickCount`, are not changes. A change gets the caveat when it was received within **5 seconds** (by Embodiq's clock) of a change from the *other* source. Two conveyor reports never get the caveat, however close. (Conveyor collection gaps are not timeline rows, so they are not compared.)
- Robot reports made only of historical (store-and-forward) metrics are left out. They belong to the "arrived late" strip (#23), not among live reports.
- **Evidence page**: the panel sits below the conveyor timeline and uses a list rather than a table so it fits 390 px. Inspect opens the existing conveyor or robot inspection. With no window chosen, it shows the latest reports from each source; with a chosen window, it uses that window.
- `/api/evidence`, `/api/observations/<id>`, `/api/robot-reports/<id>`, the recorder, workspace, incidents, notifications, checklists and agents are unchanged. A test confirms that workspace, incidents and overview ignore robot reports.

## Checks

- `uv run python -m pytest -q`: 112 passed. New tests are in `tests/test_combined_timeline.py`.
- Served browser (Chromium, desktop and 390 px, no horizontal overflow, no JS errors), now a pytest that CI requires (review fix, see [CONNECTIVITY-REVIEW](CONNECTIVITY-REVIEW.md)):
  `EMBODIQ_PLAYWRIGHT_MODULE=…/node_modules/playwright PLAYWRIGHT_BROWSERS_PATH=… EMBODIQ_QA_OUTPUT=dir uv run python -m pytest tests/test_evidence_browser.py`
- Screenshots: `/private/tmp/claude-501/-Users-mostafadeyab-orca-projects-My-Startup/d1733102-0eeb-44a6-90d3-2a0f21976f24/scratchpad/qa24/combined-timeline-desktop.png` and `…/qa24/combined-timeline-mobile.png` (temporary).

## Learning note

- **Receive time**: when Embodiq's own clock saw a report arrive. It is the only clock both machines share here, so it is the only fair way to put them in one order.
- **Publisher-asserted time**: the robot's own claim inside its message. If the robot's clock is wrong, this time is wrong, and nothing checks it.
- **Correlation vs. causation**: two things happening close together does not mean one caused the other. The robot faulting 0.5 s before the conveyor stopped could be coincidence, a shared cause, or delivery delay.
- **Delivery delay**: MQTT and OPC UA travel different paths. A report can arrive later than the event it describes, so even receive order is not guaranteed to be event order.

**Exercise:** run `tests/test_evidence_browser.py` with `EMBODIQ_QA_OUTPUT` set and open the desktop screenshot. The last conveyor row has no caveat. Why not? Then change `NEARBY_SECONDS` in `embodiq/timeline.py` to 60, rerun the API tests, and watch which test fails. What would a too-wide "nearby" window make an operator wrongly believe?
