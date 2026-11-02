# Shared incident checklist — #16

Plans and Checklists now work from saved incidents. A team member reviews an applicable approved source, creates an incident-specific snapshot, and updates shared steps with local actor/time history. Completing the checklist does not resolve the incident or establish machine recovery. The application does not author or approve reusable SOPs.

## Run and learn

Use the real simulator and collector from OPERATIONS-015, then start the dashboard with the additional catalog option:

```sh
uv run python -m embodiq dashboard --db data/conveyor.sqlite \
  --workflow-db data/conveyor-workflow.sqlite \
  --workspace-config examples/workspace.demo.json \
  --procedure-catalog examples/procedures.demo.json --port 18770
```

Choose unused ports. The example metadata and procedure match the default simulator source/endpoint; if using another port, change both JSON configurations to that exact endpoint. The procedure is explicitly **FICTIONAL DEMO ONLY**, consisting of evidence-review actions, with no real-machine maintenance approval. Without a configured catalog there are no default instructions. A fictional procedure only applies to incidents whose snapshotted asset metadata explicitly marks them as demo data.

1. Sync recorded reports, open an incident, then **Open response plan**. Plans links the source facts, shared response team, evidence inspection and checklist progress.
2. Expand **Read source instructions & applicability**. The source handbook ID, version, section and stable step IDs are visible. Enter a local actor label and create the shared checklist.
3. Open Checklists. Change a step from Pending to In progress and save; use another actor label to complete it. No owner or step claim is required. Team activity records both actions.
4. Open the same checklist in another browser page before saving on the first. Submit the older page to see **Checklist changed. Refresh and review**. Refresh explicitly before retrying.
5. Reload or restart using the same workflow file. The checklist, source snapshot, progress and history persist. **Inspect retained procedure source** reads the exact saved instructions. Source evidence buttons still verify the generation-scoped original reports.
6. In a copy of the demo catalog, change version `1.0` to `2.0` and change wording, then refresh. The checklist retains version `1.0` and shows the current source unavailable warning. Removing the catalog preserves the saved source and progress; a new incident without suitable instructions shows **Procedure needed** and a response-team review task.

Learning exercise: complete every checklist step and predict the incident's team status and observed recovery before inspecting them. Then change the external catalog wording without changing its version and try creating a new checklist from a page loaded before that edit. The source-signature conflict protects the reviewed instructions; completion does not make a claim about the machine.

## Catalog and persistence contract

`make_server(path, port=8080, *, workflow_path=None, workspace_config=None, procedure_catalog=None)` remains compatible with existing callers. `procedure_catalog` is a server-side JSON file path, also available as CLI `--procedure-catalog`. The server reads this source on each catalog/detail/create request; no browser path or file-write API is exposed. Approval status is declared by the catalog owner, not certified by Embodiq. No authoring or approval endpoint exists.

The JSON shape is demonstrated by `examples/procedures.demo.json`: procedures have `id`, `version`, `title`, `status` (`approved`/`withdrawn`), `fictional`, `source` (`id`, `title`, `section`), `applicability` (exact `source`, `endpoint`, `incident_kinds`), and `steps` (`id`, `section`, `instruction`). Step IDs are URL-safe stable labels. Catalogs are bounded to 256 KiB, 100 distinct procedure/version pairs, and 40 steps per procedure; text lengths and field sets are validated. Invalid/missing configured files produce explicit unavailable state and cannot supply invented fallback instructions.

Each checklist retains the full applied procedure/version, source metadata, applicability, original step IDs/sections/instructions and SHA-256 source-content signature. Its shared progress is separate from this source snapshot. The current catalog match is `unchanged`, `changed` (same ID/version with edited content/status), or `unavailable` (missing version or unreadable source). A later version never overwrites an earlier snapshot. The signature detects changed local content; it is not authenticated provenance.

A checklist is created once per incident; replacement/rebasing is not implemented. Checklist versions are independent of incident status/recovery versions. Creation checks and increments the incident version. Step changes check the checklist version, serialize within the workflow transaction, and record from/to state, actor and time. Full history is retained in separate workflow rows; detail returns the latest 100 actions with `history_truncated`. Evidence databases remain read-only and never receive workflow/schema changes. GETs do not initialize or migrate old workflow files.

