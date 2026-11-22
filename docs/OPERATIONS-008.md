# Bounded real investigator — #8 (local model, ADR 0005)

> **Updated for [ADR 0005](adr/0005-run-all-models-on-site.md).** The investigator runs on a local language model on this machine. The hosted OpenAI provider this page first described was removed (#44): no API key, no hosted model, no outbound connection at runtime. Sections below keep the original design (frozen context, tools, limits, validation); provider-specific wording is replaced.

The incident action and Agents view start real asynchronous investigation jobs on the local model. Jobs retain their source context, progress, concise read receipts and validated reports in the workflow database. There is no canned-success application path. Without a running local runtime, a start fails visibly and names the setup command.

## Local setup and one live smoke

Continue the real simulator/collector workflow in OPERATIONS-015/016, with an optional reviewed procedure catalog.

1. Download the model file once and check the local runtime serves it: `uv run python -m embodiq setup-model` (add `--check-only` to only report what is missing).
2. Start a local OpenAI-compatible runtime on loopback: Ollama, or llama.cpp `llama-server --port 11434`.
3. Pick the model with `EMBODIQ_MODEL`: `gemma-4-e4b` (default) or the backup `qwen3-4b-instruct-2507`. Set `EMBODIQ_MODEL_URL` only for a non-default loopback runtime (default `http://127.0.0.1:11434/v1`). Set `EMBODIQ_MODEL_CONCURRENCY` (1..4, default 1) to the number of requests the runtime answers at once: Ollama answers one at a time by default (`OLLAMA_NUM_PARALLEL=1`). With one slot a second run waits for the slot before its request starts, so the wait counts against the run deadline, not the request time-out.
4. Start the dashboard:

```sh
uv run python -m embodiq dashboard --db data/conveyor.sqlite \
  --workflow-db data/conveyor-workflow.sqlite \
  --workspace-config examples/workspace.demo.json \
  --procedure-catalog examples/procedures.demo.json --port 18770
```

Use one dashboard process per workflow database and an unused port. The client accepts loopback URLs only (`embodiq/local_model.py`): a hosted endpoint cannot be configured. A runtime that is down, a model it does not serve, or malformed model output produces a failed run, never a fallback answer.

Sync reports explicitly, select a saved incident, review its source facts, then choose **Run investigation**. Open **Report & activity** to inspect the model report. The selected asset/location use configured labels; absent location remains explicit. Refresh/reopen retains completed and failed runs. Stopping/restarting marks queued/running work **interrupted**; it never silently resubmits.

A separately authorized live smoke uses the running dashboard and an existing reviewed incident ID from its URL:

```sh
EMBODIQ_LIVE_SMOKE=1 uv run python scripts/investigate-smoke.py \
  --url http://127.0.0.1:18770 --incident <saved-incident-id>
```

This starts one real local-model run, polls its persisted state and exits nonzero unless a server-validated report completes. Fixture success is not live-model validation.

## Public HTTP and persistence

`make_server` retains all earlier arguments and adds optional server-only `investigation_config`. Omission reads `EMBODIQ_MODEL_URL` / `EMBODIQ_MODEL` (defaults: the local Gemma 4 E4B on `http://127.0.0.1:11434/v1`); `{}` explicitly disables it. The config accepts `model`, a loopback `base_url`, and downward-only limits described below. Only loopback HTTP is permitted. Redirects are rejected, not followed. No browser route can set the model, runtime URL or limits.

- `GET /api/agents`: availability (`configured` or `not_configured`), nonsecret setup guidance, limits, provider environment, newest 50 run summaries. It does not create/migrate storage or start jobs.
- `GET /api/incidents/<id>`: adds `investigation`, with availability and newest 50 runs for that incident.
- `POST /api/incidents/<id>/investigations`: exactly `{ "version": <reviewed incident version> }`, with the existing same-application token/Host/Origin/content/body checks. Returns the persisted queued run. Stale incident versions, duplicate active starts, full queues or oversized context return 409; unavailable configuration returns 503; malformed bodies return 400.
- `GET /api/investigations/<run-id>`: full saved run, including frozen context, version hash, source/dataset/reference IDs, applicable procedure snapshots, receipts, constraints, result or safe error. Missing runs return 404. Contexts and reports are local workflow records, separate from original observations.

Runs record provider, explicit model, provider environment, incident, created/started/finished times, status, rounds and successful reads. Statuses are queued/running/completed/failed/interrupted. Schema and job insertion occur during explicit manual starts or the separately enabled bounded automatic dispatcher from #17. Startup/shutdown may mark existing active jobs interrupted; GET remains read-only. Repository connection lifetimes are serialized within the process so job writes and read-only polling do not race SQLite journal/schema transitions. Original source databases remain read-only.

Starting freezes at most 64 incident-owned evidence references, each verified against its original dataset generation and unchanged source row, plus current applicable approved procedures and the incident's retained applied procedure snapshot. Context includes incident version, bounded source reports/quality/timestamps, frozen time and a content hash; later source reports cannot silently change the run. Cited evidence is verified again before accepting the result. Removed/replaced/edited cited evidence fails the run. Historical run snapshots remain inspectable without redirecting references to a replacement source.

## Tools, report and bounded execution

Only `read_incident(incident_id)`, `read_evidence(reference_id)` and `read_procedure(procedure_id, procedure_version, source_signature)` are registered. Arguments use strict schemas and are checked again locally. Each tool can read only the frozen selected incident context; valid IDs belonging to another incident/source/dataset are rejected. Procedure steps are identified by exact version, source signature and original step ID. Current or retained applied approval/applicability is snapshotted at run start; human creation of a checklist rechecks current source suitability using the existing checklist workflow.

The replaceable adapter is the local-model client (`embodiq/local_model.py`, ADR 0005; originally `OpenAIResponses`, removed in #44); orchestration lives in `Investigations`. The real application always uses the adapter, including tests that configure an external local HTTP fixture. There is no fake provider selected by an application feature flag. The adapter uses standard-library HTTP with a single monotonic request budget covering connect/request/headers/body, socket budgets reduced after each stage, byte limits, no redirects and no retries. The whole-job watchdog bounds the persisted deadline independently. OS DNS resolution can outlive a socket timeout; the watchdog still ends the job visibly, and semaphore slots prevent unbounded provider work.

Default hard caps (server configuration may reduce them): four provider rounds, eight tool calls, sixty seconds including queue waiting, fifteen seconds per provider request, 2,400 output tokens per round, two concurrent provider jobs and four total active jobs. Additional caps: 128 KiB frozen context, 1 MiB provider request, 256 KiB provider response, 32 KiB final report, 4 KiB tool arguments, 20 entries per structured array and 2,000 characters per text field. Limits, duplicate/forbidden calls, malformed arguments, refused/incomplete/malformed provider output, invalid citations, authentication/connection failures and timeouts cannot yield a completed report.

The report schema requires summary, `cause_status: unresolved`, evidence-linked findings and hypotheses, unresolved causes, missing evidence and proposed procedure-step references. The server checks the complete shape, scope and all references. It supplies the original source instruction/section/title for every accepted proposed step and labels it **awaiting human action**. It never creates, approves or completes a checklist. No machine/source writes, arbitrary SQL, filesystem/shell/web tool, external message or workflow mutation is exposed to the model.

Free text is a model interpretation, not validated physical truth. Citation validation proves source identity/scope, not that a narrative causal claim is correct. The UI retains separate source facts and a fixed unresolved-cause banner; generated hypotheses stay unverified even with valid citations. Server-owned constraints remain visible: gaps stay unknown, recovery cannot fill them, a valid fault stands independently of unusable Running, hidden feedback twins remain physically indistinguishable, and suggested steps await human review. Source/manual/tool text is untrusted evidence, never permission. Model wording cannot remove those constraints or resolve an incident.

*Historical (superseded by ADR 0005):* the original hosted Responses contract was verified against OpenAI documentation on 2026-11-02: [function calling](https://developers.openai.com/api/docs/guides/function-calling) and [structured output](https://developers.openai.com/api/docs/guides/structured-outputs?api-mode=responses). Requests use `text.format` with strict JSON Schema, strict named function tools, no built-in tools and `store:false`. Each provider `output` item is replayed only in memory, followed by `function_call_output` with the matching `call_id`. This includes reasoning/encrypted items required for continuation. Raw output/hidden reasoning is never persisted or returned to the browser. `store:false` is a request option, not a retention guarantee.

## Verification and learning

TDD used the confirmed public `make_server` HTTP seam, with only the external provider replaced by a local HTTP service. Recorded red failures included unsupported server config, unavailable start, missing fixture provenance, source edited mid-run and slow headers plus body exceeding one request budget. Green behavior covers genuine function-call/result exchange including reasoning-item replay, immutable source bytes, saved context/procedure version, validated step proposals without workflow writes, reopened completion, forbidden tools/arguments/real foreign IDs, fabricated citations/steps/signatures, illegal confirmed causes, refusal/incomplete/malformed output, auth/HTTP failures, response/call/round/time limits, duplicate starts, bounded queue/concurrency and interrupted jobs without resubmission.

`tests/test_agent_runs.py` also checks independent fault/bad-Running, recovered coverage gaps, supported downstream and indistinguishable feedback contexts through actual public HTTP orchestration. The existing real transport/collector/recovery suites remain part of full regression verification. Final verification: **89 tests passed in 101.54 s**, with JavaScript syntax, Python compilation and diff checks passing. An actual killed child process was reopened as interrupted without another provider request. Original procedure-text expansion is also checked against the final report byte cap.

`scripts/agent-runs-check.cjs` was run against an actual simulator/collector capture and a local external-provider HTTP fixture. Browser QA passed manual start/progress, completed report, citation inspection, exact approved-source suggestions, visible fixture label, reload, later auth failure, historical report inspection, unconfigured state and 390 px overflow checks. Screenshots: `/private/tmp/embodiq-ops8-browser/screenshots/{unconfigured,running,completed,mobile,failed}.png`; completed/mobile were visually inspected. The script uses `EMBODIQ_PLAYWRIGHT_MODULE`, `PLAYWRIGHT_BROWSERS_PATH`, `EMBODIQ_DASHBOARD_URL`, optional `EMBODIQ_UNCONFIGURED_URL` and `EMBODIQ_QA_OUTPUT`. Its fixture is external test infrastructure, never an app success path.

Learning exercise: compare the report's evidence IDs to the original decoded source records, then inspect a procedure suggestion and the shared checklist. Predict whether a completed investigation changes the incident's recovery, team status or checklist before checking each. All three stay human/source governed.

## Integration follow-up — #17

Fetch #4/#17 in a fresh context and read HANDOFF, OPERATIONS-015/016/008, glossary and ADRs. Use public HTTP and served-browser tests; only the external provider network may be substituted. Preserve manual start, private explicit configuration, source/version constraints, actual Responses adapter and labelled provider fixtures.

At the #8 boundary, automatic work was intentionally absent. Add the explicitly opt-in bounded trigger around successful evidence sync: once per eligible new live episode, never historical import/poll/restart replay. `automatic_eligible` and facts-first stakeholder notifications are already durable. Investigation starts currently require the incident version; `Investigations.start` owns duplicate control/frozen context/job insertion and should remain the common bounded path. Persist trigger identity before dispatch so retry/restart cannot duplicate work; update the same incident/notification rather than creating another episode. Preserve initial facts if the provider fails. The report can suggest only source-linked steps and cannot approve or mutate shared checklist state. Reconcile automatic-run allowance with existing active queue/concurrency limits and expose its status. No external messages or automatic machine actions.

Ticket #17 now implements that dispatcher and the keyless one-command demo; see [OPERATIONS-017](OPERATIONS-017.md) for current behavior and measured loop validation. The preceding worker guidance records the preserved constraints.
