"""Warning-time likely causes (#85): a separate likely-causes model for warning episodes. Its generated incidents are
snapshots taken when the early warning opens, with features from the evidence up to then only (no feature needs a
timeout). It has the same conformal wrapper and is scored against the same nearest-match rule (nearest centroid) on
held-out generated runs. It is switched on only when its top pick beats the rule and its measured share listed
reaches the configured confidence level. Until then the nearest-match rule from the same model file names the likely
cause at warning time, labelled an inference with the rule's own measured numbers (owner, 2026-11-28).

Tests use the legacy cell (fast) and a set warning level, not a tuned one. Quality is measured and reported, never
asserted: bounds here only catch a broken pipeline."""

import json
import sqlite3
import subprocess
import sys
from urllib.request import urlopen

import pytest

from embodiq.fault_scenarios import load_scenario
from embodiq.truth import TruthStore
from embodiq.likely_causes import CAUSES, history_from_evidence
from embodiq.warning_causes import MODEL_ID, WarningCauses, gate, train
from test_incidents import application, get, post
from test_likely_causes import SwappedLikelyCauses, record
from test_early_warning import slowing
from test_evidence_browser import playwright, run_check
from test_healthy_baseline import wait_for
from test_warning_episodes import PUSHER, detail, opened, served

TINY = 120  # warning snapshots for the test model: under a minute on the legacy cell
LEVELS = {"trend": 0.5}  # the straight line's chance a warning needs (a set level in tests)


@pytest.fixture(scope="module")
def trained(tmp_path_factory):
    out = tmp_path_factory.mktemp("warning-causes")
    return out, train(TINY, seed=3, out=out, simulator="legacy", levels=LEVELS)


def test_training_snapshots_incidents_when_the_warning_opens_and_measures_them_against_the_rule(trained):
    out, card = trained
    assert card["id"] == MODEL_ID and card["simulator"] == "legacy"
    assert "early warning opened" in card["moment"]
    split = card["split"]
    left_out = sum(c["snapshots"] for c in card["not_learnt"].values())
    assert split["by"] == "played run" and split["fit"] + split["calibrate"] + split["test"] + left_out == TINY
    # A sudden known cause (B: the end sensor dies) mostly gives no trend, so no warning before its stop: those
    # stations give no snapshot, and are counted per cause, not hidden.
    assert set(card["causes"]) <= set(CAUSES) and sum(card["counts"].values()) + left_out == TINY
    generated = card["generated"]
    silent = generated["no warning before the stop"]
    assert generated["snapshots"] == TINY and set(silent) == set(CAUSES)
    assert silent["B"] > card["counts"].get("B", 0)
    assert card["hours_before_stop"]["min"] > 0  # every snapshot is taken before the stop
    model, rule = card["measures"], card["cause_baseline"]["measures"]
    assert "nearest" in card["cause_baseline"]["rule"].lower()
    for held in (model, rule):  # the configured level and what it gave, apart; top pick with its interval and N
        assert held["confidence_level"] == 0.9 and held["incidents"] == split["test"]
        for key in ("listed", "listed_ci", "top_pick", "top_pick_ci", "top_pick_count"):
            assert held[key] is not None
    # A broken pipeline only (above a guess among the causes learnt); quality is reported, never asserted.
    assert model["top_pick_count"] >= model["incidents"] / len(card["causes"])
    # Where each one wins, per true cause, and the gate with both numbers either way.
    assert set(card["by_cause"]) == set(card["causes"])
    assert all(row["wins"] in ("model", "rule", "tie", None) for row in card["by_cause"].values())
    assert type(card["gate"]["on"]) is bool and card["gate"]["model"]["top_pick"] == model["top_pick"]
    assert card["gate"]["rule"]["top_pick"] == rule["top_pick"] and card["gate"]["paired"]["p_value"] is not None
    stored = json.loads((out / "model.json").read_text())
    assert stored["measures"] == model and stored["cause_baseline"]["measures"] == rule
    loaded = WarningCauses(out)
    assert loaded.held_out() == model and loaded.held_out_baseline() == rule


