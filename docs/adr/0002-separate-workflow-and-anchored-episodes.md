# Keep team workflow separate and anchor episodes to retained reports

Persist app-local incidents, team actions and notifications in a separate SQLite database; only an explicit bounded synchronization action reads retained evidence and advances independent observation/diagnostic cursors. Each dataset attachment has a durable generation and import baseline, and each episode keeps its opening evidence anchor, so refresh, restart, connection retries and changing history windows do not manufacture new work or replay imported history as live alerts.

A usable zero fault code clears a node-scoped fault episode; changing positive codes or reconnecting without clearance remains one episode because neither proves a distinct failure. Coverage retries remain one interval until subscription restoration, and declared simulator rules retain incremental report/timing state across sync pages without filling gaps. Observed recovery is separate from actor-labelled, versioned team resolution.

The evidence format has no intrinsic dataset identifier. Keep provenance and immutable row signatures outside it, require explicit reattachment after detected replacement/change, and verify every scoped citation against its original row before inspection; never redirect a retained reference to a bare ID in another generation. A bounded rotating integrity sweep detects edits to retained rows, while exact citation verification is immediate; this is local provenance protection, not authenticated machine identity or cryptographic origin proof.

## Amendment (owner decision J9, 2026-11-23): the team workflow store holds only human work

The team workflow store holds incidents, team actions, checklists, notifications and technician-confirmed causes, and the bookkeeping that serves them (dataset attachments, evidence references and row fingerprints, the automatic investigation queue of ADR 0003). Nothing a model or code infers from evidence is written there. Evidence packs, incident explanations and follow-up answers live in the inference store (`inferences.sqlite`, `embodiq.inferences`), each row labelled with who wrote it: model-written or template, the local model asked, and the fallback reason. The incident detail reads them from the inference store and shows them beside the team's record.

The reason: technician-confirmed causes are the best record of what really broke. Case memory, and later any training (#64), learns from them. Keeping AI-made text out of the team store means it cannot enter that learning by accident. Case memory reads the team record and confirmed-cause records only.

A workflow file from before this decision still opens. At startup its `evidence_packs`, `written_explanations` and `follow_up_answers` rows move to the paired inference store once, and the old tables are dropped. A repeated start, or a start after a crash between copy and drop, copies nothing twice.

Open, not decided by J9: the automatic investigation queue's run rows (`investigation_runs`, ADR 0003) still keep each run's result summary in the team workflow store. For a fault incident episode that is which path wrote the explanation and its check scores; for other episodes it is the investigator's model-written report. The queue claim must stay in one transaction with the incident version, so these rows were not moved.
