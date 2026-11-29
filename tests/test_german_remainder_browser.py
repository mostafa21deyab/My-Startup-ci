"""Served-browser check that /evidence, the scorecard and Investigate switch the server's own words with the header's
EN/DE switch, without a manual reload (#104), via scripts/german-server-words-check.cjs.

Skipped locally without Playwright; CI sets EMBODIQ_REQUIRE_BROWSER=1 so a missing browser fails there.
"""

from embodiq.fault_scenarios import load_scenario
from embodiq.store import Store, utc_now
from embodiq.truth import TruthStore
from test_combined_timeline import observe, record
from test_dashboard import dashboard
from test_evidence_browser import playwright, run_check
from test_incidents import application, post, report
from test_investigate import robot_fault_then_conveyor_fault
from test_live_board import Clock
from test_live_browser import AREAS
from test_scorecard import SEALER_LEAK


def test_evidence_scorecard_and_investigate_switch_the_servers_words_without_a_manual_reload(tmp_path, monkeypatch):
    playwright()
    evidence = tmp_path / "evidence.sqlite"
    record(evidence)
    store = Store(evidence)
    observe(store, "FaultCode", 31, "2026-11-05T10:00:20+00:00")
    store.close()
    scored, workflow, truth_path = tmp_path / "scored.sqlite", tmp_path / "workflow.sqlite", tmp_path / "truth.sqlite"
    scenario = load_scenario("air-leak")
    with application(scored, workflow, truth_path=truth_path) as card:
        with TruthStore(truth_path) as truth:
            run = truth.start_run(scenario, seed=46, run_seconds=60)
            truth.fault_began(run, scenario["faults"][0], machine_hours=10.0)
            store = Store(scored)
            report(store, 0, source="pusher-sim", at=utc_now())
            report(store, 104, source="pusher-sim", at=utc_now())
            truth.fault_began(run, SEALER_LEAK, machine_hours=30.0)
            store.close()
            post(card, "/api/incidents/sync", {})
            truth.end_run(run)
        close = tmp_path / "close.sqlite"
        robot_fault_then_conveyor_fault(close, Clock(monkeypatch, "2026-11-05T10:00:00+00:00"))
        with dashboard(evidence) as recorded, dashboard(close, live_areas=AREAS) as investigated:
            run_check("german-server-words-check.cjs", recorded, card, investigated)
