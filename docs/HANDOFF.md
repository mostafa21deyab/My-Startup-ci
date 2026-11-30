# Current M4 state — industrial connectivity (spec #20)

Branch `feat/industrial-connectivity`. A fictional robot reports as a Sparkplug B 3.0 edge node through a loopback Mosquitto (`examples/mosquitto`, ACL, per-client passwords). Embodiq records every report (#21), derives robot-only coverage gaps and sends at most one rebirth per gap through the publish gate (#22, ADR 0004), acts as Primary Host with STATE and shows held historical data as "arrived late" without filling gaps (#23), and shows conveyor and robot on one receive-ordered timeline with the no-causal-link caveat (#24). `embodiq demo --with-robot` runs the five-step story end to end (#25). Walkthroughs and learning notes: [CONNECTIVITY-021](CONNECTIVITY-021.md) to [CONNECTIVITY-025](CONNECTIVITY-025.md). Open: #26 (one manual TCK host-profile run); no conformance is claimed. Robot data does not feed incidents, notifications, checklists or agents.

**Review fixes** (branch `fix/m4-review`; each finding, resolution and red/green evidence in [CONNECTIVITY-REVIEW](CONNECTIVITY-REVIEW.md)):

- Embodiq's own broker outage is no longer blamed on the robot: after a reconnect, sequence tracking restarts, and one rebirth is sent if allowed.
- A real Sparkplug §5.9 reorder timeout: reordered messages are not a gap, and only a persisting hole is recorded and gets one rebirth.
- A crashed recorder leaves a "coverage unknown since last activity" Collection gap.
- The cross-source caveat marks only nearby *changes*.
- New `simulate-robot` scenarios `fault`, `stopped` and `held`, which the demo reuses.
- The served-browser check of the timeline and late strip is a pytest that CI requires (Playwright + Chromium).
- Spec test 7 is documented, the glossary has new terms, and duplicated helpers and constants were consolidated.

Full suite: 135 passed locally (Playwright + Chromium present, browser check required).

# Current operations state — ticket #17

The complete local incident loop is implemented on the operations integration work: persisted facts-first stakeholder alerts, optional bounded real Responses investigation, shared source-linked checklists/team lifecycle, genuine configured-asset Overview and one-command keyless demo. Start with `uv run python -m embodiq demo` and [OPERATIONS-017](OPERATIONS-017.md) for the walkthrough, HTTP/lifecycle/allowance contract and measured validation. Default normal dashboard startup remains passive; default demo explicitly enables detection while keeping the provider **Not configured**. Provider keys/models remain private server settings. No genuine live-provider smoke occurred.

Final review fixes: independent Standards review reported **0 hard violations and 2 heuristics**; Spec review reported **one P2** (Overview retained a stale machine snapshot during active edits). One fresh implementer fixed all three plus the coordinator’s excessive JSON-nesting error and small Overview presentation notes. Overview assessments update/expire independently of deferred workflow edits; notification/activity payload ownership is in Workflow within the same investigation transaction, and inbox keyboard navigation has one small implementation. See [OPERATIONS-REVIEW](OPERATIONS-REVIEW.md) for the unchanged independent reports, per-finding resolutions, red/green evidence and runnable browser regression.

Final regression: **99 passed in 124.12 s**, isolated CPython 3.12.14; focused CPython 3.10 compatibility **3 passed in 4.94 s**, compilation/JavaScript syntax/diff checks passed. The checked-in served-browser regression covers focused actor/form/inspection preservation through fresh faults, collection loss/recovery and independent expiry. Actual simulator/collector keyless desktop/mobile demo QA also passed, including both inbox keyboard paths and checklist/source/notification/reload behavior. Final screenshots are `docs/images/operations-{overview,incident,checklist,checklist-mobile}.png`; older `operations-workspace*.png` remain historical #14 captures. Screenshot/demo and retained-source fixture validation are labelled separately; no genuine live-provider smoke occurred. This review-fix worker made no tracker/PR writes. Coordinator owns final integration, PR readiness, ticket #17 closure and clean implementation-worktree cleanup.

Implementation, independent reviews and review fixes are complete; do not repeat those stages from the historical handoffs below. Consult [PR #18](https://github.com/mostafa21deyab/My-Startup/pull/18), [spec #4](https://github.com/mostafa21deyab/My-Startup/issues/4) and [ticket #17](https://github.com/mostafa21deyab/My-Startup/issues/17) for authoritative current readiness, merge and closure state. This document records tested implementation facts rather than asserting that the PR has merged.

The earlier sections below preserve original project context; their stage descriptions predate the integrated operations slices. Current contracts are OPERATIONS-014/015/016/008/017.

# Embodiq Edge — continuation handoff

Updated 2026-11-02. Read this before continuing planning or implementation in a new chat.

## Completed bounded read-only investigator — #8

Incidents and Agents now run actual OpenAI Responses jobs with private server-side `OPENAI_API_KEY` and explicit `EMBODIQ_OPENAI_MODEL`, or show Not configured without a call. Asynchronous queued/running/completed/failed/interrupted jobs retain frozen verified incident evidence, dataset/version context, applicable approved/retained procedure sources, concise read receipts and validated structured reports in workflow storage. Restart interrupts active work without resubmitting. Only three scoped read tools exist; no machine/source/workflow write tool is exposed. Duplicate starts, queue/concurrency, rounds/calls/time/output and validation failures are bounded and visible.

Reports are unverified model interpretations. Fixed server-owned constraints preserve physical uncertainty, unknown gaps, independently valid fault reports and indistinguishable feedback causes. Exact cited procedure steps await human action; no checklist is created or completed by a run. Incidents show compact status/actions, Agents shows the report/activity with asset/location, source inspection and prior saved runs on demand. Local provider fixtures are explicitly labelled in saved run provenance and the UI.

See [OPERATIONS-008.md](OPERATIONS-008.md) for private setup, public HTTP contracts, limits, verification and `scripts/investigate-smoke.py`. Current official function-calling/structured-output docs were fetched and applied. Tool outputs replay with `call_id`; reasoning items replay only in memory and are absent from stored/browser reports. No key/model was available: **live-provider smoke was not run and has not passed**. The adapter and orchestration were exercised through a local external-provider HTTP fixture, not an app canned-success path.

Browser QA passed against a real OPC UA simulator/collector capture: progress, completed report, citations, approved-source suggestions, reload/history, auth failure, unavailable state and 390 px layout. Screenshots: `/private/tmp/embodiq-ops8-browser/screenshots/{unconfigured,running,completed,mobile,failed}.png`. **89 Python tests passed** in 101.54 s, including actual process-crash recovery, provider network fixtures and real collector/transport regressions. JavaScript syntax and Python compilation checks passed. The opt-in smoke command correctly refused a fixture; it has not contacted a live model.

**Next: #17**, opt-in bounded automatic incident-to-action loop. Fetch #4/#17 fresh; start at the next-worker pointers in OPERATIONS-008. `automatic_eligible`, facts-first notifications and stable episodes are already durable. No automatic provider trigger exists yet. Preserve the real bounded job path, private configuration, uncertainty constraints and source-linked human checklist workflow. Tracker/PR integration remains coordinator-owned.

## Completed shared procedure-linked checklists — #16

Plans and Checklists now show real incident response workflow: review an applicable approved source, create a retained source/version/step snapshot, and save shared pending/in-progress/complete progress with actor/time history. A two-page stale update is rejected visibly. Missing or unsuitable approved sources show Procedure needed and a team review task; fictional demo instructions require matching explicitly demo-labelled incident metadata. No individual owner/claim is required, and checklist completion does not resolve an incident or change recovery.

Configuration adds `--procedure-catalog examples/procedures.demo.json`, a read-only bounded JSON catalog with exact source/endpoint/kind applicability and content signatures. Direct catalog reads reflect file/version changes; saved checklist source snapshots remain inspectable and workable, with a current-source warning. No approval/authoring endpoint or production schedule is introduced. `make_server` adds only the optional `procedure_catalog` keyword; existing evidence/workflow contracts remain. See [OPERATIONS-016.md](OPERATIONS-016.md) for APIs, reproduction, verification and the learning exercise.

Verification: four new public HTTP checklist tests pass, covering creation/provenance/reopen/source-byte preservation, shared updates/conflicts, catalog change/removal and missing/unsuitable/withdrawn/invalid sources. Browser QA passed against a real simulator/collector capture: source review, missing actor, create, two actors, stale 409, reload, Plans/Checklists links, evidence/source inspection, retained old-version wording, Procedure needed and mobile overflow. Screenshots: `/private/tmp/embodiq-ops16-qa/{source-review,conflict,desktop,retained-source,procedure-needed,mobile}.png`. **58 Python tests passed** in 66.65 s, including the real transport/recovery suites. The recorded downstream browser regression also passed after updating its Plans/Checklists assertions. A final focused HTTP recheck passed 22 tests in 20.04 s. Applied-procedure metadata is on demand; source-change warnings stay visible.

**#8 is completed above.** The following describes the #16 handoff at that time: real read-only investigation agent. Use a fresh context and fetch #4/#8. Read OPERATIONS-015/016 and ADRs; the settled seam is public dashboard HTTP and served-browser behavior, with only the provider network substituted. Preserve scoped citations, read-only catalog/source snapshots, immutable observations, facts-first notifications and durable eligibility for later #17. There is no provider job/adapter or automatic loop yet. Credentials/model remain unconfigured; no provider call or live-model validation occurred in #16. Tracker/PR integration remains coordinator-owned.

## Completed persistent team incidents — #15

The compact workspace now has saved Team incidents, multiple stakeholder notifications, local actor-labelled acknowledgement/resolution and notification read state. Explicit **Sync reports** imports bounded source pages; all GET inspection remains read-only and initializes neither source nor workflow storage. History is recorded, while eligible fresh post-attachment events create facts-first notifications. Incident, recovery, activity, cursor and notification insertion are transactional in a separate workflow SQLite file.

Episode/source boundaries survive restart and one-record sync pages: usable zero clears a node-scoped fault, changed positive codes/reconnect without clearance stay one episode, coverage retries share their first boundary, and simulator-rule timing retains actual heartbeat evidence. Observed recovery never closes team work. Dataset generations and typed immutable row references reject replaced or changed source reports instead of redirecting old IDs. A rotating integrity sweep is bounded; exact citation checks happen on every inspection.

Configuration: `dashboard --workflow-db PATH --workspace-config examples/workspace.demo.json`; the default workflow file is `<db>.workflow.sqlite`. Demo metadata is labelled, missing location/recipients remain explicit, and no individual coordinator is required. See [OPERATIONS-015.md](OPERATIONS-015.md) for the runnable demonstration, public API contracts, TDD evidence, limitations and next-worker instructions; ADR 0002 records the persistence/identity policy.

Verification: **54 Python tests passed** in 63.18 s, including a real simulator/collector/TCP-interruption incident-to-notification test and the prior source/transport/recovery/legacy suite. Headless Chromium 156.0.8078.4 passed real live notification, shared-team actions, two-page conflict, resolution/read persistence, deep links, decoded inspection, search/keyboard and 390 px mobile checks. The recorded downstream workspace browser suite also passed. A final focused HTTP rerun passed 18 tests after tightening verified binary decoding and cached rule-reference validation. Screenshots: `/private/tmp/embodiq-ops15-qa/{notifications,desktop,mobile}.png` and `recorded/{desktop,mobile}.png`. No provider or external messages ran.

**#16 is completed above.** The workflow/source split, generation-scoped references, facts-first notifications and durable `automatic_eligible` remain intact. Continue with #8 using the current handoff above; automatic orchestration remains #17. Tracker/PR integration is coordinated separately.

## Completed compact recorded workspace — #14

The landing page now serves the compact operations inbox/action layout; `/evidence` retains the detailed investigation. `/api/workspace` is a read-only, bounded projection of actual recorded faults, gaps, quality warnings and simulator-rule interpretations. Source identity, missing location, unknown physical cause and current assessment remain explicit. URL navigation/selection, search/filter, keyboard selection and mobile layouts are implemented. Agents/Plans/Checklists have honest unavailable states. See `docs/OPERATIONS-014.md` for screenshots, the walkthrough, TDD evidence and one learning exercise.

Verification: 47 Python tests passed, including real transport/recovery and legacy read-only inspection. Real simulator/collector browser QA passed; separate actual SQLite fixtures covered escaping, bad/uncertain quality, missing/corrupt storage and mobile overflow. This was the recorded-view foundation; #15 adds the persisted workflow described above. Tracker changes are coordinated separately.

## Current work — operations workspace and real investigator

The user reviewed the evidence page as too text-heavy and asked for a compact Linear/Horizontal mix plus a real model-backed investigation agent. They delegated the visual mix and requested the sequence to-spec → to-tickets → implement-spec, with a **fresh context for each implementation ticket**.

The current integration branch is `feat/operations-workspace`, based on the completed investigation branch. [Spec #4](https://github.com/mostafa21deyab/My-Startup/issues/4) is published and labelled ready-for-agent. The user approved the five-ticket breakdown and invoked `to-tickets`; all five are published as native sub-issues with native blocking links:

1. [#14 — Compact recorded workspace](https://github.com/mostafa21deyab/My-Startup/issues/14), no blockers.
2. [#15 — Persistent team incidents and notifications](https://github.com/mostafa21deyab/My-Startup/issues/15), blocked by #14.
3. [#16 — SOP-linked shared checklist and response plan](https://github.com/mostafa21deyab/My-Startup/issues/16), blocked by #15.
4. [#8 — Real read-only investigator](https://github.com/mostafa21deyab/My-Startup/issues/8), blocked by #16. The existing issue was reused and moved under #4; its obsolete dependency on the whole parent was replaced.
5. [#17 — Bounded automatic incident-to-action loop](https://github.com/mostafa21deyab/My-Startup/issues/17), blocked by #8.

At ticket publication all five were open and labelled ready-for-agent. #14–#16 belong to milestone M2; #8 and #17 belong to M3. The completed #14/#15/#16/#8 slices are described above; optional automatic orchestration remains #17. Parent spec content and state were preserved during ticket publication.

Confirmed vocabulary is now in the glossary: incident checklist from an approved SOP; multiple stakeholder recipients; shared response-team ownership with no mandatory individual coordinator. New reusable SOP authoring is separate. The real provider adapter is included in scope, but no provider key or model is configured locally. Never request a key in chat or describe a provider fixture as a live-model run.

Prototype source: branch `prototype/operations-workspace`, commit `77d1d3e`, including its design notes. Reuse its visual ideas, not hardcoded incident rows, preview booleans or port-specific links. The selected mix uses its incident action view and compact inbox; the prototype itself remains separate from application code.

Fresh workers should fetch #4 and their published ticket, then read the glossary, ADR, relevant code/tests and a concise context pack. Spawn them without inherited conversation history. The local preparatory pack is `/private/tmp/embodiq-ops-worker-context.md`; GitHub is authoritative for ticket bodies and dependencies. The agreed test boundary remains public dashboard HTTP behavior and the served workspace, with only the external model provider substituted in automated tests. No new interview or repeated test-seam permission is needed.

The sections below describe the completed evidence foundation and earlier context. That implementation remains available in PR #13, stacked on PR #5; neither was merged during this session.

## Start here

1. Read this file, `README.md`, `docs/GLOSSARY.md`, the evidence-preservation ADR under `docs/adr/`, and applicable `AGENTS.md` instructions.
2. Inspect the current branch and working tree. Continue the current operations work on `feat/operations-workspace`; use `feat/incident-investigation` / [PR #13](https://github.com/mostafa21deyab/My-Startup/pull/13) as the tested foundation, stacked on [PR #5](https://github.com/mostafa21deyab/My-Startup/pull/5). Preserve existing local changes, including untracked agent configuration.
3. Read [roadmap #1](https://github.com/mostafa21deyab/My-Startup/issues/1), [investigation spec #7](https://github.com/mostafa21deyab/My-Startup/issues/7) and its child tickets #9–#12. [Dashboard design #4](https://github.com/mostafa21deyab/My-Startup/issues/4) records the broader screen direction and exact palette. Tickets/specs belong in `mostafa21deyab/My-Startup` via `gh`; verify the repository before writing.
4. Give a short assessment and concrete next step. The focused grilling session is finished; do not restart a broad interview. Explain routine technical choices and proceed once the user's current prompt authorizes implementation.

## Latest user direction

The user wants to learn by building toward **Forgis-style machine intelligence plus Horizontal-style operational agents**. Reproducing publicly visible capabilities/workflows is an acceptable prototype strategy. Outperforming competitors or proving differentiation is **not a prerequisite to building this learning prototype**. Commercial differentiation and customer validation remain later questions; functioning software alone establishes neither.

SDA is a possible enabling infrastructure example and potential competitor, not a selected dependency. The user did not request a three-vendor integration. Keep Embodiq independent enough to reuse different infrastructure. No vendor accounts, integrations, trials or private capabilities have been tested.

The user is new to industrial automation and product building, prefers concise explanations, visual examples, concrete failure scenarios and candid CTO/adviser feedback. Let them shape priorities; avoid a sequence of leading yes/no approvals. Provide reasons and counterarguments without making lack of novelty a reason to stop learning. Research only the next uncertainty, then design → code → test → review in small increments.

The user has read the introductory PLC resource and project glossary. They chose **timeline and missing coverage** as the investigation screen's main focus and helped define the recovery behavior: connection loss leaves machine state unknown; usable recovered reports update the present assessment while the earlier gap stays unknown. A stopped report alone is not a failure. The public dashboard HTTP test boundary and four-ticket breakdown were confirmed, and the user invoked `implement-spec`. Keep one useful learning task active rather than requiring more skill selection or broad research. A hands-on coding exercise and personal demo walkthrough are still available in `docs/INVESTIGATION-001.md`; do not claim the user has completed them.

## Boundaries

- Local-first, initially read-only; laptop first, Raspberry Pi later once its model is known.
- Preserve source identity, typed values, reported quality, available source/server timestamps, collector receive time, and raw decoded observations. Keep observations, calculations, forecasts and explanations distinct.
- No machine actuation, safety-system control, automatic ordering, invented observations during gaps, unsupported diagnostic certainty, or foundation-model training in this sprint.
- Modular code in one application; scalability is a measurement question, not a claim justified by module boundaries.

## What actually exists

The original observation commits are `76fc3a9` and `ce8d6fe`; the investigation builds on them in commits `992c218`, `c8ca6f9`, `46ce099` and `84d5c58`, followed by review fixes. Python + pinned asyncua 2.1.0, standard-library SQLite/CLI/local HTTP, with a lockfile:

- Simulated read-only OPC UA conveyor: Running, MotorTemperature, FaultCode, DownstreamAvailable, ParcelCount, RunCommand, MotorFeedback and MotorCurrent.
- Data-change subscription collector, decoded binary DataValue retention, quality/timestamps, interruption diagnostics and subscription recreation.
- `recent` and `diagnostics` CLI commands, plus a light industrial investigation view with source-separated timelines, explicit gaps, rule explanations, counter discontinuity notices and decoded-DataValue inspection.
- Separate live collection and machine assessments. Two-second monitoring records expire after six seconds; recovery requires usable reports from the recovered subscription. Recorded history is separate from present liveness.
- Physics `overheat` simulator mode (#81): first-order motor thermal model, trip at 150 °C with fault code 31, then Faulted and Stopped while cooling (docs/conveyor-motor.md).
- `demo --conveyor-scenario overheat` (#82): the 60-second overheat story; prints the four moments (current up, temperature rising, fault code, Stopped) only after the dashboard API shows them, with API times (docs/REHEARSAL.md).
- Deterministic `fault`, `downstream`, `no-feedback-a` and `no-feedback-b` simulator modes. The two feedback modes emit identical reports and leave the physical cause unresolved after a declared two-second receive-time settling window.
- After review fixes, 43 Python tests passed locally in 51.76 seconds. Read the final PR checks and latest investigation notes for later validation. Real transport tests exercise interruption while the simulated machine continues, recovery, persisted evidence, downstream blocking and indistinguishable mismatch causes. The public HTTP boundary is the agreed behavioral test seam.
- A 120.5-second process experiment stored 151 observations, including 11 scripted fault reports, and exercised simulator and collector restarts. See `docs/EXPERIMENT-001.md`.
- Isolated browser QA covered normal/empty/bad-quality/error views, mobile width, escaping, and overflow warnings. Native browser access was denied; a fresh headless Chromium was used successfully.

The investigation page follows the selected light industrial palette and prioritizes the timeline/gaps. The simulator's scheduled behavior is experimental input, not a credible degradation or life-prediction model. A trained prognostics model and tested Pi deployment remain future work; later operations slices add the real bounded investigation adapter and configured-asset overview. Do not describe those as implemented.

Run commands and scenario examples are in `README.md`; use `uv run python -m pytest -q` when application changes justify testing. `data/` contains ignored local evidence and is not required in a fresh clone. Check active listeners and process ownership before launching a dashboard or stopping processes; existing user sessions must be preserved. Temporary QA tooling and local preview processes are not deployment infrastructure.

## Agreed product and design direction

First scenario: warehouse conveyor moving parcels. One shared workspace serves engineers and management:

- Facility overview: throughput and recorded stops, with a simple 2D receiving → conveyor → dispatch diagram. Throughput needs a parcel counter and a stated measurement window/coverage.
- Machine investigation: aligned signal history, reported faults, source evidence and explicit collection gaps; raw observations remain inspectable.
- Prediction Lab: separately labelled NASA C-MAPSS simulated turbofan-engine RUL experiment, measured in operating cycles. [Ticket #6](https://github.com/mostafa21deyab/My-Startup/issues/6) proposes FD001, whole-engine validation, a simple baseline and held-out evaluation. This is selected future research work, not evidence of conveyor life or replacement timing.

Visual reference: **DesignPrompts**, confirmed as the Reddit gallery the user meant. Use a **light industrial** direction. The user delegated palette choices: pale gray/white surfaces, graphite text, steel-blue observed data and controls, amber forecasts/review notices, red explicit faults/errors, gray unavailable evidence. Pair colors with labels/patterns. Exact values and screen notes live in #4. Share a concrete wireframe before a substantial UI rewrite so the user can steer the design.

## Bounded investigation slice

The user authorized and confirmed [spec #7](https://github.com/mostafa21deyab/My-Startup/issues/7), then the four vertical slices #9–#12. Their implementation is on the integration branch; check PR #13 and the tracker for final review/closure state. The focused design interview is finished. A concise wireframe was shared before the UI rewrite, and the user's timeline/gap preference was applied.

Use three deterministic, clearly labelled simulated scenarios:

1. Downstream unavailable: preserve the sequence and known interlock condition that prevented progress.
2. Run command present, motor feedback absent: identify the mismatch and missing evidence. Include indistinguishable hidden causes to verify the tool admits it cannot identify the exact physical cause.
3. Collection connection lost while the simulated machine may still operate: show missing coverage without calling it a machine stop.

The implementation adds the signals needed for these cases and the parcel counter, keeping source observations separate from declared-rule explanations. Review fixes retain a quiet settled mismatch using actual collector monitoring records as timing evidence, and preserve a usable fault report even when Running is unusable. This is not a general root-cause engine. The broader dashboard remains milestone M2/#4, and a read-only investigation assistant remains milestone M3/#8; later operations work selects the configurable OpenAI Responses adapter, with no model hardcoded.

## Evidence and open questions

- `docs/HYPOTHESES.md`: technical observations vs unvalidated product claims.
- `docs/research/2026-10-31-existing-platforms.md`: public vendor capabilities, access limits, SDA interpretation and corrected user thesis.
- `docs/research/2026-10-31-practitioner-problem-evidence.md`: six concrete Reddit discussions, self-reported and not representative validation. Existing HMI/PLC/historian workflows are the relevant comparison; raw-log reading alone is a weak assumed baseline. The narrow X search found no sufficiently concrete firsthand source.

Open commercial questions can be investigated alongside building. Keep diagnosis, integration effort and management reporting distinct. No live customer workflow comparison, customer interview, willingness-to-pay test, or vendor hands-on trial has occurred.

The earlier design pause was superseded by the user's `implement-spec` instruction. Continue from the actual implementation/review state, rather than restarting the original broad planning or grilling session. PR readiness and merging remain distinct; do not claim PR #13 or its base PR #5 has merged without checking.
