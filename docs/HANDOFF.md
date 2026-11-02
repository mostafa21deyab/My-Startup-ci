# Embodiq Edge — continuation handoff

Updated 2026-11-02. Read this before continuing planning or implementation in a new chat.

## Start here

1. Read this file, `README.md`, `docs/GLOSSARY.md`, the evidence-preservation ADR under `docs/adr/`, and applicable `AGENTS.md` instructions.
2. Inspect the current branch and working tree. Continue `feat/day1-observation-slice`, whose application draft is [PR #5](https://github.com/mostafa21deyab/My-Startup/pull/5). Preserve existing local changes.
3. Read [product brief #1](https://github.com/mostafa21deyab/My-Startup/issues/1) and [dashboard design #4](https://github.com/mostafa21deyab/My-Startup/issues/4) for current proposed scope and exact palette. Tickets/specs belong in `mostafa21deyab/My-Startup` via `gh`; verify the repository before writing.
4. Give a short assessment and concrete next step. The focused grilling session is finished; do not restart a broad interview. Explain routine technical choices and proceed once the user's current prompt authorizes implementation.

## Latest user direction

The user wants to learn by building toward [product direction: removed in this mirror]. Reproducing publicly visible capabilities/workflows is an acceptable prototype strategy. Outperforming competitors or proving differentiation is **not a prerequisite to building this learning prototype**. Commercial differentiation and customer validation remain later questions; functioning software alone establishes neither.

SDA is a possible enabling infrastructure example and potential competitor, not a selected dependency. The user did not request a three-vendor integration. Keep Embodiq independent enough to reuse different infrastructure. No vendor accounts, integrations, trials or private capabilities have been tested.

The user is new to industrial automation and product building, prefers concise explanations, visual examples, concrete failure scenarios and candid CTO/adviser feedback. Let them shape priorities; avoid a sequence of leading yes/no approvals. Provide reasons and counterarguments without making lack of novelty a reason to stop learning. Research only the next uncertainty, then design → code → test → review in small increments.

## Boundaries

- Local-first, initially read-only; laptop first, Raspberry Pi later once its model is known.
- Preserve source identity, typed values, reported quality, available source/server timestamps, collector receive time, and raw decoded observations. Keep observations, calculations, forecasts and explanations distinct.
- No machine actuation, safety-system control, automatic ordering, invented observations during gaps, unsupported diagnostic certainty, or foundation-model training in this sprint.
- Modular code in one application; scalability is a measurement question, not a claim justified by module boundaries.

## What actually exists

The application commits are `76fc3a9` and `ce8d6fe`. Python + pinned asyncua 2.1.0, standard-library SQLite/CLI/local HTTP, with a lockfile:

- Simulated read-only OPC UA conveyor: Running, MotorTemperature, FaultCode.
- Data-change subscription collector, decoded binary DataValue retention, quality/timestamps, interruption diagnostics and subscription recreation.
- `recent` and `diagnostics` CLI commands, plus a simple read-only browser view.
- 14 Python tests passed locally. GitHub Actions passed on Ubuntu / Python 3.12 for the existing application draft, verified again on 2026-11-02.
- A 120.5-second process experiment stored 151 observations, including 11 scripted fault reports, and exercised simulator and collector restarts. See `docs/EXPERIMENT-001.md`.
- Isolated browser QA covered normal/empty/bad-quality/error views, mobile width, escaping, and overflow warnings. Native browser access was denied; a fresh headless Chromium was used successfully.

The existing dark dashboard is **provisional** and predates the agreed visual design. The current simulator has scheduled abrupt faults; it is not a credible degradation or life-prediction model. There is no parcel counter, facility-flow view, incident timeline, investigation agent, trained prognostics model, or tested Pi deployment yet. Do not describe those as implemented.

Run commands are in `README.md`; use `uv run python -m pytest -q` when application changes justify testing. `data/` contains ignored local evidence and is not required in a fresh clone. A Python listener was present on `127.0.0.1:8080` on 2026-11-02; inspect it before launching another dashboard or stopping processes.

## Agreed product and design direction

First scenario: warehouse conveyor moving parcels. One shared workspace serves engineers and management:

- Facility overview: throughput and recorded stops, with a simple 2D receiving → conveyor → dispatch diagram. Throughput needs a parcel counter and a stated measurement window/coverage.
- Machine investigation: aligned signal history, reported faults, source evidence and explicit collection gaps; raw observations remain inspectable.
- Prediction Lab: separately labelled NASA C-MAPSS simulated turbofan-engine RUL experiment, measured in operating cycles. [Ticket #6](https://github.com/mostafa21deyab/My-Startup/issues/6) proposes FD001, whole-engine validation, a simple baseline and held-out evaluation. This is selected future research work, not evidence of conveyor life or replacement timing.

Visual reference: **DesignPrompts**, confirmed as the Reddit gallery the user meant. Use a **light industrial** direction. The user delegated palette choices: pale gray/white surfaces, graphite text, steel-blue observed data and controls, amber forecasts/review notices, red explicit faults/errors, gray unavailable evidence. Pair colors with labels/patterns. Exact values and screen notes live in #4. Share a concrete wireframe before a substantial UI rewrite so the user can steer the design.

## Recommended next bounded build

Proposed continuation, not a claim of prior approval: extend the existing pipeline into **one evidence-based stoppage investigation**. If the user's new-chat prompt explicitly asks to resume/build this slice, that resumes implementation within the boundaries above; avoid requesting the same authorization again.

Use three deterministic, clearly labelled simulated scenarios:

1. Downstream unavailable: preserve the sequence and known interlock condition that prevented progress.
2. Run command present, motor feedback absent: identify the mismatch and missing evidence. Include indistinguishable hidden causes to verify the tool admits it cannot identify the exact physical cause.
3. Collection connection lost while the simulated machine may still operate: show missing coverage without calling it a machine stop.

Add only the signals needed for these cases and the parcel counter. Present a small timeline/evidence view, with observations separate from explanations based on declared simulator rules. Verify real transport and persistence, scenario outcomes, gap visibility and unsupported-cause rejection. This is not a general root-cause engine. After the path works, a later read-only investigation agent can query its evidence and draft a cited report; an agent/model/provider choice has not been made.

## Evidence and open questions

- `docs/HYPOTHESES.md`: technical observations vs unvalidated product claims.
- `docs/research/2026-10-31-existing-platforms.md`: public vendor capabilities, access limits, SDA interpretation and corrected user thesis.
- `docs/research/2026-10-31-practitioner-problem-evidence.md`: six concrete Reddit discussions, self-reported and not representative validation. Existing HMI/PLC/historian workflows are the relevant comparison; raw-log reading alone is a weak assumed baseline. The narrow X search found no sufficiently concrete firsthand source.

Open commercial questions can be investigated alongside building. Keep diagnosis, integration effort and management reporting distinct. No live customer workflow comparison, customer interview, willingness-to-pay test, or vendor hands-on trial has occurred.

Further coding was paused when the user asked to finish design first. This handoff itself does not override that pause. A fresh user instruction to resume implementation does. Only documentation/research was changed during the later discussion.
