"""Healthy baseline through the dashboard: per-line-speed median ± 3·MAD bands fitted from healthy simulated runs.
A signal that leaves its band is a deviation (an inference, not a fault): on the station's live tile, in the
incident episode, and stored as an inference beside the observations (ADR 0001)."""

from datetime import datetime, timedelta, timezone
import time
from urllib.request import urlopen

from asyncua import ua

from embodiq.baseline import healthy_bands
from embodiq.fault_scenarios import load_scenario
from embodiq.inferences import evaluated_up_to, read_inferences
from embodiq.packaging import NAMESPACE
from embodiq.store import Store
from embodiq.truth import TruthStore
from test_incidents import application, get, post

PUSHER = "pusher-sim"
BANDS = healthy_bands()


class Station:
    """One simulated station's reports, one per `step` seconds of receive time, from `start` (a minute ago)."""

    def __init__(self, path, station="pusher", start=None, step=0.25):
        self.station, self.source = station, f"{station}-sim"
        self.endpoint = f"opc.tcp://127.0.0.1:4851/embodiq/{station}/"
        self.store, self.step = Store(path), timedelta(seconds=step)
        self.at = start or datetime.now(timezone.utc) - timedelta(minutes=1)
        self.store.diagnostic(self.source, self.endpoint, "subscribed", "fixture", "opc-session")
        self.store.diagnostic(self.source, self.endpoint, "collector_heartbeat", "Monitoring", "opc-session")

    def report(self, signal, value):
        self.at += self.step
        received = self.at.isoformat()
        self.store.observe(self.source, self.endpoint, NAMESPACE.format(station=self.station), signal, signal,
                           ua.DataValue(ua.Variant(value)), received, session_id="opc-session")
        return received

    def strokes(self, *milliseconds):
        return [self.report("StrokeTime", float(ms)) for ms in milliseconds]

    def close(self):
        self.store.close()


def wait_for(check, seconds=10):
    deadline = time.monotonic() + seconds
    while not (result := check()):
        assert time.monotonic() < deadline, "not in time"
        time.sleep(0.1)
    return result


def tile(url):
    return next(m for m in get(url, "/api/live")["machines"] if m["id"] == PUSHER)


def test_a_stroke_time_outside_its_line_speed_band_is_a_deviation_on_the_tile_and_stored_as_an_inference(tmp_path):
    evidence, workflow, inferences = (tmp_path / name for name in ("evidence.sqlite", "workflow.sqlite",
                                                                     "inferences.sqlite"))
    pusher = Station(evidence)
    pusher.report("Running", True)
    pusher.report("FaultCode", 0)
    # A healthy pusher stroke is about 450 ms at 30 packs/min but about 420 ms at 20 packs/min.
    pusher.report("LineSpeed", 30.0)
    pusher.strokes(450, 452, 449, 451)
    with application(evidence, workflow, baseline=BANDS, inference_path=inferences) as url:
        wait_for(lambda: evaluated_up_to(inferences, "healthy-bands") >= 7)  # every report so far was judged
        assert tile(url)["deviations"] == []  # in band at 30 packs/min
        pusher.report("LineSpeed", 20.0)
        first, *_ = pusher.strokes(450, 455, 452, 451)  # the same strokes are slow at 20 packs/min
        machine = wait_for(lambda: (m := tile(url))["deviations"] and m)
        pusher.close()

    assert machine["reported_state"] == "Running"  # a deviation is not a fault
    [deviation] = machine["deviations"]
    assert deviation["signal"] == "StrokeTime" and deviation["unit"] == "ms"
    assert deviation["since"] == first  # since its first report outside the band
    assert deviation["line_speed"] == 20.0
    assert deviation["direction"] == "above" and 420 < deviation["band"]["high"] < 450
    assert deviation["value"] == 451.0 and deviation["excess"] == round(451.0 - deviation["band"]["high"], 3)
    assert deviation["label"].startswith("Deviation · StrokeTime 451 ms, ")
    assert "above its healthy baseline" in deviation["label"] and "20 packs/min" in deviation["label"]
    assert deviation["inference"] == "Healthy baseline · median ± 3·MAD bands"

    [stored] = read_inferences(inferences, kind="deviation")
    assert (stored["source"], stored["subject"], stored["started_at"], stored["ended_at"]) == (
        PUSHER, "StrokeTime", first, None)
    assert stored["model"]["id"] == "healthy-bands" and stored["model"]["version"]
    assert stored["evidence"]["first_observation_id"] < stored["evidence"]["last_observation_id"]


