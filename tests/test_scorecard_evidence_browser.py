"""Served-browser checks of the scorecard and the /evidence page in the concept design (#102), via
scripts/scorecard-check.cjs and scripts/evidence-concept-check.cjs (Chromium, desktop and 390 px, both themes).

Skipped locally without Playwright; CI sets EMBODIQ_REQUIRE_BROWSER=1 so a missing browser fails there.
"""

from embodiq.fault_scenarios import load_scenario
from embodiq.store import Store, utc_now
from embodiq.truth import TruthStore
from test_combined_timeline import observe, record
from test_dashboard import dashboard
from test_evidence_browser import playwright, run_check
from test_incidents import application, post, report
from test_scorecard import SEALER_LEAK


def test_the_scorecard_in_the_concept_design_switches_theme_and_language_in_a_served_browser(tmp_path):
    """The shared header (theme and EN/DE switches), the concept tokens in both themes, the page's own words in
    English and German, and the same sections as before."""
    playwright()
    evidence, workflow, truth_path = tmp_path / "evidence.sqlite", tmp_path / "workflow.sqlite", tmp_path / "truth.sqlite"
    scenario = load_scenario("air-leak")
    with application(evidence, workflow, truth_path=truth_path) as url:
        with TruthStore(truth_path) as truth:
            run = truth.start_run(scenario, seed=46, run_seconds=60)
            truth.fault_began(run, scenario["faults"][0], machine_hours=10.0)
            store = Store(evidence)
            report(store, 0, source="pusher-sim", at=utc_now())
            report(store, 104, source="pusher-sim", at=utc_now())
            truth.fault_began(run, SEALER_LEAK, machine_hours=30.0)  # never shown: a Missed row
            store.close()
            post(url, "/api/incidents/sync", {})
            truth.end_run(run)
        run_check("scorecard-check.cjs", url)


def test_the_evidence_page_in_the_concept_design_switches_theme_and_language_in_a_served_browser(tmp_path):
    """The shared header, the concept tokens in both themes, the page's own words in English and German (static
    and drawn by its script), and its panels as before."""
    playwright()
    path = tmp_path / "evidence.sqlite"
    record(path)
    store = Store(path)
    observe(store, "FaultCode", 31, "2026-11-05T10:00:20+00:00")  # a reported fault: red on the timeline
    store.close()
    with dashboard(path) as url:
        run_check("evidence-concept-check.cjs", url)