def held(top_pick, listed, n=100):
    """Held-out measures as `likely_causes.measure` gives them (95% intervals left out)."""
    return {"incidents": n, "top_pick": top_pick, "top_pick_count": round(top_pick * n / 100), "listed": listed}


def test_the_gate_stays_off_unless_the_model_clearly_beats_the_rule_and_reaches_the_confidence_level(tmp_path):
    # Worked examples on 100 held-out incidents at the configured 90 %, as the dashboard's API says them for a
    # model with those held-out numbers. "Beats" is paired on the same incidents: of the incidents only one of the
    # two picks right, the model's share must be unlikely by chance (one-sided exact sign test, p < 0.05).
    evidence = tmp_path / "evidence.sqlite"
    record(evidence, load_scenario("healthy"), run_seconds=5)

    def status(model):
        with application(evidence, tmp_path / "w.sqlite", inference_path=tmp_path / "i.sqlite",
                         warning_causes=model) as url:
            return get(url, "/api/warning-causes")
    losing = status(FixedWarningCauses(70, 76, model_only=4, rule_only=10))
    assert losing["on"] is False and len(losing["reasons"]) == 1
    assert "70%" in losing["text"] and "76%" in losing["text"] and "nearest-match rule" in losing["text"]
    # 2 points ahead, 6 against 4 discordant: p = P(X >= 6 | 10, 0.5) = 0.377, not a clear margin.
    close = status(FixedWarningCauses(78, 76, model_only=6, rule_only=4))
    assert close["on"] is False and close["paired"]["p_value"] == pytest.approx(0.377, abs=0.001)
    assert "78%" in close["text"] and "76%" in close["text"]
    # 15 points ahead, 20 against 5: p = 68406 / 2^25 = 0.002, but only 88 % listed at the configured 90 %.
    short = status(FixedWarningCauses(91, 76, listed=88, rule_listed=92, model_only=20, rule_only=5))
    assert short["on"] is False and short["paired"]["p_value"] == pytest.approx(0.002, abs=0.0005)
    assert "88%" in short["text"] and "90%" in short["text"]
    clear = status(FixedWarningCauses(91, 76, model_only=20, rule_only=5))
    assert clear["on"] is True and clear["reasons"] == []
    assert clear["model"]["top_pick"] == 91 and clear["rule"]["top_pick"] == 76 and clear["incidents"] == 100


class RuleNaming:
    """The nearest-match rule of a fake model file: always names guide friction at the warning's open."""

    def __init__(self):
        self.asked = []

    def name(self, history, source):
        from embodiq.likely_causes import SOURCES, cause_view
        self.asked.append(max(t for series in history[source].values() for t, _ in series))
        return {"confidence_level": 0.9, "measured": None, "missing_sensors": [], "features": {},
                "causes": [cause_view("C", SOURCES[source], 0.7)]}


class FixedWarningCauses:
    """Another warning-time model behind the small interface, with set held-out numbers (no training). Its gate is
    the shipped rule on those numbers, as the shipped model's is on its own; its nearest-match rule (`rule()`)
    names guide friction."""
    version, title, confidence_level = "w1", "Fixed warning-time likely causes", 0.9

    def __init__(self, model_top_pick, rule_top_pick, listed=92, model_only=20, rule_only=5, rule_listed=None):
        self.numbers = (held(model_top_pick, listed),
                        held(rule_top_pick, listed if rule_listed is None else rule_listed),
                        {"model_only": model_only, "rule_only": rule_only})
        self.simple = RuleNaming()

    def rule(self):
        return self.simple

    def gate(self):
        return gate(*self.numbers[:2], self.confidence_level, self.numbers[2])

    def held_out(self, confidence_level=None):
        return self.numbers[0]

    def params(self):
        return {"measures": self.held_out(), "gate": self.gate()}

    def name(self, history, source):
        raise AssertionError("an off model is never asked")


class NamingWarningCauses(FixedWarningCauses):
    """A passing warning-time model that always names a fitting leak at the warning's open."""

    def __init__(self):
        super().__init__(91, 76)
        self.asked = []

    def name(self, history, source):
        from embodiq.likely_causes import SOURCES, cause_view
        self.asked.append(max(t for series in history[source].values() for t, _ in series))
        return {"confidence_level": 0.9, "measured": None, "missing_sensors": [], "features": {},
                "causes": [cause_view("A", SOURCES[source], 0.8)], "gate": self.gate()}


