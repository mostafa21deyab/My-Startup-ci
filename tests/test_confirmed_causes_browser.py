"""Served-browser check of recording and correcting a confirmed cause, via scripts/confirmed-causes-check.cjs.

Skipped locally without Playwright; CI sets EMBODIQ_REQUIRE_BROWSER=1 so a missing browser fails there.
"""

from test_confirmed_causes import PUSHER, pusher_incident
from test_evidence_browser import playwright, run_check
from test_incidents import application, post


def test_the_resolution_form_records_known_and_other_causes_and_a_correction_keeps_the_original(tmp_path):
    playwright()
    path, workflow = pusher_incident(tmp_path)
    with application(path, workflow, workspace_config=PUSHER) as url:
        [incident] = post(url, "/api/incidents/sync", {})["incidents"]
        run_check("confirmed-causes-check.cjs", url, incident["id"])
