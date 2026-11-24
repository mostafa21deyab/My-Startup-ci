"""Early warning (#57): a forecast that a fault 104 (transfer timeout) is likely within a stated horizon, from a
pneumatic station's stroke times. Two methods side by side: a straight-line trend over the last 4 machine hours and
Chronos (zero-shot quantile forecast, run locally). Both are inferences (ADR 0001), never observations.

Tests use a fake forecaster at the model seam. Tests marked "real Chronos" load the downloaded Chronos-Bolt weights
from local files only and skip with the reason when absent.
"""

from datetime import datetime, timezone
import re
from urllib.request import urlopen

import pytest

from embodiq import early_warning
from embodiq.early_warning import Watcher, assess
from embodiq.fault_scenarios import load_scenario
from embodiq.inferences import read_inferences
from embodiq.likely_causes import cause_view
from embodiq.packaging import play
from embodiq.setup_model import setup_chronos
from embodiq.truth import TruthStore
from test_healthy_baseline import wait_for
from test_incidents import application, get, post
from test_tspulse import Cell, fake_hub, median, record, tile

PUSHER = "pusher-sim"


LEVELS = early_warning.LEVELS
# The signal-only gate's levels in tests: a set chance, not tuned (the demo tunes its own: `tuned_levels`).
TEST_LEVELS = {"trend": 0.5, "chronos": 0.5}


class FakeForecaster:
    """A deterministic stand-in for Chronos at the model seam: the recent slope carried on, with a fixed spread
    of ±(level − 0.5) × `spread` around it. Context and forecast are on the forecast step grid (0.2 machine h)."""

    id, version, title = "fake-forecaster", "1", "fake forecaster"

    def __init__(self, spread=400.0):
        self.spread = spread

    def forecast(self, context, steps):
        recent = context[-10:]
        slope = (recent[-1] - recent[0]) / (len(recent) - 1) if len(recent) > 1 else 0.0
        return [[context[-1] + slope * k + (level - 0.5) * self.spread for level in LEVELS]
                for k in range(1, steps + 1)]


def ramp(hours=6.0, start=400.0, per_hour=50.0):
    """Stroke times on the 0.2 h grid, rising in a straight line."""
    return [(round(i * 0.2, 1), start + per_hour / 5 * i) for i in range(round(hours / 0.2) + 1)]


def test_a_straight_ramp_gives_the_straight_line_estimate_and_the_chronos_quantiles():
    # 700 ms now, rising 50 ms per machine hour: 1000 ms in 6 h. The fake forecast carries the ramp on (10 ms per
    # step) with ±(level − 0.5) × 400 ms around it, so 4 h ahead the median is 900 ms and the timeout sits at the
    # 75th percentile (chance 25%); 8 h ahead the median is 1100 ms (chance 75%). The 90th percentile reaches
    # 1000 ms after 14 steps (2.8 h); the 10th not within 8 h.
    result = assess(ramp(), 1000.0, FakeForecaster())
    assert result["trend"]["hours"] == pytest.approx(6.0, abs=0.01)
    assert result["trend"]["warn"] is True
    chronos = result["chronos"]
    assert chronos["median_hours"] == pytest.approx(6.0)
    assert chronos["range_hours"] == [pytest.approx(2.8), None]
    assert chronos["chance"] == {"4": pytest.approx(0.25), "8": pytest.approx(0.75)}
    assert chronos["warn"] is True
    # Review S2: from quantiles alone the chance of a timeout at ANY step is only bounded: at least the largest
    # single-step chance (steps move together), at most 1 − Π(1 − p) (steps independent); here 4 h ahead the steps
    # pass from 0 % (clamped to 10 %) to 25 %, so the upper bound is far above 25 %.
    assert chronos["chance_upper"]["8"] == pytest.approx(1.0, abs=0.001)
    assert 0.25 < chronos["chance_upper"]["4"] <= 1
    assert early_warning.path_bounds([0.1, 0.5]) == (0.5, pytest.approx(0.55))


def watch(evidence, inferences, forecaster=None, **options):
    """Forecast every new observation once, as the server thread does (the signal-only gate at TEST_LEVELS unless
    the options say otherwise)."""
    if options.get("gate", "signal-only") == "signal-only":
        options.setdefault("levels", TEST_LEVELS)
    watcher = Watcher(evidence, inferences, forecaster, **options)
    try:
        while watcher.step(limit=50):
            pass
    finally:
        watcher.close()
    return read_inferences(inferences, kind="early_warning")


