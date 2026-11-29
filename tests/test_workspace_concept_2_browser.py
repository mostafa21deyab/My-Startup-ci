"""The rest of the Workspace in the concept design (#101): agents (model workers and investigations, detection and
automatic investigation), plans, checklists and recorded source events, in both themes and both languages, 44 px
targets and no horizontal scroll at 390 px. Safety steps stand out without red (bold, a thick neutral left border, a
'⚠ Safety' label); errors are neutral with an icon and the word 'Error' (owner, 2026-11-28).

Seams: the public HTTP API, and the served page (scripts/workspace-concept-2-check.cjs). Only the local model runtime
is substituted, by the small fake loopback runtime the agent-run tests use.
"""

import json

from embodiq.baseline import healthy_bands
from embodiq.store import Store
from test_agent_runs import calls, manifest, message, final_report, provider, wait_run
from test_checklists import CONFIG
from test_evidence_browser import playwright, run_check
from test_incidents import application, get, post, report


def catalog_file(tmp_path):
    """The checklist tests' fictional procedure for line-a, its first step a safety step."""
    path = tmp_path / "procedures.json"
    path.write_text(json.dumps({"procedures": [{
        "id": "fictional-conveyor-review", "version": "1", "title": "Fictional conveyor evidence review",
        "status": "approved", "fictional": True,
        "source": {"id": "demo-handbook", "title": "Fictional demo handbook", "section": "Review 1"},
        "applicability": {"source": "line-a", "endpoint": "local", "incident_kinds": ["fault"]},
        "steps": [{"id": "lock-out", "section": "1.0", "safety": True,
                   "instruction": "SAFETY: in this fictional demo, lock out the conveyor before touching it."},
                  {"id": "review-report", "section": "1.1",
                   "instruction": "In this fictional demo, inspect the retained fault report."}]}]}))
    return path


def respond_for(failing):
    """The fake runtime: reads the incident's scope and proposes the safety step, except for the `failing` incident,
    where the runtime fails (HTTP 500)."""
    def respond(body, number):
        context = manifest(body)
        if context["id"] in failing:
            return 500, {"error": {"message": "raw runtime text must never be shown"}}
        if not any(item["role"] == "tool" for item in body["messages"]):
            return 200, calls(("incident", "read_incident", {"incident_id": context["id"]}))
        result = final_report(context)
        procedure = context["procedures"][0]
        result["proposed_steps"] = [{"procedure_id": procedure["id"], "procedure_version": procedure["version"],
                                     "source_signature": procedure["source_signature"], "step_id": "lock-out"}]
        return 200, message(result)
    return respond


def faults(tmp_path):
    """A fault on line-a (its procedure applies) and one on line-b (no procedure)."""
    source = tmp_path / "evidence.sqlite"
    store = Store(source)
    report(store, 7)
    report(store, 9, source="line-b", at="2026-11-02T10:00:05+00:00")
    store.close()
    return source


def test_a_proposed_step_keeps_the_safety_mark_of_its_approved_source_step(tmp_path):
    failing = set()
    with provider(respond_for(failing)) as (config, _):
        with application(faults(tmp_path), tmp_path / "workflow.sqlite", workspace_config=CONFIG,
                         procedure_catalog=catalog_file(tmp_path), investigation_config=config) as url:
            incident = next(i for i in post(url, "/api/incidents/sync", {})["incidents"] if i["source"] == "line-a")
            run = wait_run(url, post(url, f"/api/incidents/{incident['id']}/investigations",
                                     {"version": incident["version"]})["id"])
            assert run["status"] == "completed", run["error"]
            [step] = run["result"]["proposed_steps"]
            assert step["step_id"] == "lock-out" and step["safety"] is True
            assert step["instruction"].startswith("SAFETY: in this fictional demo")


def test_agents_plans_checklists_and_recorded_events_follow_the_concept_design(tmp_path):
    playwright()
    failing = set()
    with provider(respond_for(failing)) as (config, _):
        with application(faults(tmp_path), tmp_path / "workflow.sqlite", workspace_config=CONFIG,
                         procedure_catalog=catalog_file(tmp_path), investigation_config=config,
                         baseline=healthy_bands()) as url:
            synced = post(url, "/api/incidents/sync", {})["incidents"]
            planned = next(i for i in synced if i["source"] == "line-a")
            unplanned = next(i for i in synced if i["source"] == "line-b")
            failing.add(unplanned["id"])
            for item in (planned, unplanned):
                wait_run(url, post(url, f"/api/incidents/{item['id']}/investigations",
                                   {"version": item["version"]})["id"])
            assert get(url, "/api/agents")["model_workers"], "a model worker runs (the healthy baseline)"
            run_check("workspace-concept-2-check.cjs", url, planned["id"], unplanned["id"])
