"""TSPulse health score beside the healthy-baseline bands (#50).

TSPulse (IBM granite-tsfm) scores each station's recent signals against what healthy runs looked like: a health
score of 1 is the highest any healthy run reached. Three scores above 1 in a row are a deviation under model id
"tspulse", stored and shown like a band deviation. Both are inferences (ADR 0001), never faults.

These tests use a fake scorer at the model seam (`errors`/`embed`), so they need no torch and no weights. The tests
marked `real` load the downloaded TSPulse weights from local files only and skip with the reason when absent.
"""

from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
from threading import Thread
from urllib.request import urlopen

from asyncua import ua
import pytest

from embodiq.baseline import healthy_bands
from embodiq.fault_scenarios import load_scenario
from embodiq.inferences import read_inferences
from embodiq.packaging import NAMESPACE, STATIONS, play
from embodiq.store import Store, connect_readonly
from embodiq.truth import TruthStore
from embodiq import tspulse
from embodiq.setup_model import setup_tspulse
from test_healthy_baseline import wait_for
from test_incidents import application, get, post

PUSHER, SEALER = "pusher-sim", "sealer-sim"
BANDS = healthy_bands()


class FakeScorer:
    """A deterministic stand-in for TSPulse at the model seam. A window is one signal's recent values in units of
    its healthy spread (0 = the healthy median at this line speed), most recent last."""

    id, version, title = "fake-scorer", "1", "fake scorer"

    def errors(self, windows):
        return [[w[-1] ** 2, (sum(w[-8:]) / len(w[-8:])) ** 2, (w[-1] - w[-2]) ** 2] for w in windows]

    def embed(self, windows):
        return [[sum(w[-n:]) / len(w[-n:]) for n in (1, 4, 16, 64)] for w in windows]


HEALTH = tspulse.Health(FakeScorer(), BANDS)


def test_a_zero_healthy_limit_is_refused_visibly_never_scored_as_zero():
    limits = json.loads(json.dumps(HEALTH.limits))
    limits["pusher-sim"]["fft"] = 0.0  # no healthy run moved this mode: its errors cannot be scaled
    with pytest.raises(tspulse.Unavailable, match="pusher-sim.*fft.*setup-tspulse"):
        tspulse.Health(FakeScorer(), BANDS, limits)


def median(source, signal, speed=20.0):
    return next(b["median"] for b in BANDS["bands"]
                if (b["source"], b["signal"], b["line_speed"]) == (source, signal, speed))


def mad(source, signal, speed=20.0):
    return next(b["mad"] for b in BANDS["bands"]
                if (b["source"], b["signal"], b["line_speed"]) == (source, signal, speed))


class Cell:
    """One station's samples as its OPC UA server reports them: changed values only, every value of one sample
    under the same source timestamp (the station's machine clock)."""

    def __init__(self, path, station="pusher", start=None, step=0.01):
        self.station, self.source = station, STATIONS[station]["source"]
        self.endpoint = f"opc.tcp://127.0.0.1:4851/embodiq/{station}/"
        self.store, self.step, self.last = Store(path), timedelta(seconds=step), {}
        self.at = start or datetime.now(timezone.utc) - timedelta(minutes=1)
        self.machine_clock = datetime(2026, 11, 20, 6, tzinfo=timezone.utc)
        self.store.diagnostic(self.source, self.endpoint, "subscribed", "fixture", "opc-session")
        self.store.diagnostic(self.source, self.endpoint, "collector_heartbeat", "Monitoring", "opc-session")

    def sample(self, **report):
        """Report one sample; returns the receive time of its first report."""
        self.machine_clock += timedelta(minutes=12)
        first = None
        for signal, value in report.items():
            if self.last.get(signal) == value:
                continue
            self.last[signal] = value
            self.at += self.step
            received = self.at.isoformat()
            self.store.observe(self.source, self.endpoint, NAMESPACE.format(station=self.station), signal, signal,
                               ua.DataValue(ua.Variant(value), SourceTimestamp=self.machine_clock), received,
                               session_id="opc-session")
            first = first or received
        return first

    def healthy(self, index, speed=20.0):
        """A healthy sample: each signal a little off its healthy median, alternating sides."""
        signals = {"pusher": ("StrokeTime", "InletPressure"), "sealer": ("StrokeTime",)}[self.station]
        wobble = 0.5 if index % 2 else -0.5
        return self.sample(Running=True, FaultCode=0, **{
            signal: round(median(self.source, signal, speed) + wobble * mad(self.source, signal, speed), 3)
            for signal in signals}, LineSpeed=speed)

    def slow(self, spreads=15, speed=20.0):
        """A sample with the stroke about `spreads` healthy spreads slower than its healthy median (a little
        different each time: a station reports only changed values)."""
        self.slower = getattr(self, "slower", 0) + 0.1
        spreads += self.slower
        return self.sample(Running=True, FaultCode=0,
                           StrokeTime=round(median(self.source, "StrokeTime", speed)
                                            + spreads * mad(self.source, "StrokeTime", speed), 3),
                           LineSpeed=speed)

    def close(self):
        self.store.close()