def test_off_the_live_warning_and_its_episode_name_the_nearest_match_rules_pick_as_an_inference_with_its_numbers(
        tmp_path):
    # Owner decision 2026-11-28: while the warning-time model's gate is off, the nearest-match rule names the likely
    # cause, labelled an inference and the simple rule, with the rule's own measured numbers (top pick 76 %, share
    # listed 94 % on 100 held-out incidents here). The timeout model is never asked at warning time.
    evidence = tmp_path / "evidence.sqlite"
    slowing(evidence, faulted=False)
    model = FixedWarningCauses(70, 76, model_only=4, rule_only=10, rule_listed=94)
    with served(tmp_path, evidence, likely_causes=SwappedLikelyCauses(), warning_causes=model) as url:
        tile = wait_for(lambda: (m := next(m for m in get(url, "/api/live")["machines"] if m["id"] == PUSHER))
                        .get("early_warning") and m, 30)
        [episode] = opened(url)
        shown = detail(url, episode)
    warning = tile["early_warning"]
    assert [c["cause"] for c in warning["likely_causes"]] == ["C"]
    assert warning["cause"].startswith("Likely causes (inference, nearest-match rule, the simple rule, not a "
                                       "confirmed cause): Pusher P1 · guide friction")
    assert "top pick 76%" in warning["cause"] and "share listed 94%" in warning["cause"]
    assert "100 held-out" in warning["cause"] and "70%" not in warning["cause"]
    assert all(t <= 1e-9 for t in model.simple.asked)  # named from the evidence up to the report checked
    named = shown["likely_causes"]
    assert named["label"] == "Warning-time likely causes · inference · nearest-match rule (the simple rule)"
    assert named["named_by"] == "nearest-match-rule" and [c["cause"] for c in named["causes"]] == ["C"]
    assert "top pick 76%" in named["measured_text"] and "share listed 94%" in named["measured_text"]
    assert "p < 0.05" in named["note"]  # the model stays off until it clearly wins
    assert shown["likely_causes_note"] is None and shown["likely_causes_gate"]["on"] is False


def test_the_rules_pick_shows_on_the_live_tile_and_the_warning_episode_in_a_served_browser(tmp_path):
    playwright()
    evidence = tmp_path / "evidence.sqlite"
    slowing(evidence, faulted=False)
    model = FixedWarningCauses(70, 76, model_only=4, rule_only=10, rule_listed=94)
    with served(tmp_path, evidence, warning_causes=model,
                live_areas=[{"name": "Packaging", "lines": [{"name": "Line 1", "machines": [PUSHER]}]}]) as url:
        [episode] = opened(url)
        run_check("warning-rule-check.cjs", url, episode["id"])


def test_without_a_model_file_the_rule_is_unavailable_too_and_the_live_warning_and_episode_say_so(tmp_path):
    evidence = tmp_path / "evidence.sqlite"
    slowing(evidence, faulted=False)
    with served(tmp_path, evidence, warning_causes={"model": tmp_path / "missing"}) as url:
        tile = wait_for(lambda: (m := next(m for m in get(url, "/api/live")["machines"] if m["id"] == PUSHER))
                        .get("early_warning") and m, 30)
        [episode] = opened(url)
        shown = detail(url, episode)
    warning = tile["early_warning"]
    assert warning["likely_causes"] is None
    assert warning["cause"].startswith("No likely cause named at warning time: no warning-time model file is "
                                       "loaded, so the nearest-match rule is unavailable too")
    assert shown["likely_causes"] is None and shown["likely_causes_note"] == warning["cause"]