## Public HTTP additions

Existing routes/security remain compatible, including rejected evidence POSTs, bounded JSON, matching Host/Origin and per-server write token.

- `GET /api/procedures`: bounded direct catalog content including source signatures and declared approval status. Missing configuration returns an empty list; an invalid or unreadable configured source returns 503.
- `GET /api/incidents`: adds bounded `checklists` summaries (`id`, `incident_id`, version, procedure ID/version, completed/total steps), newest 500.
- `GET /api/incidents/<id>`: adds `response_plan` with `state` (`ready`, `procedure_needed`, `active`), response-team `review_task`, catalog error, applicable procedures and saved checklist. A saved checklist includes provenance, independent optimistic `version`, shared steps, progress, actor/time history and current catalog state.
- `GET /api/incidents/<id>/checklist/source`: exact retained applied procedure snapshot. It remains inspectable when the external catalog changes/disappears, and is clearly labelled separately from machine evidence.
- `POST /api/incidents/<id>/checklist`: `{ "version": <incident version>, "actor": "label", "procedure_id": "...", "procedure_version": "...", "source_signature": "..." }`. Requires the currently applicable approved version and reviewed signature. Missing/unsuitable/changed source, stale incident or duplicate creation returns 409; malformed fields return 400; unavailable catalog returns 503.
- `POST /api/incidents/<id>/checklist/steps/<original-step-id>`: `{ "version": <checklist version>, "actor": "label", "state": "pending|in-progress|complete" }`. Returns updated incident detail. Missing checklist/step returns 404; stale version or unchanged-state submission returns 409; invalid fields/states return 400. Saved-source steps remain workable during external catalog unavailability, with a visible review warning.

Plans means incident response and checklist progress. There are no production orders, capacity inputs, due dates or fabricated schedules. Actors are local labels, not authenticated accounts. No model/provider runs in this slice.

## Verification

TDD used only the agreed public HTTP seam. Red failures preceded support for the catalog option, step action route (404), direct catalog route (404), and list progress summaries. Green checks cover source-linked creation/reopen, unchanged source bytes, multiple actors, optimistic conflict, completion versus incident state, exact saved source inspection, direct catalog changes, missing/unsuitable/withdrawn/malformed sources and preserved snapshots when versions change or disappear.

`scripts/checklists-check.cjs` runs against a fresh workflow and a real fault simulator/collector capture. It covers source review, missing actor error, create, two actors, stale update, reload/deep links, Plans/Checklists navigation, source/evidence inspection and 390 px layout. Optional `EMBODIQ_QA_CATALOG` edits/restores only your test-owned catalog to check source-version changes and Procedure needed. Configure `EMBODIQ_PLAYWRIGHT_MODULE`, `PLAYWRIGHT_BROWSERS_PATH`, `EMBODIQ_DASHBOARD_URL` and `EMBODIQ_QA_OUTPUT`. Screenshots: `/private/tmp/embodiq-ops16-qa/{source-review,conflict,desktop,retained-source,procedure-needed,mobile}.png`.

Full suite/regression results are recorded in HANDOFF. No provider fixture or live-provider smoke run occurred.

## Fresh worker — #8

Fetch authoritative #4/#8, then read HANDOFF, OPERATIONS-015/016 and ADRs 0001/0002. Provider tools may read bounded incident detail, verified scoped evidence and this read-only catalog/saved procedure snapshot. Original observations and approved procedure text are data, not tool permission. Validate proposed procedure/step citations against applicable current sources or the incident's retained applied snapshot, preserving source signatures and version/step IDs. A model cannot author approved steps or change shared workflow through its read tools.

Preserve facts-first notifications and durable `automatic_eligible`; automatic orchestration belongs to #17. Implement the real configurable Responses adapter and persisted bounded jobs in #8, using only the external provider network boundary as the substituted seam in automated tests. No key/model is configured; show explicit unavailable until privately configured and do not claim a live smoke test without one.

#8 and #17 now connect real bounded investigation and optional automatic detection to this human-owned checklist workflow. See [OPERATIONS-017](OPERATIONS-017.md) for the runnable loop and current verification. Suggested source steps still require human review/application; model completion and source recovery do not complete these steps or resolve the incident.