def paths(tmp_path, *names):
    return (tmp_path / f"{name}.sqlite" for name in names)


def tile(url, source=PUSHER):
    return next(m for m in get(url, "/api/live")["machines"] if m["id"] == source)


def by_model(deviations, model_id):
    return [d for d in deviations if d["model"]["id"] == model_id]


def test_the_tile_shows_the_health_score_beside_the_band_verdict_and_three_high_scores_are_a_deviation(tmp_path):
    evidence, workflow, inferences = paths(tmp_path, "evidence", "workflow", "inferences")
    pusher = Cell(evidence)
    for index in range(20):
        pusher.healthy(index)
    with application(evidence, workflow, baseline=BANDS, health=HEALTH, inference_path=inferences) as url:
        calm = wait_for(lambda: (m := tile(url)).get("health_score") and m)
        first = pusher.slow()
        pusher.slow()
        pusher.slow()
        pusher.healthy(0)  # the next sample's first report completes the third slow one
        machine = wait_for(lambda: all(by_model((m := tile(url))["deviations"], model)
                                       for model in ("tspulse", "healthy-bands")) and m)
        pusher.close()

    score = calm["health_score"]
    assert score["score"] < 1 and score["limit"] == 1
    assert score["label"].startswith("TSPulse health score ") and "healthy runs ≤ 1" in score["label"]
    assert score["inference"] == HEALTH.model["title"] and score["model"]["id"] == "tspulse"
    assert calm["deviations"] == []

    assert machine["reported_state"] == "Running"  # a deviation is not a fault
    assert machine["health_score"]["score"] > 1 and machine["health_score"]["signal"] == "StrokeTime"
    [mine] = by_model(machine["deviations"], "tspulse")
    [band] = by_model(machine["deviations"], "healthy-bands")  # the band verdict, beside it
    assert mine["since"] == band["since"] == first
    assert mine["signal"] == "StrokeTime" and mine["line_speed"] == 20.0 and mine["score"] > 1
    assert mine["label"].startswith("Deviation · TSPulse health score ") and "healthy runs ≤ 1" in mine["label"]
    assert "StrokeTime" in mine["label"] and mine["inference"] == HEALTH.model["title"]

    [stored] = read_inferences(inferences, kind="deviation", model_id="tspulse")
    assert (stored["source"], stored["subject"], stored["started_at"], stored["ended_at"]) == (
        PUSHER, "StrokeTime", first, None)
    scores = read_inferences(inferences, kind="health_score", source=PUSHER)
    assert len(scores) == 23 - (tspulse.WARMUP - 1)  # every completed sample once it has enough history
    assert all(s["model"]["id"] == "tspulse" for s in scores)


