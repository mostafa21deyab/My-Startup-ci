"""The Live board's Signals panel and its read-only chart feed (#90, spec #83).

`/api/live/signals?machine=<id>` gives, for one machine over the Live window, each banded signal's recorded values
(change-only reports: a value holds until the next one; a recorded gap ends a run, so no line bridges it), the
healthy band per line speed over the window, the fault limit where one is defined (StrokeTime 1000 ms, fault 104),
the unit, the latest value, and whether it deviates now (a healthy-baseline deviation that still holds, an
inference). Deviating signals come first. A machine with no banded signal lists its latest values instead.

Tested at the public dashboard HTTP boundary and in the served Live page (headless Chromium).
"""

from datetime import datetime, timedelta, timezone
import json
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from asyncua import ua
import pytest

from embodiq import store as storage
from embodiq.baseline import healthy_bands
from embodiq.packaging import NAMESPACE
from embodiq.packaging_demo import areas
from embodiq.robot_store import RobotStore
from test_combined_timeline import robot_report
from test_evidence_browser import playwright, run_check
from test_german_everywhere import english_words
from test_healthy_baseline import Station, wait_for
from test_incidents import application, get

BANDS = healthy_bands()


def band(source, signal, speed):
    """The fitted healthy band (`embodiq.baseline`) the feed must show: low, median and high."""
    found = next(b for b in BANDS["bands"] if (b["source"], b["signal"], b["line_speed"]) == (source, signal, speed))
    return {key: found[key] for key in ("low", "median", "high")}


def signals(url, machine="pusher-sim", **query):
    route = f"/api/live/signals?machine={machine}" + "".join(f"&{key}={value}" for key, value in query.items())
    return get(url, route)


def chart(feed, signal):
    return next(item for item in feed["signals"] if item["signal"] == signal)


def test_a_banded_signal_has_its_values_its_band_per_line_speed_its_limit_and_its_latest_value(tmp_path):
    evidence = tmp_path / "evidence.sqlite"
    pusher = Station(evidence)
    pusher.report("Running", True)
    pusher.report("FaultCode", 0)
    pusher.report("LineSpeed", 30.0)
    first = pusher.strokes(450, 452)
    speed_change = pusher.report("LineSpeed", 20.0)
    later = pusher.strokes(421, 419)
    pusher.close()
    with application(evidence, tmp_path / "workflow.sqlite", baseline=BANDS,
                     inference_path=tmp_path / "inferences.sqlite") as url:
        feed = signals(url)

    assert feed["machine"]["id"] == "pusher-sim"
    stroke = chart(feed, "StrokeTime")
    assert stroke["unit"] == "ms"
    # Every recorded value, in receive order, as one run: nothing is between them.
    [run] = stroke["runs"]
    assert run["points"] == [[first[0], 450.0], [first[1], 452.0], [later[0], 421.0], [later[1], 419.0]]
    # The band follows the line speed: the 30 packs/min band until the speed changed, then the 20 packs/min one.
    assert [(b["line_speed"], b["end"]) for b in stroke["bands"]][:1] == [(30.0, speed_change)]
    assert {k: stroke["bands"][0][k] for k in ("low", "median", "high")} == band("pusher-sim", "StrokeTime", 30.0)
    assert stroke["bands"][1]["start"] == speed_change and stroke["bands"][1]["line_speed"] == 20.0
    assert {k: stroke["bands"][1][k] for k in ("low", "median", "high")} == band("pusher-sim", "StrokeTime", 20.0)
    assert stroke["bands"][1]["end"] == feed["window"]["end"]
    # The PLC's fault limit for a stroke (fault 104, transfer timeout) and the latest value.
    assert stroke["limit"]["value"] == 1000.0 and stroke["limit"]["unit"] == "ms"
    assert stroke["latest"]["value"] == 419.0 and stroke["latest"]["at"] == later[1]
    assert stroke["latest"]["text"] == "419 ms"
    assert stroke["deviating"] is False
    # InletPressure is banded too, with no reports yet: listed, with its band and no values.
    inlet = chart(feed, "InletPressure")
    assert inlet["runs"] == [] and inlet["latest"] is None and inlet["limit"] is None