def test_an_incident_episode_shows_the_deviation_that_held_when_it_opened(tmp_path):
    evidence, workflow, inferences = (tmp_path / name for name in ("evidence.sqlite", "workflow.sqlite",
                                                                     "inferences.sqlite"))
    pusher = Station(evidence)
    pusher.report("Running", True)
    pusher.report("FaultCode", 0)
    pusher.report("LineSpeed", 20.0)
    pusher.strokes(420, 418, 421)
    first, *_ = pusher.strokes(470, 480, 495)  # slow strokes before the fault
    with application(evidence, workflow, baseline=BANDS, inference_path=inferences) as url:
        wait_for(lambda: read_inferences(inferences, kind="deviation"))
        pusher.report("FaultCode", 104)
        pusher.report("Running", False)
        pusher.close()
        [incident] = post(url, "/api/incidents/sync", {"limit": 50})["incidents"]
        detail = get(url, f"/api/incidents/{incident['id']}")

    assert incident["kind"] == "fault" and incident["source"] == PUSHER
    [deviation] = detail["deviations"]
    assert (deviation["signal"], deviation["since"], deviation["value"]) == ("StrokeTime", first, 495.0)
    assert deviation["label"].startswith("Deviation · StrokeTime 495 ms, ")
    assert deviation["inference"] == "Healthy baseline · median ± 3·MAD bands"


def test_the_scorecard_measures_lead_time_and_false_deviations_of_the_bands(tmp_path):
    evidence, workflow, inferences, truth_path = (tmp_path / name for name in (
        "evidence.sqlite", "workflow.sqlite", "inferences.sqlite", "truth.sqlite"))
    scenario = load_scenario("air-leak")
    with TruthStore(truth_path) as truth, application(evidence, workflow, baseline=BANDS, inference_path=inferences,
                                                      truth_path=truth_path) as url:
        run = truth.start_run(scenario, seed=46, run_seconds=1)  # 48 machine hours per real second
        truth.fault_began(run, scenario["faults"][0], machine_hours=10.0)
        start = datetime.now(timezone.utc)
        sealer = Station(evidence, "sealer", start=start, step=0.002)
        sealer.report("Running", True)
        sealer.report("FaultCode", 0)
        sealer.report("LineSpeed", 20.0)
        sealer.strokes(400, 401, 402)  # slow sealer strokes: no injected fault explains them
        pusher = Station(evidence, start=start, step=0.002)
        pusher.report("Running", True)
        pusher.report("FaultCode", 0)
        pusher.report("LineSpeed", 20.0)
        pusher.strokes(420, 421)
        slow = pusher.strokes(470, 480, 490, 500, 510)  # the pusher slows after the fault began
        pusher.report("FaultCode", 104)
        last = pusher.report("Running", False)
        for station in (sealer, pusher):
            station.close()
        wait_for(lambda: len(read_inferences(inferences, kind="deviation")) == 2)
        post(url, "/api/incidents/sync", {})
        wait_for(lambda: datetime.now(timezone.utc) > datetime.fromisoformat(last))
        truth.end_run(run)
        card = get(url, "/api/scorecard")
        with urlopen(url + "/scorecard") as response:
            page = response.read().decode()

    [episodes] = [s for s in card["sections"] if s["id"] == "incident-episodes"]
    [section] = [s for s in card["sections"] if s["id"] == "healthy-baseline"]
    [row] = section["rows"]
    assert (row["fault"], row["deviation_signal"]) == ("A1", "StrokeTime")
    assert row["deviation_machine_hours"] > 10.0 and row["hours_to_deviation"] > 0
    assert row["incident_machine_hours"] == episodes["rows"][0]["incident_machine_hours"]
    # Behaviour, not quality: the fixture is built so the deviation comes before the fault report.
    assert row["lead_hours"] > 0
    # Each value is rounded to 0.01 on its own, so their difference can be off by up to 0.015.
    assert abs(row["lead_hours"] - (row["incident_machine_hours"] - row["deviation_machine_hours"])) <= 0.015
    # Lead time counts from when the deviation was declared and could be shown live (the third report outside the
    # band in a row), not from the first report outside it.
    began = datetime.fromisoformat(episodes["rows"][0]["began_at"])
    declared = datetime.fromisoformat(slow[2])
    assert row["deviation_at"] == slow[2]
    assert abs(row["deviation_machine_hours"] - (10.0 + (declared - began).total_seconds() * 48)) <= 0.01
    assert {m["label"]: m["value"] for m in section["measures"]} == {
        "Deviations": 2, "Injected faults with a deviation before their incident episode": 1,
        "False deviations": 1}
    assert "Healthy baseline" in page and "False deviations" in page