def test_an_incident_episode_shows_the_health_score_when_it_opened_and_has_a_fingerprint(tmp_path):
    evidence, workflow, inferences = paths(tmp_path, "evidence", "workflow", "inferences")
    pusher = Cell(evidence)
    for index in range(20):
        pusher.healthy(index)
    calm_until = pusher.store.db.execute("SELECT max(id) FROM observations").fetchone()[0]
    for _ in range(4):
        pusher.slow()
    pusher.sample(Running=False, FaultCode=104)
    pusher.close()
    with application(evidence, workflow, baseline=BANDS, health=HEALTH, inference_path=inferences) as url:
        for model in ("tspulse", "healthy-bands"):
            wait_for(lambda: read_inferences(inferences, kind="deviation", model_id=model))
        [incident] = post(url, "/api/incidents/sync", {"limit": 200})["incidents"]
        detail = get(url, f"/api/incidents/{incident['id']}")

    assert incident["kind"] == "fault" and incident["source"] == PUSHER
    assert detail["health_score"]["score"] > 1 and detail["health_score"]["signal"] == "StrokeTime"
    assert detail["health_score"]["label"].startswith("TSPulse health score ")
    assert {d["model"]["id"] for d in detail["deviations"]} == {"healthy-bands", "tspulse"}

    # #58 case memory: the incident episode's fingerprint is the embedding of the station's signals up to its
    # first supporting report.
    fingerprint = tspulse.incident_fingerprint(evidence, detail, HEALTH)
    anchor = detail["references"][0]["row_id"]
    assert fingerprint["source"] == PUSHER and fingerprint["signals"] == ["StrokeTime", "InletPressure"]
    assert fingerprint["model"] == {"id": "tspulse", "version": HEALTH.model["version"]}
    assert fingerprint["evidence"]["last_observation_id"] <= anchor and fingerprint["samples"] == 24
    assert len(fingerprint["vector"]) == 2 * 4
    calm = tspulse.fingerprint(evidence, PUSHER, calm_until, HEALTH)
    assert tspulse.similarity(fingerprint, fingerprint) == pytest.approx(1.0)
    assert tspulse.similarity(fingerprint, calm) < 0.9


def test_the_scorecard_shows_lead_time_and_false_deviations_of_both_methods_side_by_side(tmp_path):
    evidence, workflow, inferences, truth_path = paths(tmp_path, "evidence", "workflow", "inferences", "truth")
    scenario = load_scenario("air-leak")
    with TruthStore(truth_path) as truth, application(evidence, workflow, baseline=BANDS, health=HEALTH,
                                                      inference_path=inferences, truth_path=truth_path) as url:
        run = truth.start_run(scenario, seed=46, run_seconds=1)  # 48 machine hours per real second
        truth.fault_began(run, scenario["faults"][0], machine_hours=10.0)
        start = datetime.now(timezone.utc)
        sealer, pusher = Cell(evidence, "sealer", start=start, step=0.001), Cell(evidence, start=start, step=0.001)
        for index in range(tspulse.WARMUP):
            sealer.healthy(index)
            pusher.healthy(index)
        for _ in range(3):
            sealer.slow()  # slow sealer strokes: no injected fault explains them
        sealer.healthy(0)
        for _ in range(4):
            pusher.slow()  # the pusher slows after the fault began
        last = pusher.sample(Running=False, FaultCode=104)
        for station in (sealer, pusher):
            station.close()
        wait_for(lambda: len(read_inferences(inferences, kind="deviation", model_id="tspulse")) == 2)
        wait_for(lambda: len(read_inferences(inferences, kind="deviation", model_id="healthy-bands")) == 2)
        post(url, "/api/incidents/sync", {"limit": 500})
        wait_for(lambda: datetime.now(timezone.utc) > datetime.fromisoformat(last))
        truth.end_run(run)
        card = get(url, "/api/scorecard")
        with urlopen(url + "/scorecard") as response:
            page = response.read().decode()

    sections = {s["id"]: s for s in card["sections"]}
    [row] = sections["tspulse-health"]["rows"]
    assert (row["fault"], row["deviation_source"], row["deviation_signal"]) == ("A1", PUSHER, "StrokeTime")
    # Behaviour, not quality: the fixture is built so the deviation comes before the fault report.
    assert row["lead_hours"] > 0
    assert {m["label"]: m["value"] for m in sections["tspulse-health"]["measures"]} == {
        "Deviations": 2, "Injected faults with a deviation before their incident episode": 1,
        "False deviations": 1}
    side = sections["baseline-comparison"]
    [row] = side["rows"]
    assert row["fault"] == "A1"
    assert row["bands_lead_hours"] == sections["healthy-baseline"]["rows"][0]["lead_hours"] > 0
    assert row["tspulse_lead_hours"] == sections["tspulse-health"]["rows"][0]["lead_hours"]
    assert {m["label"]: m["value"] for m in side["measures"]} == {
        "False deviations · bands": 1, "False deviations · TSPulse": 1,
        "Injected faults with a deviation before their incident episode · bands": 1,
        "Injected faults with a deviation before their incident episode · TSPulse": 1}
    assert "TSPulse" in page and "Lead time · bands" in page and "Lead time · TSPulse" in page


