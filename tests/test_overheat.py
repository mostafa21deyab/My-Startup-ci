"""The simulated conveyor's overheat scenario (#81, spec #78). Simulated, physics simplified.

Model checks go through the simulator's public `sample` interface. Expected values are literals from
docs/conveyor-motor.md §4-§5 (worked by hand there from the table), never the simulator's own arithmetic.
Noise is averaged over seeds where a check needs the noise-free value."""

import asyncio
import json
import statistics
from datetime import datetime

import pytest

from embodiq.collector import collect
from embodiq.simulator import SCENARIOS, SIGNALS, conveyor, sample, update
from embodiq.store import Store
from test_incidents import application, get, post
from test_observations import endpoint, eventually  # noqa: F401 (endpoint is a fixture)

SEEDS = range(40)
TEMPERATURE_SD = 0.3  # °C, docs/conveyor-motor.md §4 temperature_noise
CURRENT_SD = 0.01  # A, §4 current_noise


def mean(signal, tick, settings=None, seeds=SEEDS):
    return statistics.fmean(sample(tick, "overheat", seed, settings)[signal] for seed in seeds)


def test_overheat_is_a_conveyor_scenario_and_starts_at_the_healthy_steady_state():
    assert "overheat" in SCENARIOS
    for tick in range(5):
        report = sample(tick, "overheat")
        assert report["Running"] is True and report["RunCommand"] is True and report["MotorFeedback"] is True
        assert report["FaultCode"] == 0 and report["DownstreamAvailable"] is True
        assert abs(mean("MotorTemperature", tick) - 64.2) < 0.2  # §5: 25 + 80 · 0.7²
        assert abs(mean("MotorCurrent", tick) - 0.924) < 0.01  # §5: 1.32 · 0.7


def test_steady_state_rise_scales_with_load_squared():
    # §3 item 2: ΔT_ss = 80 K · L². 25 °C ambient + 20 K, 80 K, 115.2 K. Reports 200-259 are > 10 τ_heat after the step.
    for load, expected in ((0.5, 45.0), (1.0, 105.0), (1.2, 140.2)):
        settings = {"overload_multiple": load, "overload_start": 0}
        late = [sample(tick, "overheat", 0, settings)["MotorTemperature"] for tick in range(200, 260)]
        assert abs(statistics.fmean(late) - expected) < 0.2, load


def test_after_a_load_step_the_rise_reaches_63_percent_of_its_change_after_the_heating_time_constant():
    # §5: step 0.7 → 1.0 at machine minute 5 (no trip: 105 °C < 150 °C). 63 % point 90.0 °C at τ_heat = 17.5 min.
    settings = {"overload_multiple": 1.0}
    assert mean("MotorTemperature", 5 + 17, settings) < 90.0 < mean("MotorTemperature", 5 + 18, settings)
    assert abs(mean("MotorTemperature", 5, settings) - 64.2) < 0.2  # the step shows in temperature only later


def test_default_overload_story_follows_the_worked_example_and_trips_on_report_22():
    # §5 report-by-report table: overload 1.5 × from minute 5, trip limit 150 °C, fault code 31.
    for tick, temperature in ((6, 72.0), (21, 148.6), (22, 151.7), (23, 150.3)):
        assert abs(mean("MotorTemperature", tick) - temperature) < 0.2, tick
    for seed in SEEDS:
        reports = [sample(tick, "overheat", seed) for tick in range(40)]
        assert [r["FaultCode"] for r in reports] == [0] * 22 + [31] * 18, seed
        assert [r["RunCommand"] for r in reports] == [True] * 22 + [False] * 18, seed
        for signal in ("Running", "MotorFeedback"):
            assert [r[signal] for r in reports] == [True] * 23 + [False] * 17, (seed, signal)
        assert all(r["DownstreamAvailable"] for r in reports)


def test_after_the_trip_the_fall_reaches_63_percent_of_the_way_to_ambient_after_the_cooling_time_constant():
    # §5: from 151.7 °C at the trip report (22) toward 25 °C; 63 % of the way is 71.6 °C after τ_cool = 87.5 min.
    assert mean("MotorTemperature", 22 + 87) > 71.6 > mean("MotorTemperature", 22 + 88)
    tail = [mean("MotorTemperature", tick) for tick in range(22, 40)]
    assert tail == sorted(tail, reverse=True)


