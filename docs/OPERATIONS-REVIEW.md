# Operations workspace final review

Independent fresh-context reviews of `adfdb31...bda0347` against spec [#4](https://github.com/mostafa21deyab/My-Startup/issues/4) and the approved vertical tickets. Original reports are preserved below under their separate review axes, followed by the single fresh implementer’s resolutions. Original line numbers refer to the reviewed commit.

## Standards

Hard documented violations: none found. The diff follows the glossary's observation/recovery/resolution vocabulary, keeps source evidence read-only and workflow storage separate (README; ADRs 0001–0003), and places domain documentation under `docs/` (`docs/agents/domain.md`). Tooling-enforced checks excluded.

Judgement calls from the smell baseline:

- **Possible Feature Envy — `embodiq/agent.py:294–302`.** `Investigations.update()` reaches through the workflow connection to read and rewrite notifications and append incident activity: `for row in db.execute('SELECT * FROM notifications WHERE incident_id=?', ...)` and `db.execute('UPDATE notifications SET payload=?,version=version+1 ...')`. Notification payload ownership already sits in `Workflow.open_incident()`/`read_notification()`. A notification-format or incident-activity change consequently requires edits in both owners. Consider one Workflow method that records an investigation status against notifications/activity using the existing transaction; keep the investigator responsible for its run lifecycle. This is a maintainability judgement, not an ADR breach or a request for another persistence abstraction.

- **Possible Duplicated Code — `embodiq/workspace.js:104–110` and `134–140`.** Both inboxes repeat the entire arrow/Home/End navigation algorithm, including `const next = event.key === 'Home' ? 0 : event.key === 'End' ? ...` followed by navigation and focus restoration. Keyboard behavior now has two implementations that must change together. A small shared inbox-key handler taking the displayed items would preserve each inbox's filtering and selection while giving keyboard behavior one implementation.

Totals: 0 hard violations; 2 heuristic findings. The more consequential judgement is notification/activity ownership in `Investigations.update()`.

## Spec

Reviewed `adfdb311...bda0347` against the full current #4 body/comment and #14/#15/#16/#8/#17, plus domain decisions and implementation.

- **P2 — Current Overview freezes behind deferred workflow updates** (`embodiq/workspace.js:335–345`, `:355–356`). #17 requires: “Overview shows actual configured assets, current known/unknown state and genuine attention/workflow counts.” When detection creates an incident while an input or inspection dialog is active, the `changed && editing` branch retains the old `overviewData.assets` while updating `live` and `liveReceived`. The asset renderer therefore presents the retained machine snapshot as current indefinitely. A served Chromium/public-HTTP probe held the global actor input focused, appended a fault-42 source report and maintained collector heartbeats: after 8.5 seconds `/api/overview` returned `machine.state = fault`, but the visible configured asset still said **Machine: Running (reported)**. Update current asset assessments independently of deferred incident/forms data, or expire the asset snapshot using its own assessment time. Add browser coverage for this sequence, including collection loss.

Reproduce with `PYTHONPATH=/Users/mostafadeyab/orca/projects/My-Startup /private/tmp/embodiq-ops17-py312/bin/python /private/tmp/embodiq-spec-overview-probe.py`. The temporary script owns and cleans up its free-port HTTP server, writes only temporary evidence/workflow files, and uses installed Playwright with the existing headless Chromium. Screenshot: `/var/folders/39/2xtl5wz52vx6pwd1l7bwwmvm0000gn/T/embodiq-spec-overview-rdc4tgur/stale-overview.png`.

No additional concrete missing requirements or unasked scope found. The bounded investigator, source-linked human checklist and durable automatic allowance are implemented; documentation accurately separates network-fixture checks from live-provider validation, which was not run. No real provider or credentials were used during this review. Temporary probe servers were shut down; source/issue/PR files and existing user processes were untouched.

## Resolutions

- **Standards: notification/activity ownership.** `Workflow.record_investigation_status` now owns the factual notification payload update and incident activity append. `Investigations.update` passes its existing transaction, so persisted run status, same notification IDs/read state and activity still commit together. No new persistence abstraction or transaction is introduced. Existing public HTTP automatic-loop tests cover facts-first notifications, later completed/failed/interrupted status and retained source/incident/checklist boundaries.
- **Standards: duplicated inbox keyboard behavior.** Both recorded and team inboxes use the small `inboxKey(event, items)` handler; filtering and selection remain local to each view. Actual served-browser QA exercises End/Home/ArrowDown in recorded history and End in the team inbox, including focus, URL/history and reload.
- **Spec P2: stale current Overview.** Background polling now replaces the actual asset assessment independently of deferred workflow form/inbox rendering. Overview has its own successful response receipt time; evidence polling cannot freshen a retained asset snapshot. A missing Overview response expires the snapshot to unknown after six seconds. The original reviewer probe reproduced API fault 42 versus visible Running while the actor stayed focused. The checked-in `overview-freshness-check` regression failed at the visible Fault assertion before the fix and then passed focused edits through fault, explicit collection loss, recovery, unavailable Overview response and heartbeat expiry. It also preserves an unfinished team note and inspected evidence while current assessment changes through restored collection and another loss.
- **Coordinator: excessive JSON nesting.** A valid 2411-byte body containing 1200 nested arrays reproduced `RecursionError`/`RemoteDisconnected` on Python 3.10 through public HTTP. JSON decoder recursion errors now return the existing 400 input error. The checked-in HTTP regression verifies a structured error, subsequent useful GETs and no source/workflow file creation. Python 3.12 can decode this depth and reaches the existing field validation; both supported runtimes return 400.
- **Coordinator: compact Overview.** Source/endpoint is disclosed on demand, and its open state survives live updates. The remaining-step count has a precise label, detection status avoids duplicate wording, and absent throughput/forecasts/orders move to a compact neutral Data availability disclosure. Genuine counts, known/unknown state, physical uncertainty and source-change warnings remain intact. Actual desktop/mobile keyless-demo browser QA and screenshots verify the final presentation.

## Reproduce the served-browser freshness regression

Install Playwright/Chromium in your existing browser QA environment, then run from the repository root:

```sh
PYTHONPATH=. \
EMBODIQ_PLAYWRIGHT_MODULE=/path/to/node_modules/playwright \
PLAYWRIGHT_BROWSERS_PATH=/path/to/playwright-browsers \
uv run python scripts/overview-freshness-check.py
```

The command creates and removes its own temporary source/workflow files, uses an unused HTTP port and actual served Chromium UI, and shuts down only its owned processes. It writes explicitly labelled retained-source fixtures through `Store`, not real OPC UA collection. No provider is configured or called. An optional `EMBODIQ_QA_OUTPUT` retains a regression screenshot. The separate actual simulator/collector demo check is `scripts/operations-check.cjs` against a fresh `uv run python -m embodiq demo`, with the same browser variables plus `EMBODIQ_DASHBOARD_URL` and `EMBODIQ_QA_OUTPUT`.

## Final verification

- Full isolated CPython 3.12.14 suite: **99 passed in 124.12 s**, run once after Python changes with `UV_PROJECT_ENVIRONMENT=/private/tmp/embodiq-ops-review-py312 uv run --python 3.12 --locked python -m pytest -q`.
- Focused CPython 3.10.3 compatibility: **3 passed in 4.94 s** (nested JSON, real provider-network tool exchange and automatic interrupted/no-retry status). Source imports resolved to this worktree; the root environment was not modified.
- The checked-in freshness regression passed through actual served Chromium, including actor focus/value, fault/loss/recovery, independent response expiry, collection heartbeat expiry, inspected evidence and unfinished team note. Workflow counts defer during editing and catch up once focus leaves the input.
- The keyless actual simulator/collector `operations-check.cjs` passed: Overview/source/availability disclosure, two factual alerts, deep links, decoded evidence inspection, unavailable agent and watch settings, human checklist, reload, escaped actor text, keyboard selection in both inboxes, browser history and 390 px layout.
- Python 3.10 compilation, JavaScript syntax and `git diff --check` passed. Final actual demo screenshots were visually inspected. No extra full-suite run was performed after the green run. No genuine live-provider run occurred: no private key/model was configured. Existing provider-network fixtures exercise the real adapter/orchestration but cannot establish live-model reliability or industrial diagnostic accuracy.

The user walkthrough and one small learning exercise remain in [OPERATIONS-017](OPERATIONS-017.md). Review completion, issue closure, PR readiness and implementation-worktree cleanup are separate coordinator actions; ticket #17 remained open during this implementer’s work.

## Final screenshots

These are actual final UI captures of the keyless fictional demo using the real simulator and collector. They are not live-provider validation. The retained-source regression above is separately fixture-based. The earlier `operations-workspace*.png` images remain historical #14 artifacts.

- [Overview](images/operations-overview.png)
- [Incident and event log](images/operations-incident.png)
- [Source-linked shared checklist](images/operations-checklist.png)
- [Checklist at 390 px](images/operations-checklist-mobile.png)
