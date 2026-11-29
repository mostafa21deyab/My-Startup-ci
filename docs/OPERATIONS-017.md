# Connected operations loop

The workspace connects collected source facts, in-app stakeholder alerts, bounded optional investigation, a human-applied approved-source checklist and shared team response. Current collection/machine assessment remains separate from incident history, checklist completion and team resolution.

## One local walkthrough

After `uv sync --locked --group dev`, run:

```sh
uv run python -m embodiq demo
```

Open the single URL printed by the command. It owns an actual fictional OPC UA simulator, actual subscription collector and HTTP workspace; it chooses fresh temporary evidence/workflow/config paths and unused loopback ports. Both the asset metadata and fictional procedure applicability use the selected exact source endpoint. It attaches the initial collected baseline through token-checked HTTP before generating one real fault episode. Detection then creates two factual recipient alerts without needing a browser. After twelve seconds the simulator reports clearance; the incident stays open.

Open **Notifications**, follow either alert, and enter a local actor label. Inspect a retained source report, open **Plans**, read the clearly fictional approved-source instructions, create a shared checklist and complete its first review step. Acknowledge the incident, inspect reported recovery, then resolve with a human outcome note when appropriate. These are fictional review instructions, not real-machine maintenance approval.

**One exercise:** after the fault clears, explain why the incident and remaining checklist steps still require human follow-up. Check the source evidence, then record your conclusion in the outcome note. No broad research or infrastructure setup is needed.

The default demo explicitly disables inherited provider configuration: **Not configured**, no provider calls, no canned report. Ctrl-C stops only its owned tasks/server and retains the printed data directory. `--duration 20` provides a bounded run for local QA. Readiness is predicate-based and time-bounded; source startup/readiness failure cleans up owned resources. No user/root preview listeners are stopped.

For a separate genuine provider run, privately configure `OPENAI_API_KEY` and an explicit `EMBODIQ_OPENAI_MODEL` in your local shell, then explicitly run `uv run python -m embodiq demo --live-investigation`. This opts into one automatic attempt using the actual Responses adapter. Do not paste keys into chat, URLs, committed files or browser forms. Missing configuration fails visibly. No live-provider smoke was performed for this slice; keyless/demo and external network-fixture checks do not establish live-model behavior. Existing manual opt-in smoke instructions remain in [OPERATIONS-008](OPERATIONS-008.md).

## Detection and allowance contract

Normal dashboard startup is passive. GETs neither attach datasets, create incidents nor start jobs. In **Agents**, explicitly save **Watch new collected events** to enable the server-owned watcher; optional automatic investigation requires a configured provider/model and enabled detection. Manual **Sync reports** and manual investigation remain available.

- `POST /api/watch` takes exactly `{ "enabled": true, "automatic": false, "limit": 3 }`, with existing Host/Origin/write-token/JSON bounds. Booleans are strict; total attempt allowance is an integer 1..100. Automatic mode with disabled watch or missing provider returns 409. Invalid input returns 400. Enabling detection attaches/syncs the existing dataset explicitly; replacement evidence requires the separate explicit recorded attachment action.
- `GET /api/agents` adds `watch`: enabled/automatic settings, activation time/cursor, total allowance, used/remaining attempts, status, latest background sync/error, policy and bounded receipts. Provider availability/environment and actual job limits/runs remain visible. This GET is read-only and does not initialize storage.
- The watcher reads at most 500 records per half-second tick through existing `Workflow.sync`; durable dataset baseline/cursors/rule state determine episodes and live eligibility. It never auto-reattaches a changed/replaced source. Source trouble stays a visible error and collection gaps stay unknown.
- Enabling automatic mode excludes previously opened incidents and source events recorded before activation. Each tick examines at most 100 new incident records independently of the capped inbox list. A transaction advances the cursor and claims each eligible episode once, spending allowance before provider work. Claims survive failure, interruption, invalid output, queue rejection and process crash; there are no automatic retries. Raising the total allowance permits future episodes. Lowering below used allowance leaves zero remaining; toggling does not refund attempts.
- Automatic dispatch uses the same actual frozen-context validator, provider adapter, duplicate checks, global queue and concurrency limits as manual starts. A crash between claim and job insertion leaves a retained claim without a report. A manual/automatic race can consume an automatic attempt with a visible dispatch error rather than issue duplicate active work. Provider network threads retain the bounded lifecycle limitations documented in #8; shutdown interrupts persisted jobs and stops/joins the watch thread without claiming that DNS/network threads are instantly terminated.
- Facts and one notification per recipient commit in the detection transaction before any provider dispatch. Job running/completed/failed/interrupted status updates those same notification IDs and incident activity, retaining original factual summary, evidence and read state. Model output never creates or completes a checklist, resolves an incident, changes source reports or controls a machine.

## Overview and browser behavior

`GET /api/overview` joins exact configured source/endpoint assets to current live assessment, including configured assets with no reports as unknown/unavailable. Unconfigured observed sources are labelled. Full SQL aggregates report total incidents, open/acknowledged attention, recovered follow-up still open, unread recipient notifications, checklists and remaining steps. The counts are independent of the 500-incident/1,000-notification/500-checklist display caps. Throughput, forecasts and orders remain unavailable.