def test_a_deviating_signal_comes_first_with_its_deviation_labelled_an_inference(tmp_path):
    evidence, inferences = tmp_path / "evidence.sqlite", tmp_path / "inferences.sqlite"
    pusher = Station(evidence)
    pusher.report("Running", True)
    pusher.report("FaultCode", 0)
    pusher.report("LineSpeed", 20.0)
    pusher.report("InletPressure", 6.05)
    pusher.strokes(520, 521, 522, 523)  # far above the 20 packs/min band: a deviation once it persists
    with application(evidence, tmp_path / "workflow.sqlite", baseline=BANDS, inference_path=inferences) as url:
        feed = wait_for(lambda: (f := signals(url))["signals"][0]["deviating"] and f)
        german = signals(url, lang="de")
    pusher.close()

    # The baseline lists InletPressure before StrokeTime; the deviating one moves first.
    assert [b["signal"] for b in BANDS["bands"] if b["source"] == "pusher-sim"][0] == "InletPressure"
    assert [c["signal"] for c in feed["signals"]] == ["StrokeTime", "InletPressure"]
    stroke = chart(feed, "StrokeTime")
    assert stroke["deviation"]["direction"] == "above" and stroke["deviation"]["short_label"].startswith("StrokeTime")
    assert stroke["deviation"]["inference"] == "Healthy baseline · median ± 3·MAD bands"
    assert stroke["state_label"] == "deviating"
    assert stroke["latest"]["state"] == "outside" and stroke["latest"]["text"] == "523 ms"
    assert stroke["band"]["short_label"] == "healthy band 401.6–438 ms"
    # The band is shown whether the signal deviates or not.
    inlet = chart(feed, "InletPressure")
    assert inlet["deviating"] is False and inlet["deviation"] is None and inlet["bands"]
    assert inlet["latest"]["state"] == "inside" and inlet["latest"]["text"] == "6.05 bar"
    # German: the same chart, every text worded.
    de = chart(german, "StrokeTime")
    assert de["state_label"] == "weicht ab" and de["deviation"]["short_label"] != stroke["deviation"]["short_label"]
    assert de["band"]["short_label"] == "Normalband 401,6–438 ms" and de["limit"]["short_label"] == "Störgrenze 1000 ms"
    assert chart(german, "InletPressure")["latest"]["text"] == "6,05 bar"
    assert german["untranslated"] == []
    for item in german["signals"]:
        worded = [(item["band"], ("label", "short_label")), (item["limit"], ("label", "short_label", "view_label")),
                  (item["deviation"], ("label", "short_label", "inference")), (item["latest"], ("state_label",))]
        texts = [item["state_label"] or ""] + [part[key] for part, keys in worded if part for key in keys]
        assert not english_words(" ".join(texts)), item
    assert not english_words(german["note"])


def test_a_recorded_gap_or_an_unusable_report_ends_a_run_so_no_line_bridges_it(tmp_path, monkeypatch):
    evidence = tmp_path / "evidence.sqlite"
    pusher = Station(evidence)
    pusher.report("Running", True)
    pusher.report("FaultCode", 0)
    pusher.report("LineSpeed", 20.0)
    before = pusher.strokes(420, 421)
    # The connection to the pusher is lost for 5 s, then subscribed again: a machine-side gap (Silent).
    lost, back = (pusher.at + timedelta(seconds=s) for s in (0.1, 5))
    for at, kind in ((lost, "coverage_interrupted"), (back, "subscribed")):
        with monkeypatch.context() as clock:
            clock.setattr(storage, "utc_now", lambda: at.isoformat())
            pusher.store.diagnostic(pusher.source, pusher.endpoint, kind, "Connection lost", "opc-session")
    pusher.at = back
    after = pusher.strokes(422)
    pusher.at += timedelta(seconds=0.25)
    unusable = pusher.at.isoformat()
    pusher.store.observe(pusher.source, pusher.endpoint, NAMESPACE.format(station="pusher"), "StrokeTime", "StrokeTime",
                         ua.DataValue(ua.Variant(None), StatusCode=ua.StatusCode(ua.StatusCodes.BadSensorFailure)),
                         unusable, session_id="opc-session")
    last = pusher.strokes(423)
    pusher.close()
    with application(evidence, tmp_path / "workflow.sqlite", baseline=BANDS,
                     inference_path=tmp_path / "inferences.sqlite") as url:
        feed = signals(url)
        german = signals(url, lang="de")

    [gap] = feed["gaps"]
    assert (gap["start"], gap["end"], gap["side"]) == (lost.isoformat(), back.isoformat(), "machine")
    assert gap["label"].startswith("Silent · connection lost")
    assert german["gaps"][0]["label"].startswith("Stumm · Verbindung verloren")
    # Three runs: up to the gap, from it to the unusable report, and after it. Each value holds until its run ends.
    runs = chart(feed, "StrokeTime")["runs"]
    assert [r["points"] for r in runs] == [[[before[0], 420.0], [before[1], 421.0]], [[after[0], 422.0]],
                                           [[last[0], 423.0]]]
    assert [r["until"] for r in runs] == [lost.isoformat(), unusable, feed["window"]["end"]]
    assert feed["reports"] == "change-only" and "holds until the next report" in feed["note"]