def test_on_the_live_warning_and_its_episode_name_the_warning_time_causes_as_an_inference_with_numbers(tmp_path):
    evidence = tmp_path / "evidence.sqlite"
    slowing(evidence, faulted=False)
    model = NamingWarningCauses()
    with served(tmp_path, evidence, warning_causes=model) as url:
        tile = wait_for(lambda: (m := next(m for m in get(url, "/api/live")["machines"] if m["id"] == PUSHER))
                        .get("early_warning") and m, 30)
        [episode] = opened(url)
        shown = detail(url, episode)
    warning = tile["early_warning"]
    assert [c["cause"] for c in warning["likely_causes"]] == ["A"]
    assert warning["cause"].startswith("Likely causes (inference, warning-time model, not a confirmed cause): "
                                       "Pusher P1 · fitting leak")
    assert "91%" in warning["cause"] and "76%" in warning["cause"] and "nearest-match rule" in warning["cause"]
    assert all(t <= 1e-9 for t in model.asked)  # named from the evidence up to the report checked, never later
    named = shown["likely_causes"]
    assert named["label"] == "Warning-time likely causes · inference" and named["gate"]["on"] is True
    assert named["named_by"] == "model" and not model.simple.asked  # gate on: the rule is not asked
    assert [c["cause"] for c in named["causes"]] == ["A"] and "91%" in named["measured_text"]


def test_the_api_says_whether_warning_time_likely_causes_are_on_and_why_with_both_numbers(tmp_path):
    evidence = tmp_path / "evidence.sqlite"
    record(evidence, load_scenario("healthy"), run_seconds=5)
    with application(evidence, tmp_path / "w.sqlite", inference_path=tmp_path / "i.sqlite",
                     warning_causes=FixedWarningCauses(70, 76, model_only=4, rule_only=10)) as url:
        losing = get(url, "/api/warning-causes")
    assert losing["on"] is False and losing["model"]["top_pick"] == 70 and losing["rule"]["top_pick"] == 76
    assert "70%" in losing["text"] and "76%" in losing["text"] and "nearest-match rule" in losing["text"]
    assert losing["label"] == "Warning-time likely causes · inference" and losing["model_version"] == "w1"
    assert losing["named_by"] == "nearest-match-rule" and "the nearest-match rule names" in losing["text"]
    with application(evidence, tmp_path / "w.sqlite", inference_path=tmp_path / "i.sqlite",
                     warning_causes=FixedWarningCauses(91, 76)) as url:
        winning = get(url, "/api/warning-causes")
    assert winning["on"] is True and winning["text"].startswith("On:") and winning["named_by"] == "model"
    with application(evidence, tmp_path / "w.sqlite", inference_path=tmp_path / "i.sqlite") as url:
        none = get(url, "/api/warning-causes")
    assert none["on"] is False and "no warning-time likely-causes model" in none["text"]
    assert none["named_by"] is None and "nearest-match rule is unavailable too" in none["text"]
    with application(evidence, tmp_path / "w.sqlite", inference_path=tmp_path / "i.sqlite",
                     warning_causes={"model": tmp_path / "missing"}) as url:
        missing = get(url, "/api/warning-causes")
    assert missing["on"] is False and "train-warning-causes" in missing["text"]


def test_the_scorecard_says_why_warning_time_likely_causes_are_off_with_both_numbers(tmp_path):
    evidence, truth_path = tmp_path / "evidence.sqlite", tmp_path / "truth.sqlite"
    scenario = load_scenario("healthy")
    with TruthStore(truth_path) as truth, application(
            evidence, tmp_path / "w.sqlite", inference_path=tmp_path / "i.sqlite", truth_path=truth_path,
            warning_causes=FixedWarningCauses(70, 76, model_only=4, rule_only=10)) as url:
        run = truth.start_run(scenario, seed=1, run_seconds=5)
        record(evidence, scenario, run_seconds=5)
        truth.end_run(run)
        card = get(url, "/api/scorecard")
        page = urlopen(url + "/scorecard").read().decode()
    [section] = [s for s in card["sections"] if s["id"] == "warning-likely-causes"]
    shown = {m["label"]: m["value"] for m in section["measures"]}
    assert shown["Warning-time model shown"] == "Off"
    assert shown["Likely cause at warning time named by"] == ("Warning-time likely causes · inference · nearest-match "
                                                              "rule (the simple rule)")  # who named it, as the API says
    assert shown["Confidence level (configured)"] == 90 and shown["Held-out share listed (measured)"] == 92
    assert shown["Held-out top pick · model"] == 70 and shown["Held-out top pick · nearest-match rule"] == 76
    assert shown["Held-out incidents (measured)"] == 100
    assert "70%" in section["note"] and "76%" in section["note"]
    assert "the nearest-match rule names" in section["note"]
    assert "Warning-time likely causes" in page and "Likely cause at warning time named by" in page