def test_a_scorecard_without_tspulse_has_no_tspulse_sections(tmp_path):
    evidence, workflow, inferences, truth_path = paths(tmp_path, "evidence", "workflow", "inferences", "truth")
    scenario = load_scenario("healthy")
    with TruthStore(truth_path) as truth, application(evidence, workflow, baseline=BANDS, inference_path=inferences,
                                                      truth_path=truth_path) as url:
        truth.end_run(truth.start_run(scenario, seed=46, run_seconds=1))
        card = get(url, "/api/scorecard")
    ids = {s["id"] for s in card["sections"]}
    assert {"incident-episodes", "healthy-baseline"} <= ids
    assert not ids & {"tspulse-health", "baseline-comparison"}


def test_tspulse_without_its_weights_is_unavailable_with_the_setup_step_and_downloads_nothing(tmp_path, monkeypatch):
    def no_network(*_args, **_kwargs):
        raise AssertionError("TSPulse must load from local files only")
    monkeypatch.setattr("socket.socket.connect", no_network)
    with pytest.raises(tspulse.Unavailable, match="setup-tspulse"):
        tspulse.load(tmp_path / "no-weights")


# Real TSPulse: run here for real; skipped with the reason where the optional group or the weights are absent.

def real_health():
    try:
        return tspulse.load()
    except tspulse.Unavailable as reason:
        pytest.skip(f"TSPulse not set up: {reason}")


def record(path, scenario, seed, start):
    """A played scenario as OPC UA reports it (changed values only, machine clock as source timestamp), one
    machine hour per second of receive time from `start`."""
    store, last = Store(path), {}
    machine_start = datetime(2026, 11, 20, tzinfo=timezone.utc)
    for sample in play(scenario, seed):
        for station, report in sample["stations"].items():
            source = STATIONS[station]["source"]
            stamp = machine_start + timedelta(hours=sample["machine_hours"])
            for offset, (signal, value) in enumerate(report.items()):
                if last.get((source, signal)) == value:
                    continue
                last[(source, signal)] = value
                received = start + timedelta(seconds=sample["machine_hours"], microseconds=offset)
                store.observe(source, "local", NAMESPACE.format(station=station), signal, signal,
                              ua.DataValue(ua.Variant(value), SourceTimestamp=stamp), received.isoformat())
    store.close()


def evaluate(evidence, inferences, health):
    evaluator = tspulse.HealthEvaluator(evidence, inferences, health)
    try:
        while evaluator.step(limit=5000):
            pass
    finally:
        evaluator.close()


def test_real_tspulse_runs_from_local_files_with_no_network_and_flags_the_air_leak_before_fault_104(
        tmp_path, monkeypatch):
    health = real_health()
    def no_network(*_args, **_kwargs):
        raise AssertionError("TSPulse must run with no network")
    monkeypatch.setattr("socket.socket.connect", no_network)
    start = datetime(2026, 11, 20, 8, tzinfo=timezone.utc)
    for name, seed in (("healthy", 45), ("air-leak", 45)):
        evidence, inferences = tmp_path / f"{name}.sqlite", tmp_path / f"{name}.inferences.sqlite"
        record(evidence, load_scenario(name), seed, start)
        evaluate(evidence, inferences, health)
        deviations = read_inferences(inferences, kind="deviation", model_id="tspulse")
        hours = [(d["source"], (datetime.fromisoformat(d["started_at"]) - start).total_seconds())
                 for d in deviations]
        if name == "healthy":
            assert hours == []  # never on a healthy run it was not calibrated on
        else:
            fault = next(s["machine_hours"] for s in play(load_scenario(name), seed)
                         if s["stations"]["pusher"]["FaultCode"])
            assert hours and hours[0][0] == PUSHER and 10 < hours[0][1] < fault, (hours, fault)
    assert read_inferences(inferences, kind="health_score", source=PUSHER)


def test_real_tspulse_in_the_demo_scores_the_same_window_identically_twice(tmp_path):
    # P56 (owner, 2026-11-24): the demo's health model is loaded the vendor's way (mask_type "user"), so nothing is
    # hidden at random when it scores: a window's health score and its fingerprint repeat exactly.
    health = real_health()
    evidence = tmp_path / "evidence.sqlite"
    record(evidence, load_scenario("healthy"), 45, datetime(2026, 11, 20, 8, tzinfo=timezone.utc))
    sampler = tspulse.Sampler(health, PUSHER, {})
    with closing(connect_readonly(evidence)) as db:
        for row in db.execute("SELECT * FROM observations WHERE source=? ORDER BY id", (PUSHER,)):
            sampler.feed(row)
    windows = tspulse._windows(sampler.state["history"])
    assert windows and len(windows[0]) > 200  # a demo run is shorter than CONTEXT: left-padded, masked
    assert health.score(PUSHER, windows) == health.score(PUSHER, windows)
    assert health.scorer.errors(windows) == health.scorer.errors(windows)
    first, again = (tspulse.fingerprint(evidence, PUSHER, 4000, health) for _ in range(2))
    assert first["vector"] == again["vector"]


