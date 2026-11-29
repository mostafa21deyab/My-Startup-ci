"""One report for both tracks and the early-warning gate measured both ways (#73, spec #62).

Seam 1, the benchmark command, and the scorecard section it scores every physics run with. The final scoring rules
(owner Q14) are checked on hand-built recorded faults with known answers, written through the truth store's data
contract and read back after the run ended, as the benchmark reads them. The replay clock runs at machine speed in
these hand-built runs (compression 1), so every time below is machine hours after the run's start.
"""

from datetime import datetime, timedelta, timezone
import json

from embodiq.benchmark_report import evaluate
from embodiq.scorecard import stop_episode_section
from embodiq.truth import TruthStore, read_run

START = datetime(2026, 1, 1, 6, tzinfo=timezone.utc)


def iso(hours):
    return None if hours is None else (START + timedelta(hours=hours)).isoformat()


def hand_built_run(path, faults, hours=48):
    """A finished run whose recorded faults are `faults`: (id, kind, station, began, ②, ③, repaired, params)."""
    clock = {"now": START}
    with TruthStore(path, clock=lambda: clock["now"].isoformat()) as truth:
        run = truth.start_run({"name": "hand-built", "machine_hours": hours, "simulator": "physics"}, 1, hours * 3600,
                              machine_start=START)
        for fid, kind, station, began, spec, stop, repaired, params in faults:
            truth.record_fault(run, {"id": fid, "kind": kind, "where": f"{station} · part", "began_at": iso(began),
                                     "out_of_spec_at": iso(spec), "stop_at": iso(stop), "repaired_at": iso(repaired),
                                     "params": {"listed": kind in "ABCDE", "sudden": spec is not None and spec == stop,
                                                "not_detectable": False, "would_show": "a test", **params}})
        clock["now"] = START + timedelta(hours=hours)
        truth.end_run(run)
    return read_run(path)


def warning(source, hours, n=[0]):
    n[0] += 1
    return {"id": f"w{n[0]}", "source": source, "subject": "StrokeTime", "started_at": iso(hours),
            "payload": {"declared_at": iso(hours)}, "model": {"id": "method"}}


def measures(section):
    return {m["label"]: m["value"] for m in section["measures"]}