def first_warning(tmp_path, scenario):
    """Record a scenario as collected and serve it with the early warning (straight line only, the test level):
    (evidence, the source of its first warning episode, the observation that episode is anchored to when the
    warning opened), as the dashboard's API says them."""
    evidence = tmp_path / "evidence.sqlite"
    record(evidence, scenario)
    with application(evidence, tmp_path / "w.sqlite", inference_path=tmp_path / "i.sqlite",
                     early_warning={"forecaster": None, "levels": LEVELS}) as url:
        def episodes():
            listed = post(url, "/api/incidents/sync", {"limit": 2000})
            return listed["warnings"] + [i for i in listed["incidents"] if i.get("warned_by")]
        first = min(wait_for(episodes, 60), key=lambda e: e["recorded_at"])
        shown = get(url, f"/api/{'warnings' if first['kind'] == 'warning' else 'incidents'}/{first['id']}")
    # The warning's own anchor (ADR 0001): the episode's reference, or its warning anchor after a stop took it over.
    warned = [a["reference"] for a in shown.get("anchors") or [] if a["role"] == "warning"]
    return evidence, shown["source"], (warned or shown["references"])[0]["row_id"]


def test_no_report_after_the_warning_opened_and_no_truth_or_timeout_feature_reaches_the_model(tmp_path, trained):
    out, card = trained
    assert not set(card["features"]) & {"timeout_ms", "jump"}  # no feature needs a timeout
    assert set(card["left_out"]) == {"timeout_ms", "jump"}
    stored = (out / "model.json").read_text()
    for leak in ("generated-", '"onset_hours"', '"severity"', '"starting_age"', '"ramp_hours"'):
        assert leak not in stored  # no scenario name or injected fault identity
    scenario = load_scenario("air-leak")
    evidence, source, anchor = first_warning(tmp_path, scenario)
    full = sqlite3.connect(evidence)
    full.row_factory = sqlite3.Row
    later = "FROM observations WHERE source_timestamp > (SELECT source_timestamp FROM observations WHERE id = ?)"
    assert full.execute(f"SELECT count(*) {later}", (anchor,)).fetchone()[0] > 0  # the stop came later
    cut = sqlite3.connect(tmp_path / "cut.sqlite")
    full.backup(cut)
    cut.execute(f"DELETE {later}", (anchor,))  # every report after the warning's machine time
    cut.commit()
    cut.row_factory = sqlite3.Row
    model = WarningCauses(out)
    named = [model.name(history_from_evidence(db, source, anchor), source) for db in (full, cut)]
    assert named[0] == named[1]  # nothing after the warning opened changes the causes named
    assert named[0]["causes"] and named[0]["moment"] == card["moment"]
    # The same for the nearest-match rule from the same file, which names the cause while the gate is off.
    by_rule = [model.rule().name(history_from_evidence(db, source, anchor), source) for db in (full, cut)]
    assert by_rule[0] == by_rule[1] and by_rule[0]["causes"]
    assert [c["cause"] for c in by_rule[0]["causes"]] == named[0]["baseline_causes"]["causes"]
    for leak in (scenario["name"], scenario["title"], '"onset_hours"', '"severity"'):
        assert leak not in json.dumps(named[0])


def test_the_train_command_writes_a_model_and_says_whether_the_gate_is_on(tmp_path):
    result = subprocess.run([sys.executable, "-m", "embodiq", "train-warning-causes", "--simulator", "legacy",
                             "--incidents", "80", "--trend-level", "0.5", "--out", str(tmp_path / "model")],
                            capture_output=True, text=True, timeout=300)
    assert result.returncode == 0, result.stderr
    assert "Gate: On:" in result.stdout or "Gate: Off:" in result.stdout
    card = json.loads((tmp_path / "model" / "model.json").read_text())
    assert card["id"] == MODEL_ID and card["early_warning"]["levels"] == {"trend": 0.5}
