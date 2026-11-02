# Persistent team incidents — #15

The compact workspace now handles saved team incidents and local stakeholder notifications. Source evidence remains read-only; the app only writes its separate workflow database. No provider, checklist, machine control or external notification delivery is implemented by this ticket.

## Run the local demonstration

Use three terminals from the repository. The sample metadata is explicitly fictional; the configured endpoint must match the collector endpoint exactly.

```sh
uv run python -m embodiq simulate --scenario fault
uv run python -m embodiq collect --db data/conveyor.sqlite
uv run python -m embodiq dashboard --db data/conveyor.sqlite \
  --workflow-db data/conveyor-workflow.sqlite \
  --workspace-config examples/workspace.demo.json --port 18770
```

Choose unused ports and preserve existing processes. The simulator also accepts `--endpoint opc.tcp://127.0.0.1:PORT/embodiq/`; use that same endpoint in collection and your metadata file.

1. Open the dashboard and click **Sync reports**. Existing reports attach as recorded history; they do not create live notifications. Each click processes at most 500 new source records. The UI says when another bounded page remains.
2. Leave collection running and sync during the next fault cycle (the fictional fault is reported at ticks 6–7 of each ten-step cycle). New reports after attachment need a current same-session monitoring heartbeat and six-second freshness to be eligible for live notifications. Sync promptly; a delayed event remains useful recorded history.
3. Open **Notifications**. Both demo stakeholder labels receive a facts-first item with machine/location, shared team and a link to the same incident. Inspect its supporting report to see quality, source/server/receive times and the decoded DataValue.
4. Enter a local actor label, acknowledge, and later resolve with an outcome note. No individual owner is required. Sync the clearing zero report and compare **Observed recovery** with the team's status; neither changes the other.
5. Reload or restart the dashboard with the same workflow file. Incident identity, team state, activity, notification recipients and read state survive. Open the incident in two pages, save on one, then submit an older version on the other to see a visible conflict.
6. Stop/restart collection and sync. The separate coverage incident describes unavailable observations and unknown machine behavior. Restoring a subscription records recovery and retains the earlier unknown gap.

The sidebar's **Recorded source events** and `/evidence` retain the detailed read-only investigation. Agents/Plans/Checklists remain explicit unavailable states for their later tickets.

## Configuration

`--workflow-db` defaults to `<evidence-db>.workflow.sqlite`; it must be a different file from source evidence. `--workspace-config` reads server-side JSON with an `assets` list, matched by exact `source` + `endpoint`. Each asset may supply `name`, `location`, `response_team`, `stakeholders` and `demo`. The example contains two stakeholder recipients and marks its metadata as demo data. There are no default invented physical locations or recipients. Unconfigured sources use their source label and **Local response team**; their location/recipient configuration remains visibly missing.

Metadata is snapshotted when an incident opens, preserving who received that episode's notification. Limits: 100 configured assets, 20 distinct stakeholder labels per asset, bounded display/actor labels. Local labels are not authenticated user accounts.

## Public HTTP contracts

`make_server(path, port=8080, *, workflow_path=None, workspace_config=None)` preserves existing positional callers. No inspection GET initializes workflow storage or creates incidents/jobs.

- `GET /api/incidents`: newest 500 incidents, newest 1000 notifications, active dataset attachment, sync backlog flag, response limits and a per-server `write_token`. The list is bounded; direct incident detail links remain usable independently of the list cap.
- `GET /api/incidents/<id>`: saved facts, source/dataset scope, metadata/team/stakeholders, `version`, `origin` (`recorded`/`live`), durable `automatic_eligible`, recovery/team status, source references and newest 100 actor/time activities.
- `GET /api/references/<id>`: exact verified observation or collection diagnostic with original identity/timestamps/quality. Observation inspection includes decoded DataValue and base64 retained bytes. Missing/replaced/changed original reports return visible unavailable/conflict errors; an old reference never redirects to a replacement's reused integer ID.
- `POST /api/incidents/sync`: JSON `{ "limit": 1..2000, "new_dataset": false }`; defaults to 500. Creates attachment/import baseline on first explicit sync, processes bounded evidence pages, saves source/rule state, incident/recovery records, notification insertion and both cursors in one transaction. `sync.more` signals remaining input. Detected replacement returns 409; the dataset attachment disclosure offers explicit new recorded generation attachment (`new_dataset: true`). Old workflow/history stays saved.
- `POST /api/incidents/<id>/transition`: `{ "version": N, "actor": "label", "status": "open|acknowledged|resolved", "note": "..." }`. Resolution requires a nonempty outcome note; stale versions return 409 with refresh/review guidance.
- `POST /api/notifications/<id>/read`: `{ "version": N, "actor": "label" }`, with persisted `read_at`/`read_by` and stale conflict rejection.

Writes require JSON (at most 16 KiB), the served Host, matching Origin when supplied, and `X-Embodiq-Token` from the same app's GET response. Known fields/types/enums are validated. Workflow requests open their own short SQLite connections/transactions; source readers use `mode=ro`. Existing `/api/evidence`, `/api/workspace`, `/api/observations/<id>` and rejected source POST behavior remain compatible.

