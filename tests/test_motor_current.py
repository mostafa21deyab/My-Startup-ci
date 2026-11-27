"""MotorCurrent on the simulated conveyor (#80, spec #78). Simulated, physics simplified.

Expected values come from docs/conveyor-motor.md §5 (healthy 1.32 A · 0.7 = 0.92 A, noise sd 0.01 A) and from a
fixture captured before MotorCurrent existed, never from the simulator's own arithmetic."""

import asyncio
import json
import re
import statistics
from pathlib import Path
from urllib.request import urlopen

from embodiq.collector import collect
from embodiq.simulator import MOTOR, SCENARIOS, SIGNALS, conveyor, sample, update
from test_dashboard import dashboard
from test_downstream import evidence
from test_observations import endpoint, eventually  # noqa: F401 (endpoint is a fixture)

DOC = Path(__file__).parents[1] / "docs" / "conveyor-motor.md"
FIXTURE = Path(__file__).parent / "fixtures" / "conveyor_samples.json"
HEALTHY_CURRENT = 0.924  # A, docs/conveyor-motor.md §5
NOISE_SD = 0.01  # A, docs/conveyor-motor.md §4 current_noise
TICKS = range(40)
LEGACY = ("fault", "downstream", "no-feedback-a", "no-feedback-b")  # the fixed cycles; overheat is #81


def test_existing_signals_of_the_four_scenarios_are_unchanged():
    captured = json.loads(FIXTURE.read_text())["samples"]
    assert set(captured) == set(LEGACY) == set(SCENARIOS) - {"overheat"}
    for scenario in LEGACY:
        for tick in TICKS:
            report = sample(tick, scenario)
            assert {k: v for k, v in report.items() if k != "MotorCurrent"} == captured[scenario][tick], (scenario, tick)


def test_motor_current_is_a_double_in_amperes_in_the_signal_list():
    assert SIGNALS["MotorCurrent"][1] == "A"
    assert SIGNALS["MotorCurrent"][0].name == "Double"


def test_motor_current_reads_healthy_while_motor_feedback_is_true_and_zero_while_false():
    for scenario in LEGACY:
        running = [sample(tick, scenario) for tick in TICKS]
        on = [r["MotorCurrent"] for r in running if r["MotorFeedback"]]
        off = [r["MotorCurrent"] for r in running if not r["MotorFeedback"]]
        assert on and off, scenario
        assert all(value == 0.0 for value in off), scenario
        assert all(abs(value - HEALTHY_CURRENT) < 5 * NOISE_SD for value in on), scenario


def test_motor_current_noise_is_seeded_and_small():
    values = [sample(tick, "fault")["MotorCurrent"] for tick in range(2000) if sample(tick, "fault")["MotorFeedback"]]
    assert values == [sample(tick, "fault")["MotorCurrent"] for tick in range(2000) if sample(tick, "fault")["MotorFeedback"]]
    assert len(set(values)) > len(values) // 2  # noise present, not a constant
    assert abs(statistics.fmean(values) - HEALTHY_CURRENT) < 4 * NOISE_SD / len(values) ** 0.5
    assert 0.8 * NOISE_SD < statistics.stdev(values) < 1.2 * NOISE_SD


def test_code_parameter_table_equals_the_committed_doc_table():
    section = DOC.read_text().split("## 4. Parameter table")[1].split("\n## ")[0]
    rows = re.findall(r"^\| `(\w+)` \| ([0-9.]+)", section, re.M)
    assert len(rows) == 18
    assert MOTOR == {name: float(value) for name, value in rows}


def latest(url, signal):
    row = next((row for row in evidence(url)["latest"] if row["signal"] == signal), None)
    return row and json.loads(row["value_json"])


async def test_collector_stores_motor_current_and_dashboard_shows_its_zero_amp_stop_value(tmp_path, endpoint):
    path = tmp_path / "current.sqlite"
    stop = asyncio.Event()
    async with conveyor(endpoint, scenario="fault") as nodes:
        task = asyncio.create_task(collect(path, endpoint, stop=stop))
        try:
            with dashboard(path) as url:
                await eventually(lambda: latest(url, "MotorCurrent") is not None)
                assert abs(latest(url, "MotorCurrent") - HEALTHY_CURRENT) < 5 * NOISE_SD
                await update(nodes, 6, scenario="fault")  # the fault scenario's stop: motor feedback false
                await eventually(lambda: latest(url, "MotorFeedback") is False and latest(url, "MotorCurrent") == 0.0)
                await update(nodes, 8, scenario="fault")
                await eventually(lambda: latest(url, "MotorFeedback") is True and latest(url, "MotorCurrent") > 0.5)
                source = evidence(url)["investigation"]["sources"][0]
                currents = [json.loads(row["value_json"]) for row in source["observations"]
                            if row["signal"] == "MotorCurrent"]
                assert 0.0 in currents and len(currents) >= 3
        finally:
            stop.set()
            await asyncio.wait_for(task, 8)


def test_evidence_page_labels_motor_current_in_amperes(tmp_path):
    with dashboard(tmp_path / "missing.sqlite") as url:
        with urlopen(url + "/evidence") as response:
            page = response.read().decode()
    assert "MotorCurrent:'Motor current'" in page
    assert "MotorCurrent:'A'" in page