def test_hits_misses_false_warnings_the_early_line_and_not_detectable_follow_the_scoring_rules(tmp_path):
    wear, event = {"starting_age": 1.1}, {"begins_hours": 30}
    truth = hand_built_run(tmp_path / "truth.sqlite", [
        # C1 out of spec at 10 h, stops the pusher at 30 h: a 20 h window.
        ("C1", "C", "pusher", 0, 10, 30, 31, wear),
        # B1 sudden: out of spec at the stop (② = ③), no window any warning could fall in.
        ("B1", "B", "sealer", 0, 12, 12, 13, wear),
        # U1 mis-set at 30 h, out of spec at 32 h, stops the sealer at 36 h; nothing warned inside.
        ("U1", "U1", "sealer", 30, 32, 36, 37, event),
        # A1 past out of spec before the run, never stops it: not a stop, so neither a hit nor a miss.
        ("A1", "A", "pusher", 0, 0, None, None, dict(wear, out_of_spec_before_run=True)),
        # E1 out of spec and shown by nothing: not detectable with these sensors.
        ("E1", "E", "sealer", 0, 5, None, None, dict(wear, not_detectable=True, would_show="off-time test"))])
    shown = [warning("pusher-sim", 5),    # before C1's ②: a false warning, also on the early line
             warning("pusher-sim", 20),   # inside C1's window: the hit, 10 h ahead of the stop
             warning("pusher-sim", 25),   # inside it too; only the first counts
             warning("sealer-sim", 20),   # sealer, in no window and before nothing: false
             warning("pusher-sim", 40)]   # after C1's repair, A1 still out of spec, but no stop follows: false
    section = stop_episode_section(truth, shown, "early_warning")
    found = measures(section)
    assert found["Stops scored (② out of spec → ③ stop)"] == 3
    assert found["Hits"] == 1 and found["Misses"] == 2 and found["Misses · sudden (② = ③, no lead possible)"] == 1
    # Only a stop window takes a warning out of the false ones: A1, out of spec all run with no stop, does not.
    assert found["False early warnings"] == 3
    assert found["False early warnings before ② out of spec (real wear seen early)"] == 1
    assert found["False early warnings while a part was out of spec, no stop following"] == 2
    assert found["Out of spec, no stop in the run"] == 1 and found["Not detectable with these sensors"] == 1
    rows = {r["fault"]: r for r in section["rows"]}
    assert rows["C1"]["result"] == "Hit" and rows["C1"]["lead_hours"] == 10.0 and rows["C1"]["delay_hours"] == 10.0
    # The pusher warning at 20 h lies in A1's out-of-spec time too: the credit is shared, and it says so.
    assert rows["C1"]["shared"] is True and found["Hits another recorded fault's time also holds"] == 1
    assert rows["B1"]["result"].startswith("Miss (sudden") and rows["U1"]["result"] == "Miss"
    assert rows["A1"]["result"] == "Out of spec, no stop in the run"
    assert rows["E1"]["result"] == "Not detectable" and rows["E1"]["would_show"] == "off-time test"
    # Per wear-speed band (② to ③) and per onset type, read from the recorded faults after the run.
    assert rows["C1"]["speed_band"] == "8 to 24 h" and rows["U1"]["speed_band"] == "under 8 h"
    assert rows["B1"]["speed_band"] == "sudden (② = ③)" and rows["C1"]["onset"] == "wear from a starting age"
    assert rows["U1"]["onset"] == "event at a set hour"
    assert section["groups"]["speed_band"] == {"sudden (② = ③)": {"stops": 1, "hits": 0, "misses": 1},
                                               "under 8 h": {"stops": 1, "hits": 0, "misses": 1},
                                               "8 to 24 h": {"stops": 1, "hits": 1, "misses": 0}}
    assert section["groups"]["onset"] == {"wear from a starting age": {"stops": 2, "hits": 1, "misses": 1},
                                          "event at a set hour": {"stops": 1, "hits": 0, "misses": 1}}
    # Review T7: the same answers as structured fields, so the report never parses display text.
    assert {f: r["outcome"] for f, r in rows.items()} == {"C1": "hit", "B1": "miss_sudden", "U1": "miss",
                                                          "A1": "out_of_spec_no_stop", "E1": "not_detectable"}
    assert section["counts"] == {"recorded": 5, "scored": 3, "hits": 1, "misses": 2, "misses_sudden": 1,
                                 "hits_shared": 1, "shown": 5, "false": 3, "false_before_out_of_spec": 1,
                                 "false_while_out_of_spec_no_stop": 2, "out_of_spec_no_stop": 1, "not_detectable": 1}


def test_a_deviation_on_the_shared_air_line_counts_for_a_pneumatic_station_fault(tmp_path):
    truth = hand_built_run(tmp_path / "truth.sqlite", [("C1", "C", "pusher", 0, 10, 30, None, {"starting_age": 1})])
    section = stop_episode_section(truth, [warning("air-line-sim", 12)], "deviation")
    assert measures(section)["Hits"] == 1
    assert measures(stop_episode_section(truth, [warning("air-line-sim", 12)], "early_warning"))["Hits"] == 0


def test_the_scorecard_scores_a_physics_run_s_recorded_faults_by_the_same_rules(tmp_path):
    """P38 (#73): the dashboard's scorecard scores a run that records its faults with ② and ③ (the physics cell)
    by the same final rules as the benchmark, beside its other sections."""
    from embodiq.inferences import InferenceStore
    from embodiq.scorecard import scorecard
    from embodiq.store import Store
    from embodiq.workflow import Workflow
    hand_built_run(tmp_path / "truth.sqlite", [("C1", "C", "pusher", 0, 10, 30, None, {"starting_age": 1.1})])
    Store(tmp_path / "evidence.sqlite").close()
    store = InferenceStore(tmp_path / "inferences.sqlite")
    store.register_model("straight-line-trend", "1", "early_warning", "trend", {})
    with store.transaction():
        store.open("early_warning", ("straight-line-trend", "1"), "pusher-sim", "opc", "StrokeTime", iso(26), 1,
                   {"signal": "StrokeTime"})
    store.close()
    workflow = Workflow(tmp_path / "evidence.sqlite", tmp_path / "workflow.sqlite",
                        inference_path=tmp_path / "inferences.sqlite")
    card = scorecard(tmp_path / "truth.sqlite", workflow, tmp_path / "evidence.sqlite", tmp_path / "inferences.sqlite")
    [section] = [s for s in card["sections"] if s["id"] == "recorded-faults-early-warning"]
    assert measures(section)["Hits"] == 1 and section["rows"][0]["lead_hours"] == 4.0