def test_healthy_and_rated_load_never_reach_the_trip_limit_over_eight_machine_hours():
    for load in (0.7, 1.0):  # §5: no load ≤ 1.25 × rated trips
        settings = {"overload_multiple": load}
        reports = [sample(tick, "overheat", 0, settings) for tick in range(8 * 60)]
        assert all(r["FaultCode"] == 0 and r["Running"] for r in reports), load
        assert max(r["MotorTemperature"] for r in reports) < 150.0 - 40, load  # margin ≥ 45 K at rated load


def test_current_follows_the_load_steps_in_the_first_report_after_the_step_and_reads_zero_while_stopped():
    # §5: healthy 0.924 A, overload 1.98 A from report 5, 0 A from Stopped (report 23).
    for tick, current in ((4, 0.924), (5, 1.98), (22, 1.98)):
        assert abs(mean("MotorCurrent", tick) - current) < 0.01, tick
    for seed in SEEDS:
        reports = [sample(tick, "overheat", seed) for tick in range(40)]
        assert all(r["MotorCurrent"] == 0.0 for r in reports if not r["Running"]), seed
        assert all(abs(r["MotorCurrent"] - 1.98) < 5 * CURRENT_SD for r in reports[5:23]), seed


def test_same_seed_gives_identical_reports_and_another_seed_changes_only_the_noise():
    one = [sample(tick, "overheat", 7) for tick in range(40)]
    assert one == [sample(tick, "overheat", 7) for tick in range(40)]
    other = [sample(tick, "overheat", 8) for tick in range(40)]
    assert one != other
    for a, b in zip(one, other):
        assert {k: v for k, v in a.items() if k not in ("MotorTemperature", "MotorCurrent")} == \
               {k: v for k, v in b.items() if k not in ("MotorTemperature", "MotorCurrent")}
        assert abs(a["MotorTemperature"] - b["MotorTemperature"]) < 8 * TEMPERATURE_SD
        assert abs(a["MotorCurrent"] - b["MotorCurrent"]) < 8 * CURRENT_SD


def test_overload_settings_move_the_story_and_never_appear_in_a_report():
    settings = {"overload_multiple": 1.37, "overload_start": 8}
    reports = [sample(tick, "overheat", 0, settings) for tick in range(60)]
    assert abs(reports[7]["MotorCurrent"] - 0.924) < 5 * CURRENT_SD
    assert abs(reports[8]["MotorCurrent"] - 1.32 * 1.37) < 5 * CURRENT_SD
    trip = next(tick for tick, r in enumerate(reports) if r["FaultCode"])
    assert trip > 22 + 3  # a smaller overload, later: slower trip
    for r in reports:
        assert set(r) == {"Running", "MotorTemperature", "FaultCode", "DownstreamAvailable", "ParcelCount",
                          "RunCommand", "MotorFeedback", "MotorCurrent"}
        assert not any(isinstance(v, str) for v in r.values())
        assert 1.37 not in r.values()


def test_only_the_overload_size_and_start_are_scenario_settings_and_only_on_overheat():
    for bad in ({"trip_limit": 999}, {"overload_multiple": -1}, {"overload_start": float("nan")}):
        with pytest.raises(ValueError):
            sample(3, "overheat", 0, bad)
    with pytest.raises(ValueError):
        sample(3, "fault", 0, {"overload_multiple": 1.2})


def value(row):
    return json.loads(row["value_json"])


def received(row):
    return datetime.fromisoformat(row["received_at"])