## Episode and provenance policies

Fault identity is scoped by dataset generation + source + endpoint + namespace/node. Repeated or changed positive fault codes and subscription changes stay in the same episode until usable zero; unusable zero cannot clear it. Coverage retries retain their first diagnostic boundary until a subscribed record restores coverage. Stopped alone is not a fault. Downstream and settled command/feedback cases remain labelled declared simulator interpretations with unresolved physical cause. Rule reports are retained across bounded pages/restart, reset across gaps/session changes/expired monitoring, and mismatch timing needs an actual collector heartbeat. Positive usable counter-evidence records rule clearance; missing evidence cannot do so.

Existing attachment rows are historical regardless of how fresh their timestamps look. Eligibility additionally requires a post-baseline row, receive/detection time after attachment, a fresh same-session heartbeat and supported collection context. Imported/open history never gets a delayed live-notification fan-out. A notification is inserted once per incident/recipient with the initial supported facts, independently of future model availability. This ticket starts no model or automatic job; #17 will consume persisted eligibility with its own attempt/run limits.

Each typed citation stores generation, source identity, original row ID, immutable content signature and snapshot, including retained DataValue bytes. Path/inode provenance detects normal file replacement; a rotating sweep checks at most 2000 already-consumed row fingerprints per sync. A large dataset can need successive syncs to discover an unrelated in-place edit, but any changed cited row is rejected immediately on inspection. There is no intrinsic source UUID or authenticated machine identity. Explicit reattachment intentionally makes the previous generation's source links unavailable rather than redirecting them.

## Verification and learning exercise

HTTP TDD at the agreed public server seam:

- Initial missing `workflow_path` failed; bounded history import/idempotence/reopen/source-byte preservation passed after implementation.
- Team transition route initially returned 404; actor/version actions, missing-note rejection, stale 409, multiple notifications, read persistence and resolution/recovery independence then passed.
- Declared-rule import initially returned no incidents; one-row sync pages plus reopened downstream/mismatch history passed after incremental state/timing support.
- Notification machine/location assertions initially failed; configured affected-asset context then passed. Scoped inspection also gained verified binary-decoded type/value/timestamps after the typed inspection assertion failed.
- Public checks cover retry/source separation, typed diagnostic inspection, in-place/replaced citations, explicit generations, body/origin/token limits, no GET-created workflow and unchanged source POST rejection.
- A real OPC UA simulator/collector plus test-owned TCP interruption exercises fault notification, coverage notification, restoration, retained uncertainty and reopen through HTTP. No synthetic provider success is involved.

Browser check: `scripts/incidents-check.cjs` against a fresh test-owned live fault simulator/collector dashboard. It verifies two real stakeholder notifications, deep link, decoded inspection, two actor pages with 409 conflict, acknowledgement/resolution, reload, persisted read state, search, keyboard selection, mobile width and no JavaScript errors. Configure `EMBODIQ_PLAYWRIGHT_MODULE`, `PLAYWRIGHT_BROWSERS_PATH`, `EMBODIQ_DASHBOARD_URL` and optionally `EMBODIQ_QA_OUTPUT`. The retained `workspace-check.cjs` checks the detailed recorded view at `view=recorded` against a real downstream capture.

Screenshots from this run: `/private/tmp/embodiq-ops15-qa/notifications.png`, `desktop.png`, `mobile.png` (browser Chromium 156.0.8078.4). Full suite and final recheck results are recorded in HANDOFF.

Learning exercise: add an HTTP test with a positive fault, a bad-quality zero, reconnect, and another positive fault. Before adding a usable zero, predict the number of episodes and notifications. Compare episode boundaries with team resolution: closing follow-up alone cannot manufacture a new source episode.

## Follow-on status

#16 is implemented: see [OPERATIONS-016.md](OPERATIONS-016.md) for the additive catalog/checklist API, configuration, provenance and browser walkthrough. The next fresh worker is #8 (real read-only investigator); use HANDOFF and both operations documents. The following notes describe the original #16 starting seam.

Use the public HTTP seam and keep this workflow/source split. `Workflow.connection(write=True)` owns per-request transactions and existing source references remain generation-scoped. Add versioned approved SOP applicability, snapshotted shared checklists and plan progress; do not author/approve SOPs or require individual claims. Incident IDs and optimistic versions are stable. Activity/notifications already exist; preserve facts-first notifications and durable `automatic_eligible` for later #17. Agent/provider jobs remain absent until #8. See #4/#16 and the glossary/ADRs before choosing the next schema/API additions.

#8 and #17 are now implemented. The source/episode/notification contracts above remain; [OPERATIONS-008](OPERATIONS-008.md) documents real bounded jobs and [OPERATIONS-017](OPERATIONS-017.md) documents explicit server-owned detection, durable automatic allowance, same-alert analysis updates and the one-command keyless walkthrough. The earlier follow-on notes describe the original slice boundaries.