class NamedCauses:
    """A likely-causes model at its seam (`name(history, source)`): the pusher's evidence is named guide friction
    (a gradual known cause), the sealer's an end sensor (sudden), so the cause table hides the sealer's warnings. It
    keeps every history it was given."""

    version, title = "fake-causes", "fake likely causes"

    def __init__(self):
        self.histories = []

    def name(self, history, source):
        self.histories.append(history)
        letter = "C" if source == "pusher-sim" else "B"
        return {"causes": [{"cause": letter, "station": source.removesuffix("-sim"), "name": f"{source} · {letter}"}],
                "unfamiliar": {"flag": False}}


def test_one_report_measures_both_gates_on_both_tracks_and_decides_on_real_data(tmp_path):
    from test_fair_setup import PHYSICS_STORY, Band, metropt
    story = tmp_path / "story.json"
    story.write_text(json.dumps(PHYSICS_STORY))
    causes = NamedCauses()
    out = tmp_path / "report.json"
    report = evaluate(out, {"metropt-3": metropt(tmp_path / "metropt")}, physics=True,
                      # Its forecast sits 1000 above the last value: today's 0.5 setting warns from the start.
                      forecasters=[Band("high", width=100.0, offset=1000.0)], likely_causes=causes,
                      workdir=tmp_path / "runs",
                      seeds={"fit_seeds": [1, 2], "validation_seeds": [401], "test_story_seeds": [101],
                             "test_healthy_seeds": [201]}, story_scenario=str(story), run_seconds=15)
    assert json.loads(out.read_text())["decision"] == report["decision"]
    assert "No number here is evidence about a real machine or a real factory" in report["note"]
    physics, metro = report["tracks"]["physics"], report["tracks"]["metropt-3"]
    assert physics["label"] == "simulated" and metro["label"] == "real analogue"
    for track in (physics, metro):
        gate = track["gate"]
        # Both gates on both tracks: signal-only (every forecast method at its budget level) and today's.
        assert "straight-line-bootstrap" in gate["signal_only"] and "chronos-high-ctx16" in gate["signal_only"]
        assert gate["cause_table"] == ["cause-table · straight-line trend", "cause-table · Chronos"]
        assert gate["calibration"]["status"] == "not calibrated" and gate["calibration"]["needed_per_band"] == 80
        assert gate["verdict"]
        for row in track["rows"]:
            assert set(row["groups"]) == {"speed_band", "onset"}
    # The physics cell has a likely-causes model at the seam, so the table acts; its effect is measured apart.
    assert physics["gate"]["cause_table_active"] and "table_effect" in physics["gate"]
    assert not metro["gate"]["cause_table_active"] and "nothing to read" in metro["gate"]["cause_table_note"]
    # The likely causes named at each warning read observations only: no recorded fault, part age or scenario name.
    assert causes.histories
    seen = json.dumps(causes.histories)
    assert "C1" not in seen and "starting_age" not in seen and PHYSICS_STORY["name"] not in seen
    rows = {r["method"]: r for r in physics["rows"]}
    assert rows["leak-down-test"]["role"] == "baseline"  # P37: a rule reads the leak-down test
    assert rows["bands"]["label"].startswith("simulated")
    entries = {(e["model"], e["track"]) for e in report["decision"]["entries"]}
    assert {("chronos-high-ctx16", "physics"), ("chronos-high-ctx16", "metropt-3")} <= entries
    assert isinstance(report["decision"]["disagreements"], list) and report["open_owner_decisions"]
    page = out.with_suffix(".html").read_text()
    assert "Decision gate" in page and "Early-warning gate both ways · physics" in page
    assert "Every method beside its baselines · metropt-3" in page