async def test_real_collector_and_dashboard_show_current_up_then_rising_temperature_then_fault_code_then_stopped(
        tmp_path, endpoint):
    """Seam 1 of #78: real simulated conveyor + real collector + dashboard HTTP API, default overheat settings.
    Seed 2 is a hard case: report 5's temperature noise alone tops the healthy reports, so "temperature rising"
    lands on the same report as "current up" and must still not be received first."""
    path, workflow, seed = tmp_path / "overheat.sqlite", tmp_path / "workflow.sqlite", 2
    assert sample(5, "overheat", seed)["MotorTemperature"] > max(
        sample(tick, "overheat", seed)["MotorTemperature"] for tick in range(5))  # the hard case holds
    Store(path).close()
    config = {"assets": [{"source": "conveyor-sim", "endpoint": endpoint, "response_team": "Demo shared team",
                          "stakeholders": ["Operators", "Maintenance"], "demo": True}]}
    stop = asyncio.Event()

    def evidence():
        return get(url, "/api/evidence")

    def observations():
        return evidence()["investigation"]["sources"][0]["observations"]

    def shows(tick):  # the dashboard has this report's (always noisy, so always new) temperature
        expected = sample(tick, "overheat", seed)["MotorTemperature"]
        return any(row["signal"] == "MotorTemperature" and value(row) == expected for row in evidence()["latest"])

    async with conveyor(endpoint, scenario="overheat", seed=seed) as nodes:
        with application(path, workflow, workspace_config=config) as url:
            post(url, "/api/incidents/sync", {})
            task = asyncio.create_task(collect(path, endpoint, stop=stop))
            try:
                await eventually(lambda: evidence()["live"]["sources"] and shows(0))
                for tick in range(1, 31):
                    if tick == 5:  # the overload begins with report 5 (hidden truth; the test knows it)
                        healthy_until = max(row["id"] for row in observations())
                    await update(nodes, tick, scenario="overheat", seed=seed)
                    await eventually(lambda: shows(tick))
                await eventually(lambda: evidence()["live"]["sources"][0]["machine"]["state"] == "fault")
                result = post(url, "/api/incidents/sync", {})
                final = evidence()
            finally:
                stop.set()
                await asyncio.wait_for(task, 8)

    rows = sorted(final["investigation"]["sources"][0]["observations"], key=lambda row: (received(row), row["id"]))
    by_signal = {name: [row for row in rows if row["signal"] == name] for name in SIGNALS}
    healthy = {name: max(value(row) for row in by_signal[name] if row["id"] <= healthy_until)
               for name in ("MotorCurrent", "MotorTemperature")}
    current_up = next(row for row in by_signal["MotorCurrent"] if value(row) > healthy["MotorCurrent"])
    rising = next(row for row in by_signal["MotorTemperature"] if value(row) > healthy["MotorTemperature"])
    fault = next(row for row in by_signal["FaultCode"] if value(row) != 0)
    stopped = next(row for row in by_signal["Running"] if value(row) is False)

    assert received(current_up) <= received(rising)
    climb = [row for row in by_signal["MotorTemperature"] if received(rising) <= received(row) < received(fault)]
    assert len(climb) >= 5
    assert [value(row) for row in climb] == sorted(value(row) for row in climb)
    assert received(fault) < received(stopped)
    assert fault["source_timestamp"] != stopped["source_timestamp"]
    assert value(fault) == 31

    assert final["live"]["sources"][0]["machine"]["state"] == "fault"
    incident = next(item for item in result["incidents"] if item["kind"] == "fault")
    assert any(note["incident_id"] == incident["id"] for note in result["notifications"])
    kinds = {item["kind"] for item in final["investigation"]["sources"][0]["explanations"]}
    assert not kinds & {"downstream_interlock", "command_feedback_mismatch"}

    after = [row for row in rows if received(row) > received(stopped)]
    assert not any(row["signal"] in ("Running", "MotorFeedback", "RunCommand") and value(row) for row in after)
    assert all(value(row) == 0.0 for row in after if row["signal"] == "MotorCurrent")
    cooling = [value(row) for row in after if row["signal"] == "MotorTemperature"]
    assert len(cooling) >= 5 and cooling == sorted(cooling, reverse=True)

    assert {row["signal"] for row in rows} <= set(SIGNALS)
    assert not any(isinstance(value(row), str) for row in rows)
    assert not any(value(row) == 1.5 for row in rows if row["signal"] in ("MotorCurrent", "MotorTemperature"))
    text = json.dumps([final, result]).lower()
    assert "overload" not in text and "overheat" not in text