def test_real_tspulse_fingerprint_is_its_register_token_embedding(tmp_path):
    health = real_health()
    evidence = tmp_path / "evidence.sqlite"
    record(evidence, load_scenario("healthy"), 45, datetime(2026, 11, 20, 8, tzinfo=timezone.utc))
    early, late = (tspulse.fingerprint(evidence, PUSHER, until, health) for until in (900, 4000))
    assert len(early["vector"]) == 2 * 10 * 24  # two signals × 10 register tokens × 24 features
    assert all(math.isfinite(v) for v in early["vector"])
    assert -1 <= tspulse.similarity(early, late) <= 1


# Setup: the one step that uses the internet. It downloads the pinned weights, checks them, fits healthy limits.

@contextmanager
def fake_hub(files, repo=tspulse.REPO, revision=tspulse.REVISION):
    """A small fake model hub serving `files` (name -> bytes) at the pinned Hugging Face download path."""
    downloads, prefix = [], f"/{repo}/resolve/{revision}/"

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            downloads.append(self.path)
            content = files.get(self.path.removeprefix(prefix)) if self.path.startswith(prefix) else None
            self.send_response(200 if content is not None else 404)
            self.send_header("Content-Length", str(len(content or b"")))
            self.end_headers()
            self.wfile.write(content or b"")

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", downloads
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def setup(*args, **options):
    lines = []
    code = setup_tspulse(*args, out=lines.append, **options)
    return code, "\n".join(lines)


def test_setup_discards_a_download_that_fails_its_checksum_and_loads_nothing(tmp_path):
    corrupt = {name: b"x" * size for name, (size, _) in tspulse.FILES.items()}
    with fake_hub(corrupt) as (address, downloads):
        code, text = setup(tmp_path / "tspulse", hub=address)
    assert code == 1 and "checksum" in text
    assert downloads[0] == f"/{tspulse.REPO}/resolve/{tspulse.REVISION}/config.json"  # the pinned revision
    assert not list((tmp_path / "tspulse").iterdir())


def test_setup_with_the_weights_present_downloads_nothing_and_fits_the_healthy_limits(tmp_path):
    real_health()
    for name in tspulse.FILES:
        (tmp_path / name).symlink_to(tspulse.model_dir().resolve() / name)
    with fake_hub({}) as (address, downloads):
        code, text = setup(tmp_path, hub=address)
    assert code == 0, text
    assert downloads == [] and "Already present" in text and "TSPulse ready" in text
    limits = json.loads((tmp_path / tspulse.LIMITS_FILE).read_text())["limits"]
    assert set(limits) == {"pusher-sim", "sealer-sim", "air-line-sim"}
    assert tspulse.load(tmp_path, calibrate_if_missing=False).limits == limits


def test_the_health_evaluator_asks_the_model_once_per_batch_not_once_per_sample(tmp_path):
    # P5 (#66): one model call per sample made real TSPulse slow on a long replay. The same scores either way.
    from embodiq.multi_seed import record

    class Counting(FakeScorer):
        calls = 0

        def errors(self, windows):
            Counting.calls += 1
            return super().errors(windows)

    evidence = record(tmp_path / "run", load_scenario("healthy"), 7)["evidence"]
    batched = tspulse.HealthEvaluator(evidence, tmp_path / "batched.sqlite", tspulse.Health(Counting(), BANDS,
                                                                                           HEALTH.limits))
    assert batched.step(limit=10 ** 6) > 0
    batched.close()
    assert Counting.calls == 1
    # Reading one observation per step scores at most one sample per call: the scores must be the same.
    single = tspulse.HealthEvaluator(evidence, tmp_path / "single.sqlite", HEALTH)
    while single.step(limit=1):
        pass
    single.close()
    batched_scores, single_scores = (
        [(s["source"], s["started_at"], s["payload"]["score"], s["payload"]["mode"])
         for s in read_inferences(tmp_path / name, kind="health_score", limit=10 ** 6)]
        for name in ("batched.sqlite", "single.sqlite"))
    assert len(batched_scores) > 100 and batched_scores == single_scores
