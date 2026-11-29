"""The Workspace in the concept design (#100), in the served page: the shared header (EN/DE, theme), the concept
tokens in both themes, the colour rule (amber only for warnings, red only for faults, blue for model output), German
words throughout with DE, 44 px targets and no horizontal scroll at 390 px. Run on one record twice: an open warning
episode, then the incident episode it became when the station stopped (ADR 0008).

Served-browser seam (scripts/workspace-concept-check.cjs), with the fake forecaster and the fake local model, as the
warning-episode browser tests do.
"""

from embodiq.packaging_demo import areas
from test_evidence_browser import playwright, run_check
from test_healthy_baseline import wait_for
from test_stop_takeover import incident, incidents, stop
from test_warning_episodes import Writer, detail, opened, rising, served


def test_the_workspace_views_follow_the_concept_design_in_both_themes_and_languages(tmp_path):
    playwright()
    evidence = tmp_path / "evidence.sqlite"
    rising(evidence)
    with served(tmp_path, evidence, provider=Writer(), live_areas=areas()) as url:
        [episode] = opened(url)
        wait_for(lambda: detail(url, episode)["evidence_pack"], 30)
        run_check("workspace-concept-check.cjs", url, "warning", episode["id"])
        stop(evidence)
        wait_for(lambda: [i for i in incidents(url) if i["id"] == episode["id"]], 30)
        wait_for(lambda: incident(url, episode["id"])["evidence_pack"], 30)
        run_check("workspace-concept-check.cjs", url, "incident", episode["id"])