def slowing(path, faulted=True, rising=15):
    """A pusher: 20 healthy samples (0.2 machine h each), then strokes 30 ms slower each sample (150 ms per machine
    hour), then fault 104."""
    pusher = Cell(path)
    for index in range(20):
        pusher.healthy(index)
    for index in range(1, rising + 1):
        pusher.sample(Running=True, FaultCode=0, StrokeTime=450.0 + 30 * index, InletPressure=5.2, LineSpeed=20.0)
    if faulted:
        pusher.sample(Running=False, FaultCode=104, StrokeTime=1180.0)
    pusher.close()


def test_slowing_strokes_open_an_early_warning_by_each_method_and_fault_104_closes_them(tmp_path):
    evidence, inferences = tmp_path / "evidence.sqlite", tmp_path / "inferences.sqlite"
    slowing(evidence)
    warnings = watch(evidence, inferences, FakeForecaster())
    by_model = {w["model"]["id"]: w for w in warnings}
    assert sorted(by_model) == ["fake-forecaster", "straight-line-trend"]  # one each: they held until the fault
    for warning in warnings:
        assert warning["source"] == PUSHER and warning["subject"] == "StrokeTime"
        assert warning["ended_at"] is not None and warning["payload"]["fault_observation_id"]
        assert warning["payload"]["value"] < 1000 and warning["payload"]["limit"] == 1000
        assert warning["evidence"]["first_observation_id"] <= warning["evidence"]["last_observation_id"]
    chronos = by_model["fake-forecaster"]["payload"]
    assert chronos["chronos"]["chance"]["8"] >= 0.5 and chronos["trend_hours"] is not None
    assert by_model["straight-line-trend"]["payload"]["chronos"] is not None  # each carries both estimates


def test_the_forecast_context_holds_only_strokes_reported_up_to_the_forecast_time(tmp_path):
    # No leakage: the watcher reads one report per step; at each forecast the context must be exactly the strokes
    # of the samples reported so far, in order, and nothing reported later.
    evidence, inferences = tmp_path / "evidence.sqlite", tmp_path / "inferences.sqlite"
    slowing(evidence)
    from embodiq.store import connect_readonly
    db = connect_readonly(evidence)
    strokes = [(r["id"], float(r["value_json"])) for r in db.execute(
        "SELECT id, value_json FROM observations WHERE signal='StrokeTime' ORDER BY id")]
    db.close()
    calls, read = [], [0]

    class Recording(FakeForecaster):
        def forecast(self, context, steps):
            calls.append((list(context), read[0]))
            return super().forecast(context, steps)

    watcher = Watcher(evidence, inferences, Recording(), levels=TEST_LEVELS)
    try:
        while (count := watcher.step(limit=1)):
            read[0] += count
    finally:
        watcher.close()
    # A sample completes when the next one's first report is read: the forecast in step k+1 sees reports 1..k.
    # No Chronos forecast before one 16-step input patch (K2): one per completed sample from the 16th.
    assert len(calls) == 20 + 15 - early_warning.CHRONOS_MIN_POINTS + 1
    for context, rows_read in calls:
        assert context == [value for observation_id, value in strokes if observation_id <= rows_read]
    assert calls[-1][0][-1] == 450.0 + 30 * 15 and 1180.0 not in calls[-1][0]  # the fault stroke never forecast


