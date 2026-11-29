"""Served-browser check of the early warning (#57) on the Live tile, the overview asset card and the incident
episode (Chromium, desktop and 390 px), via scripts/early-warning-check.cjs. Uses the fake forecaster.

Skipped locally without Playwright; CI sets EMBODIQ_REQUIRE_BROWSER=1 so a missing browser fails there.
"""

from embodiq.inferences import read_inferences
from test_early_warning import TEST_LEVELS, FakeForecaster, slowing
from test_evidence_browser import playwright, run_check
from test_healthy_baseline import wait_for
from test_incidents import application, post

AREAS = [{"name": "Packaging", "lines": [{"name": "Line 1", "machines": ["pusher-sim"]}]}]


def test_the_early_warning_shows_on_the_tile_the_overview_and_the_incident_as_an_inference(tmp_path):
    playwright()
    slowing(tmp_path / "slowing.sqlite", faulted=False)
    slowing(tmp_path / "faulted.sqlite")
    options = {"early_warning": {"forecaster": FakeForecaster(), "levels": TEST_LEVELS}, "live_areas": AREAS}
    with application(tmp_path / "slowing.sqlite", tmp_path / "slowing-workflow.sqlite",
                     inference_path=tmp_path / "slowing-inferences.sqlite", **options) as slowing_url, \
            application(tmp_path / "faulted.sqlite", tmp_path / "faulted-workflow.sqlite",
                        inference_path=tmp_path / "faulted-inferences.sqlite", **options) as faulted_url:
        wait_for(lambda: read_inferences(tmp_path / "slowing-inferences.sqlite", kind="early_warning"))
        faulted = tmp_path / "faulted-inferences.sqlite"
        wait_for(lambda: len(read_inferences(faulted, kind="early_warning")) == 2 and all(
            w["ended_at"] for w in read_inferences(faulted, kind="early_warning")))
        [incident] = post(faulted_url, "/api/incidents/sync", {"limit": 200})["incidents"]
        # The warning opened a warning episode (#75); the tile links to it.
        [episode] = wait_for(lambda: post(slowing_url, "/api/incidents/sync", {"limit": 200})["warnings"])
        run_check("early-warning-check.cjs", slowing_url, faulted_url, incident["id"], episode["id"])
