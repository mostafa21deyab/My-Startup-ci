# Recorded operations workspace — #14

This first operations slice replaces the landing page with a compact inbox and incident action view. It projects saved source evidence into recorded events; persistent incident/team workflow is the next slice (#15). No agent, notification, checklist or response plan has been run or saved.

![Recorded incident inbox, event log and evidence panel](images/operations-workspace.png)

## Visual walkthrough

1. Open the dashboard with a collected downstream simulation database. **Incidents** lists actual rule interpretations, usable nonzero fault reports, detected collection gaps and reports needing quality review. A stopped report alone does not create a failure event.
2. Select **Downstream blocked (simulator rule)**. The short account sits above its supporting reports. The right panel labels the rule interpretation, missing evidence and next inspection action. Source names come from the database; unconfigured physical location and response team stay explicit.
3. Open a **Report #** link. The relative `/evidence` page preserves the selected evidence window and opens the original decoded report, including quality and source/server/receive timestamps. **Full timeline** retains aligned signals, missing coverage, diagnostics and counter context.
4. Open a coverage event. The event log labels collection records separately from machine observations. Subscription restoration retains the earlier unknown period. Expand **Current assessment** to see the independently refreshed collection/machine assessment; recorded events do not establish current health.
5. Search by source or event text, filter the event type, and use Up/Down, Home/End on inbox links. Navigation and event selection use URL parameters and browser history. Direct links also accept `start`, `end` and `limit` for a chosen historical window. A selection outside the returned window is explicit.
6. **Overview** counts only returned source/event/gap records. **Agents** says Not configured; **Plans** and **Checklists** say Not available yet. None offers a pretend successful action.

![Narrow-screen workspace](images/operations-workspace-mobile.png)

## Reproduce and review

Run simulator, collector and dashboard in separate terminals, choosing unused ports and a fresh evidence path:

```sh
uv run python -m embodiq simulate --scenario downstream --endpoint opc.tcp://127.0.0.1:14874/embodiq/
uv run python -m embodiq collect --seconds 13 --db /tmp/embodiq-recorded-review.sqlite --endpoint opc.tcp://127.0.0.1:14874/embodiq/
uv run python -m embodiq dashboard --db /tmp/embodiq-recorded-review.sqlite --port 18774
```

Open the printed dashboard URL after collection finishes. The numbers, timestamps and queue contents will reflect that recording, rather than the screenshot. The dashboard process can also start while collection is running; **Refresh** updates recorded history while live assessment refreshes independently.

**One learning exercise:** select the collection gap after the collector stopped. Inspect its diagnostic boundary, then open an earlier Running report. Explain why that report cannot establish what the machine did after collection ended. Compare the recorded rule interpretation with the current Machine unknown label.

## Validation and boundaries

- TDD used the agreed public `make_server` HTTP seam and served workspace. The fault projection failed with HTTP 404 before implementation; the gap/quality/rule slice failed with an empty event set; the shell/deep-link slice failed on the missing workspace navigation. Each passed after its implementation. The browser trace initially failed waiting for the real downstream rule detail before the workspace script was implemented.
- Full Python suite: **47 passed**. Existing real OPC UA transport/recovery, feedback uncertainty, downstream, read-only and decoded-inspection checks passed. Legacy evidence remains unmodified. Unreadable SQLite returns HTTP 503; missing storage is not created.
- `scripts/workspace-check.cjs` passed against an actual simulator/collector recording with Chromium 156. It covers search/filter, keyboard selection, history/reload, unavailable views, decoded inspection and 390px mobile width. Run it with `EMBODIQ_PLAYWRIGHT_MODULE` pointing to an installed Playwright module and `EMBODIQ_DASHBOARD_URL` pointing to the dashboard. `EMBODIQ_QA_OUTPUT` selects screenshot output.
- The existing detailed-evidence browser check passed after moving its entry URL to `/evidence`. Additional browser QA used actual temporary SQLite fixtures for bad/uncertain reports, an independently usable fault, hostile source/diagnostic text, long endpoint details, missing storage and corrupt storage. No source text executed as HTML; there were no JavaScript errors or mobile body overflow.
- QA images were captured at 1440px and 390px widths. Temporary captures are `/private/tmp/embodiq-ops14-qa/{desktop,mobile,quality,quality-mobile,empty,error}.png`; the two normal views are copied here.

The recorded projection is bounded by the evidence window/limit; it is not a stable persisted episode detector. Refresh does not write workflow state or launch a model. No live-provider validation occurred. Physical-cause certainty, throughput rates, machine location and workflow success are not inferred from absent configuration or evidence.