def test_the_axis_keeps_the_band_and_every_value_in_view_and_the_limit_only_when_near(tmp_path):
    evidence = tmp_path / "evidence.sqlite"
    pusher, sealer = Station(evidence), Station(evidence, "sealer")
    for station in (pusher, sealer):
        station.report("LineSpeed", 20.0)
    pusher.strokes(420, 380)  # healthy and a little fast: the 1000 ms limit is far away
    sealer.strokes(340, 900)  # near the limit
    pusher.close()
    sealer.close()
    with application(evidence, tmp_path / "workflow.sqlite", baseline=BANDS,
                     inference_path=tmp_path / "inferences.sqlite") as url:
        far, near = chart(signals(url), "StrokeTime"), chart(signals(url, "sealer-sim"), "StrokeTime")

    pusher_band = band("pusher-sim", "StrokeTime", 20.0)
    assert far["axis"]["low"] < 380 and far["axis"]["high"] > pusher_band["high"]
    assert far["axis"]["high"] < 1000 and far["axis"]["limit_in_view"] is False
    # 401.6–438 ms takes a fair share of the axis, not a thin line under a limit far above it.
    assert (pusher_band["high"] - pusher_band["low"]) / (far["axis"]["high"] - far["axis"]["low"]) > 0.4
    assert near["axis"]["low"] < band("sealer-sim", "StrokeTime", 20.0)["low"] and near["axis"]["high"] > 1000
    assert near["axis"]["limit_in_view"] is True
    # The chart says where the limit is when it is not drawn.
    assert far["limit"]["view_label"] == "fault limit 1000 ms, above the chart"
    assert near["limit"]["view_label"] == "fault limit 1000 ms"


def test_a_machine_without_banded_signals_lists_its_latest_values(tmp_path):
    evidence = tmp_path / "evidence.sqlite"
    infeed, pusher = Station(evidence, "infeed"), Station(evidence)
    infeed.report("Running", True)
    infeed.report("LineSpeed", 25.0)
    infeed.report("LineSpeed", 20.0)
    at = infeed.report("CycleCount", 41)
    pusher.report("LineSpeed", 20.0)
    pusher.strokes(420.5)
    infeed.close()
    pusher.close()
    robot, now = RobotStore(evidence), datetime.now(timezone.utc)
    robot_report(robot, (now - timedelta(seconds=20)).isoformat(), "picking", 0)
    robot_report(robot, (now - timedelta(seconds=10)).isoformat(), "idle", 7, historical=True)  # a late past claim
    robot.close()
    with application(evidence, tmp_path / "workflow.sqlite", baseline=BANDS,
                     inference_path=tmp_path / "inferences.sqlite") as url:
        feed = signals(url, "infeed-sim")
        german = signals(url, "infeed-sim", lang="de")
        palletizer = signals(url, "robot-sim")
    with application(evidence, tmp_path / "workflow.sqlite", inference_path=tmp_path / "inferences.sqlite") as url:
        unbanded = signals(url)  # no healthy baseline on this server: nothing is banded

    assert feed["signals"] == []
    assert feed["values"] == [{"signal": "CycleCount", "value": 41, "at": at, "text": "41"},
                              {"signal": "LineSpeed", "value": 20.0, "at": feed["values"][1]["at"], "text": "20"},
                              {"signal": "Running", "value": True, "at": feed["values"][2]["at"], "text": "true"}]
    assert feed["empty"].startswith("No healthy band for any signal of this machine")
    assert german["empty"].startswith("Kein Normalband")
    assert unbanded["signals"] == [] and [v["text"] for v in unbanded["values"]] == ["20", "420.5"]
    # The robot: its current metrics only; a historical (store-and-forward) report is not its latest value.
    assert [(v["signal"], v["text"]) for v in palletizer["values"]] == [("FaultCode", "0"), ("Mode", "picking")]