def test_healthy_strokes_at_changing_line_speeds_give_no_early_warning(tmp_path):
    evidence, inferences = tmp_path / "evidence.sqlite", tmp_path / "inferences.sqlite"
    pusher = Cell(evidence)
    for index in range(60):
        pusher.healthy(index, speed=(20.0, 25.0, 30.0)[index // 20])
    pusher.close()
    assert watch(evidence, inferences, FakeForecaster()) == []


def test_without_a_forecaster_the_straight_line_trend_still_warns(tmp_path):
    evidence, inferences = tmp_path / "evidence.sqlite", tmp_path / "inferences.sqlite"
    slowing(evidence)
    [warning] = watch(evidence, inferences, None)
    assert warning["model"]["id"] == "straight-line-trend" and warning["payload"]["chronos"] is None


class Named:
    """A likely-causes model at its seam (`name(history, source)`), naming fixed causes."""

    def __init__(self, *letters):
        self.letters = letters

    def name(self, history, source):
        assert history[source]["StrokeTime"], "named from the evidence up to now"
        return {"confidence_level": 0.9, "causes": [cause_view(letter, "pusher", 0.5) for letter in self.letters]}


def test_a_warning_names_its_likely_cause_and_the_sop_to_plan(tmp_path):
    evidence, inferences = tmp_path / "evidence.sqlite", tmp_path / "inferences.sqlite"
    slowing(evidence, faulted=False)
    planned = lambda cause, station: {"id": f"sop-{cause}", "version": "1", "title": f"Fix {cause} on {station}"}
    warnings = watch(evidence, inferences, FakeForecaster(), likely_causes=Named("A"), sop=planned)
    assert warnings and all(w["ended_at"] is None for w in warnings)  # still holding: no fault yet
    payload = warnings[0]["payload"]
    assert [c["name"] for c in payload["likely_causes"]] == ["Pusher P1 · fitting leak"]
    assert payload["sop"] == {"id": "sop-A", "version": "1", "title": "Fix A on pusher"}


def test_the_cause_table_gate_hides_a_warning_whose_likely_causes_are_only_sudden(tmp_path):
    # Today's gate before #62, kept only as the benchmark's comparison (owner Q7).
    evidence, inferences = tmp_path / "evidence.sqlite", tmp_path / "inferences.sqlite"
    slowing(evidence)
    assert watch(evidence, inferences, FakeForecaster(), likely_causes=Named("B"), gate="cause-table") == []
    assert watch(evidence, tmp_path / "other.sqlite", FakeForecaster(), likely_causes=Named("B", "C"),
                 gate="cause-table")


def test_the_signal_only_gate_warns_from_the_signal_and_shows_likely_causes_only_as_context(tmp_path):
    # Owner Q7, review S1: a sudden or unfamiliar likely cause never hides a warning; it is shown beside it.
    evidence = tmp_path / "evidence.sqlite"
    slowing(evidence)
    for name, named in (("sudden", Named("B")), ("unfamiliar", Unfamiliar())):
        warnings = watch(evidence, tmp_path / f"{name}.sqlite", FakeForecaster(), likely_causes=named)
        assert {w["model"]["id"] for w in warnings} == {"straight-line-trend", "fake-forecaster"}
        assert all(w["payload"]["gate"] == "signal-only" for w in warnings)
    [trend] = [w for w in watch(evidence, tmp_path / "b.sqlite", FakeForecaster(), likely_causes=Named("B"))
               if w["model"]["id"] == "straight-line-trend"]
    assert [c["name"] for c in trend["payload"]["likely_causes"]] == ["Pusher P1 · extended end sensor dead or shifted"]


def test_a_signal_only_warning_opens_at_the_second_check_in_a_row_at_its_level(tmp_path):
    evidence = tmp_path / "evidence.sqlite"
    slowing(evidence)
    chances = []
    watcher = Watcher(evidence, tmp_path / "inferences.sqlite", None, levels=TEST_LEVELS,
                      on_assess=lambda source, method, chance, received: chances.append((chance, received)))
    try:
        while watcher.step(limit=50):
            pass
    finally:
        watcher.close()
    [warning] = read_inferences(tmp_path / "inferences.sqlite", kind="early_warning")
    # The straight line's path chance (bootstrapped residuals) first reaches 0.5 at one check; the warning starts
    # there and is declared (can be shown) at the next one, as the fair setup's 2-in-a-row rule.
    first = next(k for k, (c, _) in enumerate(chances) if c is not None and c >= 0.5)
    assert chances[first + 1][0] >= 0.5
    assert warning["started_at"] == chances[first][1] and warning["payload"]["declared_at"] == chances[first + 1][1]
    assert warning["payload"]["levels"] == {"trend": 0.5} and 0 <= warning["payload"]["trend_chance"] <= 1


def test_the_signal_only_gate_needs_levels_from_the_false_warning_budget(tmp_path):
    with pytest.raises(ValueError, match="tuned_levels"):
        Watcher(tmp_path / "e.sqlite", tmp_path / "i.sqlite", FakeForecaster(), levels={"trend": 0.5})


def test_levels_are_tuned_to_the_false_warning_budget_on_healthy_runs_only(tmp_path):
    # 60 healthy samples, 12 machine h: at 1 false warning per 40 healthy h the budget is 0, so each level sits just
    # above the highest chance any two checks in a row reached on healthy time; the healthy run then never warns and
    # the slowing run does (its chances rise far above healthy ones).
    healthy = tmp_path / "healthy.sqlite"
    pusher = Cell(healthy)
    for index in range(60):
        pusher.healthy(index)
    pusher.close()
    levels = early_warning.tune_levels([(healthy, 12.0, 1.0)], FakeForecaster())
    assert set(levels) == {"trend", "chronos", "tuning"}
    assert levels["tuning"]["trend"]["budget"] == 0 and levels["tuning"]["trend"]["validation_false_positives"] == 0
    given = {m: levels[m] for m in ("trend", "chronos")}
    assert watch(healthy, tmp_path / "h.sqlite", FakeForecaster(), levels=given) == []
    slow = tmp_path / "slowing.sqlite"
    slowing(slow)
    assert watch(slow, tmp_path / "s.sqlite", FakeForecaster(), levels=given)


class Unfamiliar:
    """A likely-causes model at its seam that finds an unfamiliar pattern: no known cause listed."""

    def name(self, history, source):
        return {"confidence_level": 0.9, "causes": [], "unfamiliar": {"flag": True, "p_value": 0.001}}


def test_the_cause_table_gate_hides_a_warning_when_the_pattern_is_unfamiliar(tmp_path):
    evidence, inferences = tmp_path / "evidence.sqlite", tmp_path / "inferences.sqlite"
    slowing(evidence)
    assert watch(evidence, inferences, FakeForecaster(), likely_causes=Unfamiliar(), gate="cause-table") == []


def test_the_cause_table_threshold_is_a_setting(tmp_path):
    evidence = tmp_path / "evidence.sqlite"
    slowing(evidence)
    wide = FakeForecaster(spread=4000.0)  # so unsure that the chance stays near 50%
    first = lambda path, threshold: min(w["started_at"] for w in watch(evidence, path, wide, threshold=threshold,
                                                                       gate="cause-table")
                                        if w["model"]["id"] == "fake-forecaster")
    assert first(tmp_path / "low.sqlite", 0.3) < first(tmp_path / "high.sqlite", 0.5)
    with pytest.raises(ValueError, match="threshold"):
        Watcher(evidence, tmp_path / "x.sqlite", wide, threshold=0.95, gate="cause-table")


# Chronos at runtime: local files only (ADR 0005).

def test_chronos_without_its_weights_says_how_to_set_it_up_and_uses_no_network(tmp_path, monkeypatch):
    def no_network(*_args, **_kwargs):
        raise AssertionError("Chronos must load with no network")
    monkeypatch.setattr("socket.socket.connect", no_network)
    with pytest.raises(early_warning.Unavailable, match="setup-chronos"):
        early_warning.ChronosForecaster(tmp_path / "no-weights")


def real_chronos():
    try:
        return early_warning.ChronosForecaster()
    except early_warning.Unavailable as reason:
        pytest.skip(f"Chronos not set up: {reason}")


def test_real_chronos_warns_of_the_air_leak_before_fault_104_with_no_network_and_not_on_a_healthy_run(
        tmp_path, monkeypatch):
    forecaster = real_chronos()
    def no_network(*_args, **_kwargs):
        raise AssertionError("Chronos must forecast with no network")
    monkeypatch.setattr("socket.socket.connect", no_network)
    start = datetime(2026, 11, 20, 8, tzinfo=timezone.utc)
    for name in ("healthy", "air-leak"):
        evidence = tmp_path / f"{name}.sqlite"
        record(evidence, load_scenario(name), 45, start)
        warnings = [w for w in watch(evidence, tmp_path / f"{name}.inferences.sqlite", forecaster)
                    if w["model"]["id"] == forecaster.id]
        if name == "healthy":
            assert warnings == []
        else:
            fault = next(s["machine_hours"] for s in play(load_scenario(name), 45)
                         if s["stations"]["pusher"]["FaultCode"])
            [warning] = [w for w in warnings if w["source"] == PUSHER]
            warned = (datetime.fromisoformat(warning["started_at"]) - start).total_seconds()  # 1 s per machine h
            assert 0 < fault - warned <= early_warning.HORIZON_HOURS, (warned, fault)
            assert warning["payload"]["closed_by"] == "fault"
            assert warning["payload"]["chronos"]["chance"]["8"] >= 0.5


# Setup: the one step that uses the internet. It downloads the pinned Chronos-Bolt weights and checks them.

def setup(*args, **options):
    lines = []
    code = setup_chronos(*args, out=lines.append, **options)
    return code, "\n".join(lines)


def test_chronos_setup_downloads_the_pinned_revision_and_discards_a_file_that_fails_its_checksum(tmp_path):
    corrupt = {name: b"x" * size for name, (size, _) in early_warning.FILES.items()}
    with fake_hub(corrupt, early_warning.REPO, early_warning.REVISION) as (address, downloads):
        code, text = setup(tmp_path / "chronos", hub=address)
    assert code == 1 and "checksum" in text
    assert downloads[0] == f"/{early_warning.REPO}/resolve/{early_warning.REVISION}/config.json"
    assert not list((tmp_path / "chronos").iterdir())


def test_chronos_setup_with_the_weights_present_downloads_nothing_and_loads_them(tmp_path):
    real_chronos()
    for name in early_warning.FILES:
        (tmp_path / name).symlink_to(early_warning.model_dir().resolve() / name)
    with fake_hub({}, early_warning.REPO, early_warning.REVISION) as (address, downloads):
        code, text = setup(tmp_path, hub=address)
    assert code == 0, text
    assert downloads == [] and "Already present" in text and "Chronos ready" in text


# Shown: on the Live tile, in the workspace overview and in the incident episode, always as an inference.

def test_the_tile_and_the_overview_show_the_early_warning_with_both_estimates_as_an_inference(tmp_path):
    evidence, workflow, inferences = (tmp_path / f"{n}.sqlite" for n in ("evidence", "workflow", "inferences"))
    slowing(evidence, faulted=False)
    with application(evidence, workflow, inference_path=inferences,
                     early_warning={"forecaster": FakeForecaster(), "levels": TEST_LEVELS}) as url:
        machine = wait_for(lambda: (m := tile(url)).get("early_warning") and m)
        overview = get(url, "/api/overview")

    assert machine["reported_state"] == "Running"  # a warning is not a fault
    warning = machine["early_warning"]
    # Owner decision Q3: the straight-line estimate is the headline; Chronos is beside it, as a comparison.
    assert re.fullmatch(r"Early warning · timeouts in ~[\d.]+ h on the straight-line trend", warning["label"])
    assert warning["detail"].startswith("Straight-line trend over the last 4 h: ~")
    assert " · beside it, for comparison: Chronos median ~" in warning["detail"] and "(10–90%: " in warning["detail"]
    # The signal-only gate (review S1/S2): the straight line's path chance, and Chronos's path chance bounds.
    assert ", chance of a timeout at any point within 8 h: " in warning["detail"]
    assert "(bootstrapped residuals, not calibrated)" in warning["detail"]
    assert "Chronos median ~" in warning["detail"] and "(bounds from its quantiles)" in warning["detail"]
    # Code owns the note beside every Chronos chance: its quantiles are not calibrated.
    assert warning["detail"].endswith("% (Chronos forecast, not calibrated)")
    assert warning["methods"] == ["straight-line trend", "fake forecaster"]
    assert "fake forecaster" in warning["inference"] and "not a reported state" in warning["inference"]
    [asset] = [a for a in overview["assets"] if a["source"] == PUSHER]
    assert asset["early_warning"]["label"] == warning["label"]
    assert overview["metrics"]["forecast"] == {"state": "warning", "warnings": 1,
                                               "label": "1 early warning · straight-line trend and Chronos"}


class LateStep:
    """A forecaster whose quantiles all sit below the timeout for the first 4 h and all above it after: its chance
    is at the 10% floor within 4 h and at the 90% cap within 8 h."""

    id, version, title = "late-step", "1", "late step"

    def forecast(self, context, steps):
        return [[500.0 if k < 20 else 1500.0] * len(LEVELS) for k in range(steps)]


def test_the_dashboard_labels_the_chronos_chance_as_what_it_computes_and_shows_the_floor(tmp_path):
    """K1 (#73, review S2): the chance of a timeout at any point within the window is not computable from quantiles,
    so the dashboard shows its bounds: the largest single-step chance (10% floor shown "<10%", K11; 90% cap "≥90%")
    and 1 − Π(1 − p). Within 4 h every step sits at the floor (20 steps of 10%: upper 1 − 0.9^20 = 88%)."""
    evidence, workflow, inferences = (tmp_path / f"{n}.sqlite" for n in ("evidence", "workflow", "inferences"))
    slowing(evidence, faulted=False)
    with application(evidence, workflow, inference_path=inferences,
                     early_warning={"forecaster": LateStep(), "levels": TEST_LEVELS}) as url:
        warning = wait_for(lambda: (m := tile(url)).get("early_warning") and m)["early_warning"]
    assert warning["detail"].endswith("chance of a timeout at any point (bounds from its quantiles) within 4 h: "
                                      "<10–88%, within 8 h: ≥90% (Chronos forecast, not calibrated)"), warning["detail"]
    assert "chance within 4 h: 10%" not in warning["detail"]


def test_the_chronos_not_calibrated_note_is_kept_in_german():
    from embodiq.language import phrase
    german, done = phrase("Chronos forecast (comparison) · timeouts likely in ~2.4 h, largest single-step chance "
                          "within 4 h: <10%, within 8 h: 81% (Chronos forecast, not calibrated)", "de")
    assert done and german.endswith("innerhalb von 4 h: <10 %, innerhalb von 8 h: 81 % (Chronos-Prognose, nicht "
                                    "kalibriert)"), german
    assert "größte Einzelschritt-Wahrscheinlichkeit" in german
    german, done = phrase("Chronos forecast (comparison) · timeouts likely in ~2.4 h, chance of a timeout at any point "
                          "(bounds from its quantiles) within 4 h: <10–88%, within 8 h: ≥90% (Chronos forecast, not "
                          "calibrated)", "de")
    assert done and german.endswith("(Grenzen aus ihren Quantilen) innerhalb von 4 h: <10–88 %, innerhalb von 8 h: "
                                    "≥90 % (Chronos-Prognose, nicht kalibriert)"), german


def test_without_the_early_warning_the_forecast_stays_unavailable(tmp_path):
    evidence, workflow = tmp_path / "evidence.sqlite", tmp_path / "workflow.sqlite"
    slowing(evidence, faulted=False)
    with application(evidence, workflow) as url:
        assert "early_warning" not in tile(url)
        assert get(url, "/api/overview")["metrics"]["forecast"] == "unavailable"


def test_an_incident_episode_shows_the_early_warning_it_had_and_how_far_ahead(tmp_path):
    evidence, workflow, inferences = (tmp_path / f"{n}.sqlite" for n in ("evidence", "workflow", "inferences"))
    slowing(evidence)
    with application(evidence, workflow, inference_path=inferences,
                     early_warning={"forecaster": FakeForecaster(), "levels": TEST_LEVELS}) as url:
        wait_for(lambda: len(read_inferences(inferences, kind="early_warning")) == 2 and all(
            w["ended_at"] for w in read_inferences(inferences, kind="early_warning")))
        [incident] = post(url, "/api/incidents/sync", {"limit": 200})["incidents"]
        detail = get(url, f"/api/incidents/{incident['id']}")
        assert "early_warning" not in tile(url)  # it ended at the fault

    view = detail["early_warning"]
    assert view["state"] == "warned"
    leads = {w["method"]: w["lead_hours"] for w in view["warnings"]}
    assert set(leads) == {"fake forecaster", "straight-line trend"} and all(h > 0 for h in leads.values())
    assert view["label"].startswith("Early warning before this incident · straight-line trend ")
    assert [w["method"] for w in view["warnings"]] == ["straight-line trend", "fake forecaster"]
    trend, chronos = view["warnings"]
    assert re.fullmatch(r"Early warning · timeouts in ~[\d.]+ h on the straight-line trend", trend["label"])
    assert chronos["label"].startswith("Chronos forecast (comparison) · timeouts likely ")
    assert chronos["label"].endswith("% (Chronos forecast, not calibrated)")
    assert view["detail"].startswith("Straight-line trend over the last 4 h: ")


def warning(model_id, trend_hours=None, chronos=True):
    """A stored early-warning inference of one method, as `warning_view` reads it."""
    return {"id": 1, "source": PUSHER, "started_at": "2026-11-22T10:00:00+00:00",
            "evidence": {"first_observation_id": 1, "last_observation_id": 9},
            "model": {"id": model_id, "title": "Chronos-Bolt tiny" if model_id != early_warning.TREND_ID else
                      early_warning.TREND_TITLE},
            "payload": {"signal": "StrokeTime", "value": 900.0, "limit": 1000.0, "unit": "ms", "line_speed": 20.0,
                        "threshold": 0.5, "first_machine_at": "2026-11-22T10:00:00+00:00", "horizon_hours": 8,
                        "near_hours": 4, "trend_window_hours": 4, "trend_hours": trend_hours, "likely_causes": None,
                        "sop": None, "forecaster": "Chronos-Bolt tiny",
                        "chronos": {"median_hours": 2.4, "range_hours": [1.2, 3.6], "warn": True,
                                    "chance": {"4": 0.62, "8": 0.81}} if chronos else None}}


def test_a_chronos_only_warning_still_heads_with_the_straight_line_estimate():
    """When only Chronos warns (the gate is unchanged, #62), the headline still gives the straight-line estimate
    first and calls Chronos the comparison; its chance stays beside it, marked not calibrated."""
    view = early_warning.warning_view([warning("chronos-bolt-tiny", trend_hours=None)])
    assert view["label"] == ("Early warning · straight-line trend: not rising (no warning) · Chronos forecast warns "
                             "(comparison, not calibrated)")
    assert view["detail"] == ("Straight-line trend over the last 4 h: not rising · beside it, for comparison: "
                              "Chronos median ~2.4 h (10–90%: 1.2 h to 3.6 h), largest single-step chance within "
                              "4 h: 62%, "
                              "within 8 h: 81% (Chronos forecast, not calibrated)")
    both = early_warning.warning_view([warning("chronos-bolt-tiny", 3.0), warning(early_warning.TREND_ID, 3.0)])
    assert both["label"] == "Early warning · timeouts in ~3 h on the straight-line trend"
    assert both["methods"] == ["straight-line trend", "Chronos-Bolt tiny"]
    # Chronos loaded but no forecast in this check (fewer than 16 grid steps since the series restarted, as after
    # a stop): said so, never "Chronos off" (found in the #62 demo at --run-seconds 600).
    alone = early_warning.warning_view([warning(early_warning.TREND_ID, 3.0, chronos=False)])
    assert alone["detail"] == ("Straight-line trend over the last 4 h: ~3 h · beside it, for comparison: Chronos: "
                               "no forecast yet (it needs 16 steps, 3.2 h of stroke times, since the series last "
                               "restarted)")
    off = warning(early_warning.TREND_ID, 3.0, chronos=False)
    off["payload"]["forecaster"] = None
    off = early_warning.warning_view([off])
    assert off["detail"] == "Straight-line trend over the last 4 h: ~3 h · beside it, for comparison: Chronos off"
    from embodiq.language import phrase
    for text in (view["label"], view["detail"], both["label"], alone["detail"], off["detail"]):
        assert phrase(text, "de")[1], text


def rise(cell, count, per_sample=30.0):
    """`count` samples whose strokes rise `per_sample` ms each from the healthy median."""
    base = median(cell.source, "StrokeTime")
    for index in range(1, count + 1):
        cell.sample(Running=True, FaultCode=0, StrokeTime=base + per_sample * index, LineSpeed=20.0)


def test_the_scorecard_scores_the_straight_line_trend_and_chronos_on_the_same_run(tmp_path):
    evidence, workflow, inferences, truth_path = (tmp_path / f"{n}.sqlite"
                                                  for n in ("evidence", "workflow", "inferences", "truth"))
    scenario = load_scenario("full-story")
    faults = {f["id"]: f for f in scenario["faults"]}
    with TruthStore(truth_path) as truth, application(
            evidence, workflow, inference_path=inferences, truth_path=truth_path,
            early_warning={"forecaster": FakeForecaster(), "levels": TEST_LEVELS}) as url:
        run = truth.start_run(scenario, seed=46, run_seconds=1)  # 48 machine hours per real second
        truth.fault_began(run, faults["A1"], machine_hours=2.0)
        truth.fault_began(run, faults["B1"], machine_hours=2.5)
        start = datetime.now(timezone.utc)
        sealer, pusher = Cell(evidence, "sealer", start=start, step=0.001), Cell(evidence, start=start, step=0.001)
        for index in range(20):
            sealer.healthy(index)
            pusher.healthy(index)
        rise(sealer, 12)  # slowing sealer strokes: no injected fault acts on the sealer
        rise(pusher, 15)  # the pusher slows after A1 began
        last = pusher.sample(Running=False, FaultCode=104, StrokeTime=1180.0)
        for station in (sealer, pusher):
            station.close()
        wait_for(lambda: len(read_inferences(inferences, kind="early_warning", source=PUSHER)) == 2)
        wait_for(lambda: len(read_inferences(inferences, kind="early_warning", source="sealer-sim")) == 2)
        post(url, "/api/incidents/sync", {"limit": 500})
        wait_for(lambda: datetime.now(timezone.utc) > datetime.fromisoformat(last))
        truth.end_run(run)
        card = get(url, "/api/scorecard")
        with urlopen(url + "/scorecard") as response:
            page = response.read().decode()

    section = {s["id"]: s for s in card["sections"]}["early-warning"]
    rows = {row["fault"]: row for row in section["rows"]}
    assert rows["A1"]["expected"] == "Advance warning possible (gradual)"
    # Behaviour, not quality: the fixture's strokes rise before the fault report, so both warn first.
    assert rows["A1"]["trend_lead_hours"] > 0 and rows["A1"]["chronos_lead_hours"] > 0
    assert rows["B1"]["expected"] == "No advance warning possible (sudden)"
    assert rows["B1"]["trend_lead_hours"] is None and rows["B1"]["chronos_lead_hours"] is None
    measures = {m["label"]: m["value"] for m in section["measures"]}
    assert measures == {"Chance threshold (configured)": 50, "Chronos": "fake forecaster",
                        "Gradual faults warned before their incident episode · straight-line trend": "1 of 1",
                        "Gradual faults warned before their incident episode · Chronos": "1 of 1",
                        "False warnings · straight-line trend": 1, "False warnings · Chronos": 1,
                        "Median lead time · straight-line trend": rows["A1"]["trend_lead_hours"],
                        "Median lead time · Chronos": rows["A1"]["chronos_lead_hours"]}
    assert "Early warning" in page and "Lead time · Chronos" in page


def test_without_chronos_the_scorecard_says_only_the_straight_line_trend_ran(tmp_path):
    evidence, workflow, inferences, truth_path = (tmp_path / f"{n}.sqlite"
                                                  for n in ("evidence", "workflow", "inferences", "truth"))
    scenario = load_scenario("air-leak")
    with TruthStore(truth_path) as truth, application(evidence, workflow, inference_path=inferences,
                                                      truth_path=truth_path, early_warning={"levels": TEST_LEVELS}) as url:
        run = truth.start_run(scenario, seed=46, run_seconds=1)
        pusher = Cell(evidence, start=datetime.now(timezone.utc), step=0.001)
        for index in range(12):
            pusher.healthy(index)
        pusher.close()
        wait_for(lambda: early_warning_read(inferences))
        truth.end_run(run)
        section = {s["id"]: s for s in get(url, "/api/scorecard")["sections"]}["early-warning"]
    measures = {m["label"]: m["value"] for m in section["measures"]}
    assert measures["Chronos"] == "not run: not set up, straight-line trend only"
    assert measures["False warnings · Chronos"] is None
    assert "Gradual faults warned before their incident episode · Chronos" in measures


def early_warning_read(inferences):
    from embodiq.inferences import evaluated_up_to
    return evaluated_up_to(inferences, early_warning.CONSUMER) > 0


def test_an_incident_with_a_sudden_likely_cause_says_no_advance_warning_and_points_to_the_immediate_sop_checks(
        tmp_path):
    inferences = tmp_path / "none.sqlite"
    sudden = {"causes": [cause_view("B", "pusher", 0.4)]}
    random = {"causes": []}
    incident = {"source": PUSHER, "references": [{"kind": "observation", "row_id": 10 ** 6}]}
    view = early_warning.for_incident(inferences, incident, sudden)
    assert view["state"] == "not_possible" and view["sop_checks"] is True
    assert view["label"] == "No advance warning possible · the likely cause is sudden"
    assert "immediate SOP checks" in view["detail"]
    view = early_warning.for_incident(inferences, incident, random)
    assert view["state"] == "not_possible" and view["sop_checks"] is False
    assert view["label"] == "No advance warning possible · no gradual known cause fits"
    view = early_warning.for_incident(inferences, incident, None)
    assert view == {"state": "none", "label": "No early warning before this incident", "detail": None,
                    "warnings": [], "sop_checks": False}


def test_the_demo_refuses_a_warning_budget_outside_its_range_before_starting_anything():
    import subprocess
    import sys
    result = subprocess.run([sys.executable, "-m", "embodiq", "demo", "--packaging", "--warning-budget", "0"],
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 2
    assert "Early-warning budget must be false warnings per healthy hour" in result.stderr
    assert "Live board" not in result.stdout


def test_setup_chronos_is_a_command():
    import subprocess
    import sys
    result = subprocess.run([sys.executable, "-m", "embodiq", "setup-chronos", "--help"], capture_output=True,
                            text=True, timeout=60)
    assert result.returncode == 0 and "--models-dir" in result.stdout