def test_evaluate_seeds_report_writes_the_report_and_its_scorecard_page(tmp_path):
    import subprocess
    import sys
    from test_fair_setup import metropt
    out = tmp_path / "report.json"
    result = subprocess.run([sys.executable, "-m", "embodiq", "evaluate-seeds", "--report", "--dataset", "metropt-3",
                             "--dataset-dir", str(metropt(tmp_path / "data")), "--skip-simulator", "--no-tspulse",
                             "--no-chronos", "--likely-causes-model", str(tmp_path / "none"), "--out", str(out)],
                            capture_output=True, text=True, timeout=300)
    assert result.returncode == 0, result.stderr
    report = json.loads(out.read_text())
    assert set(report["tracks"]) == {"metropt-3"}
    assert report["tracks"]["metropt-3"]["gate"]["cause_table"] == ["cause-table · straight-line trend"]
    assert any("Chronos off" in line for line in report["off"])
    assert "Kept on real data: no learned model" in result.stdout and "Gate (metropt-3, real analogue)" in result.stdout
    page = out.with_suffix(".html").read_text()
    assert page.startswith("<!doctype html>")
    # A file opened on its own carries the concept design inline (#102): no link to the dashboard's assets.
    assert "--panel:" in page and "window.Embodiq" in page and 'src="/' not in page and 'href="/concept' not in page


def dataset_row(method, role, hits, false_rate, matched=True, tuned=True, family="detection"):
    """A fair-setup dataset row with what the decision reads (hits of 10, false positives per healthy h)."""
    return {"method": method, "role": role, "family": family, "runs": "test split", "hits": hits, "episodes": 10,
            "detection_delay": {"median": 5.0}, "false_positives_per_healthy_hour": false_rate,
            "false_positives_counted_as_tuned": {"per_healthy_hour": false_rate},
            "threshold": {"rate_matched": matched and tuned, "tuned": tuned,
                          "rate_note": "not tuned: no score in validation healthy time" if not tuned else None
                          if matched else "rate not matched: validation 1.4 healthy h, budget 0 (40 h for one)"}}


def test_the_decision_does_not_count_an_unmatched_rate_or_an_untuned_method_as_a_verdict():
    # Review S5/T2. A trade-off (more hits, more false positives) is only "not kept" when both rates were matched on
    # validation; a dominated or dominating row stands whatever the rates; a method never tuned decides nothing.
    from embodiq.benchmark_report import decision

    def verdict(rows):
        [entry] = decision({"track": {"label": "real analogue", "rows": rows}})["entries"]
        return entry["kept"], entry.get("undecided")

    base = dataset_row("bands", "baseline", 5, 0.1)
    assert verdict([base, dataset_row("tspulse", "learned", 7, 0.3)]) == (False, None)
    unmatched = dict(base, threshold=dataset_row("x", "baseline", 0, 0, matched=False)["threshold"])
    kept, why = verdict([unmatched, dataset_row("tspulse", "learned", 7, 0.3, matched=False)])
    assert kept is None and "not matched" in why and "budget 0" in why
    assert verdict([unmatched, dataset_row("tspulse", "learned", 7, 0.05, matched=False)]) == (True, None)
    assert verdict([unmatched, dataset_row("tspulse", "learned", 3, 0.3, matched=False)]) == (False, None)
    kept, why = verdict([base, dataset_row("tspulse", "learned", 0, None, tuned=False)])
    assert kept is None and "not tuned" in why
    # A baseline never tuned is left out of the comparison and named, not counted as a 0-hit rival.
    rows = [base, dataset_row("ewma", "baseline", 0, None, tuned=False), dataset_row("tspulse", "learned", 6, 0.1)]
    [entry] = decision({"t": {"label": "real analogue", "rows": rows}})["entries"]
    assert entry["kept"] is True and entry["baselines"] == ["bands"] and entry["not_tuned_baselines"] == ["ewma"]
    # Review T4: no healthy test time means no false-positive rate; it is said, never read as infinitely many.
    kept, why = verdict([base, dataset_row("tspulse", "learned", 9, None)])
    assert kept is None and "no healthy test time" in why


def test_a_dataset_whose_validation_is_too_short_for_one_false_positive_says_its_rate_is_not_matched(tmp_path):
    # UCI fixture: validation holds 0.2 healthy h, so 1 per 40 h rounds to a budget of 0 (P53, review S5).
    from embodiq.fair_setup import evaluate_dataset_fair
    from test_fair_setup import uci
    report = evaluate_dataset_fair("uci-hydraulic", uci(tmp_path / "data"), workdir=tmp_path / "run")
    for row in report["rows"]:
        assert row["threshold"]["rate_matched"] is False and row["threshold"]["tuned"] is True
        assert "40 h" in row["threshold"]["rate_note"]