def test_the_feed_is_read_only_and_names_an_unknown_machine_or_parameter(tmp_path):
    evidence = tmp_path / "evidence.sqlite"
    pusher = Station(evidence)
    pusher.report("LineSpeed", 20.0)
    pusher.strokes(420)
    pusher.close()
    recorded = evidence.read_bytes()
    with application(evidence, tmp_path / "workflow.sqlite", baseline=BANDS,
                     inference_path=tmp_path / "inferences.sqlite") as url:
        signals(url)
        errors = {}
        for route in ("/api/live/signals?machine=nowhere", "/api/live/signals?machine=pusher-sim&color=red",
                      "/api/live/signals?machine=pusher-sim&minutes=0", "/api/live/signals?machine=pusher-sim&lang=fr"):
            with pytest.raises(HTTPError) as error:
                get(url, route)
            errors[route] = (error.value.code, json.load(error.value)["error"])
        request = Request(url + "/api/live/signals?machine=pusher-sim", b"{}", {"Content-Type": "application/json"},
                          method="POST")
        with pytest.raises(HTTPError) as posted:
            urlopen(request)
    assert errors["/api/live/signals?machine=nowhere"] == (404, "Machine nowhere not found")
    assert [code for code, _ in errors.values()][1:] == [400, 400, 400]
    assert (posted.value.code, posted.value.reason) == (501, "Evidence writes are unavailable")
    assert evidence.read_bytes() == recorded  # the evidence is never written


# ---- The served Live page ------------------------------------------------------------------------------------------

def test_the_live_page_charts_the_selected_machines_banded_signals_deviating_first(tmp_path, monkeypatch):
    playwright()
    evidence, inferences = tmp_path / "evidence.sqlite", tmp_path / "inferences.sqlite"
    # 14 minutes of a running pusher, one report every 5 s, with a 3-minute Silent gap in the middle.
    pusher = Station(evidence, start=datetime.now(timezone.utc) - timedelta(minutes=14), step=5)
    pusher.report("Running", True)
    pusher.report("FaultCode", 0)
    pusher.report("LineSpeed", 20.0)
    pusher.report("InletPressure", 6.05)
    pusher.strokes(*[412, 428] * 25)
    lost, back = pusher.at + timedelta(seconds=1), pusher.at + timedelta(minutes=3)
    for at, kind in ((lost, "coverage_interrupted"), (back, "subscribed")):
        with monkeypatch.context() as clock:
            clock.setattr(storage, "utc_now", lambda: at.isoformat())
            pusher.store.diagnostic(pusher.source, pusher.endpoint, kind, "Connection lost", "opc-session")
    pusher.at = back
    pusher.report("InletPressure", 6.06)
    pusher.strokes(*[414, 426] * 25)
    pusher.strokes(520, 522, 521, 523, 520)  # above the band: a deviation once it persists
    pusher.store.diagnostic(pusher.source, pusher.endpoint, "collector_heartbeat", "Monitoring", "opc-session")
    pusher.close()
    with application(evidence, tmp_path / "workflow.sqlite", baseline=BANDS, inference_path=inferences,
                     live_areas=areas()) as url:
        wait_for(lambda: signals(url)["signals"][0]["deviating"], 30)
        run_check("signals-check.cjs", url)