Background browser polling reads workflow/provider/overview status and source liveness; it never triggers sync or a model. New alerts and job state appear without refresh. While an input/select/textarea or inspection dialog is active, workflow re-rendering is deferred with a visible update message so edits remain intact. Current assessment still expires independently. Incident URLs, browser back/forward, keyboard inbox selection, raw citation inspection, Plans/Checklists and reload retain the same workflow identities.

## Verification

Tests use the already confirmed public `make_server` HTTP seam and served browser. Valid red failures were missing watch status, automatic provider dispatch and the overview route. Green slices cover passive default, keyless detection, enabling cutoff, two facts-first alerts before a blocked provider response, failed/invalid output with spent allowance, exhausted allowance, manual start afterward, active/manual duplicate race, interrupted restart without retry, explicit source replacement, configured unknown assets and honest aggregates above the display cap.

The real-transport end-to-end test uses actual simulator updates/collector, a cuttable OPC TCP link and only an external local Responses HTTP fixture. It proves three genuine tool reads, validated fault-42/procedure citations, one automatic job/two provider rounds, same notification identities, human checklist/source review, two actors/stale conflict, acknowledgement, unknown coverage loss, usable recovery, retained earlier evidence, unfinished checklist, explicit resolution and reopened completion without another provider call. Whole-source bytes are compared only after legitimate collection stops. The demo subprocess check uses explicit test-only inherited provider values to prove the default remains keyless, matching free-port config and owned listener shutdown.

Final measured results and screenshot paths are recorded below after the completed regression run. Provider-fixture results are labelled; no private credential files were read and no live provider was called.

Final verification on 2026-11-02:

- Final full regression: **98 passed in 123.22 s**, CPython 3.12.14, using `UV_PROJECT_ENVIRONMENT=/private/tmp/embodiq-ops17-py312 uv run --python 3.12 --locked python -m pytest -q`. The isolated environment preserves the root Python 3.10 environment.
- Earlier full Python 3.10 run: **97 passed in 123.22 s**; subsequent focused duration/SIGINT demo lifecycle cases: **2 passed in 7.71 s**. Focused workflow/checklist/agent regression: **46 passed in 60.31 s**. No extra full runs were performed after the final green Python 3.12 run.
- The coordinator supplied a public-HTTP red/green Python 3.12 transport diagnosis: `HTTPResponse` closes after its final known-length body chunk; stopping the read loop when closed avoids setting a timeout on an already closed descriptor. The existing provider network tests now pass under 3.12 with the same byte/time limits. This is portability validation, not a live provider call.
- JavaScript syntax, Python compilation and `git diff --check` pass. A real Ctrl-C observation exposed noisy cancellation teardown under Python 3.10; owned signal handlers now request graceful stop, verified through a subprocess and listener shutdown checks.
- `scripts/operations-check.cjs` passed against the actual keyless demo: configured Overview/current state, two factual alerts, deep links, source inspection, detection toggles, unavailable/disabled investigator, human checklist, retained source, reload, literal escaped actor text, keyboard/back navigation and 390 px overflow checks.
- `scripts/operations-auto-check.cjs` passed against a real simulator/collector plus an explicitly external local Responses HTTP fixture: initial factual alerts while the job runs, one validated automatic report, same alert IDs, used/remaining allowance, reload and mobile. `scripts/agent-runs-check.cjs` additionally passed real adapter progress/completion/citations/procedure suggestions, later authentication failure, retained previous report and mobile checks. All fixtures are labelled in the UI.

Screenshot artifacts (desktop and mobile visually inspected):

- `/private/tmp/embodiq-ops17-qa/{overview,notifications,unconfigured,checklist,mobile-checklist,mobile-agents}.png`
- `/private/tmp/embodiq-ops17-auto-qa/{automatic-facts-first,automatic-completed,automatic-mobile}.png`
- `/private/tmp/embodiq-ops17-provider-qa/{running,completed,failed,mobile}.png`

Browser scripts use `EMBODIQ_PLAYWRIGHT_MODULE`, `PLAYWRIGHT_BROWSERS_PATH`, `EMBODIQ_DASHBOARD_URL` and `EMBODIQ_QA_OUTPUT`. The automatic script requires test-owned real source processes and an explicitly external provider fixture with automatic mode enabled and one forthcoming live fault; it asserts fixture provenance before use. The keyless script expects a fresh running `python -m embodiq demo` workspace. Automated transport/fixture reproduction is `uv run python -m pytest -q tests/test_operations_loop.py`.

All owned QA/demo processes were stopped; unrelated root/user sessions were preserved. Independent fresh Standards/Spec review and the single fresh implementer’s resolutions are now recorded in [OPERATIONS-REVIEW](OPERATIONS-REVIEW.md), including the final 99-test regression, served-browser freshness check and checked-in final screenshots. Coordinator owns issue/PR readiness and clean implementation-worktree cleanup. Technical loop validation does not establish real-plant diagnostic accuracy, customer value or live-provider reliability.
