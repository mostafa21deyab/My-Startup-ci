"""Served-browser check of the TSPulse health score on the Live tile and in the incident episode, beside the band
verdict (Chromium, desktop and 390 px), via scripts/tspulse-health-check.cjs. Uses the fake scorer.

Skipped locally without Playwright; CI sets EMBODIQ_REQUIRE_BROWSER=1 so a missing browser fails there.
"""

from embodiq.inferences import read_inferences
from test_evidence_browser import playwright, run_check
from test_healthy_baseline import wait_for
from test_incidents import application, post
from test_tspulse import BANDS, HEALTH, Cell

AREAS = [{"name": "Packaging", "lines": [{"name": "Line 1", "machines": ["pusher-sim"]}]}]


def test_the_health_score_shows_beside_the_band_verdict_on_the_tile_and_in_the_incident(tmp_path):
    playwright()
    calm, slowed = Cell(tmp_path / "calm.sqlite"), Cell(tmp_path / "slowed.sqlite")
    for index in range(20):
        calm.healthy(index)
        slowed.healthy(index)
    calm.healthy(20)
    for _ in range(4):
        slowed.slow()
    slowed.sample(Running=False, FaultCode=104)
    for cell in (calm, slowed):
        cell.close()
    options = {"baseline": BANDS, "health": HEALTH, "live_areas": AREAS}
    with application(tmp_path / "calm.sqlite", tmp_path / "calm-workflow.sqlite",
                     inference_path=tmp_path / "calm-inferences.sqlite", **options) as calm_url, \
            application(tmp_path / "slowed.sqlite", tmp_path / "slowed-workflow.sqlite",
                        inference_path=tmp_path / "slowed-inferences.sqlite", **options) as slowed_url:
        wait_for(lambda: read_inferences(tmp_path / "calm-inferences.sqlite", kind="health_score"))
        for model in ("tspulse", "healthy-bands"):
            wait_for(lambda: read_inferences(tmp_path / "slowed-inferences.sqlite", kind="deviation",
                                             model_id=model))
        [incident] = post(slowed_url, "/api/incidents/sync", {"limit": 200})["incidents"]
        run_check("tspulse-health-check.cjs", calm_url, slowed_url, incident["id"])
