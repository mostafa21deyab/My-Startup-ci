"""Seam 2 of #78: `embodiq demo --conveyor-scenario overheat`, the 60-second conveyor overheat story, observed
through its printed output and the demo's own dashboard HTTP API."""

import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import signal
import subprocess
import sys
import time
from urllib.request import urlopen

import pytest

from embodiq.overheat_demo import MomentMissed, overheat_demo

MOMENTS = ["Motor current up", "Temperature rising", "Fault code reported", "Conveyor Stopped"]
LINE = re.compile(r"^Moment (\d) of 4 \| (.+?) \| (.+?) \| source (\d\d:\d\d:\d\d\.\d{3}) UTC \| "
                  r"received (\d\d:\d\d:\d\d\.\d{3}) UTC \| (.+?) \| machine \+(\d+(?:\.\d+)?) min since the "
                  r"run began$")


def get(url, route):
    with urlopen(url + route, timeout=10) as response:
        return json.load(response)


def clock(iso):
    """An API time as the demo prints it: UTC time of day to the millisecond."""
    return datetime.fromisoformat(iso).astimezone(timezone.utc).strftime("%H:%M:%S.%f")[:-3]


def test_overheat_demo_prints_the_board_url_then_four_moments_in_order_as_the_dashboard_shows_them(tmp_path):
    output, errors = tmp_path / "demo.log", tmp_path / "demo-errors.log"
    with output.open("w") as out, errors.open("w") as err:
        started = time.monotonic()
        process = subprocess.Popen([sys.executable, "-m", "embodiq", "demo", "--conveyor-scenario", "overheat",
                                    "--duration", "120"], stdout=out, stderr=err)
        try:
            while "Moment 4 of 4" not in output.read_text():
                assert process.poll() is None, output.read_text() + errors.read_text()
                assert time.monotonic() - started < 90, output.read_text()
                time.sleep(0.1)
            story_seconds = time.monotonic() - started
            log = output.read_text()
            url = re.search(r"Conveyor overheat board: (http://127\.0\.0\.1:\d+)/", log)[1]
            final = get(url, "/api/evidence?limit=2000")
            process.send_signal(signal.SIGINT)  # Ctrl-C stops only this demo
            process.wait(timeout=20)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
    log, stderr = output.read_text(), errors.read_text()
    assert process.returncode == 0, stderr
    assert "Traceback" not in stderr

    lines = log.splitlines()
    board = next(i for i, line in enumerate(lines) if line.startswith("Conveyor overheat board: "))
    moments = [(i, LINE.match(line)) for i, line in enumerate(lines) if line.startswith("Moment ")]
    assert all(match for _, match in moments), [lines[i] for i, _ in moments]
    assert [match[2] for _, match in moments] == MOMENTS
    assert [match[1] for _, match in moments] == ["1", "2", "3", "4"]
    assert board < moments[0][0]
    # All four within 60 s of wall clock, counted from starting the command (start-up included).
    assert story_seconds < 60, story_seconds

    # Each printed time is one the dashboard API shows for that moment's report.
    rows = final["investigation"]["sources"][0]["observations"]
    shown = {(row["signal"], clock(row["source_timestamp"]), clock(row["received_at"])): json.loads(row["value_json"])
             for row in rows}
    printed = {match[2]: match for _, match in moments}
    for name, signal_name in zip(MOMENTS, ("MotorCurrent", "MotorTemperature", "FaultCode", "Running")):
        assert (signal_name, printed[name][4], printed[name][5]) in shown, (name, printed[name][0])
    fault = printed["Fault code reported"]
    assert shown[("FaultCode", fault[4], fault[5])] == 31
    assert shown[("Running", printed["Conveyor Stopped"][4], printed["Conveyor Stopped"][5])] is False
    current = printed["Motor current up"]
    assert shown[("MotorCurrent", current[4], current[5])] > 1.5  # 1.98 A at 1.5 × rated, from 0.92 A

    # Received times strictly in order; the gaps printed match them; machine time grows with the story.
    received = [datetime.strptime(match[5], "%H:%M:%S.%f") for _, match in moments]
    assert received == sorted(received) and received[2] < received[3]
    assert moments[0][1][6] == "first moment"
    for (_, match), before, after in zip(moments[1:], received, received[1:]):
        gap = float(re.fullmatch(r"gap \+(\d+\.\d) s", match[6])[1])
        assert abs(gap - (after - before).total_seconds()) <= 0.06
    machine = [float(match[7]) for _, match in moments]
    # Default settings, seed 0 (docs/conveyor-motor.md §5): current up on report 5 (the overload's first report,
    # known to this test only), the temperature on report 6, the trip on report 22, Stopped on report 23.
    assert machine == [5, 6, 22, 23]
    # Each rise line states its margin: 3 × the sensor sd.
    assert "margin 0.03 A (3 × sensor sd 0.01 A)" in printed["Motor current up"][3]
    assert "margin 0.9 °C (3 × sensor sd 0.3 °C)" in printed["Temperature rising"][3]
    # Live output never names or times the injected fault (ADR 0001; CODING_STANDARDS model rule 2).
    assert not re.search(r"inject|overload", log + stderr, re.I)
    assert not re.search(r"\breport 5\b", log + stderr)
    # Observations only: no cause stated (ADR 0001); "fault code", never "alarm".
    assert not re.search(r"\b(caus\w*|because|alarm|due to)\b", log, re.I)

    directory = Path(re.search(r"Demo stopped\. Retained data: (.+)", log)[1])
    assert (directory / "evidence.sqlite").exists()


async def test_a_moment_the_dashboard_does_not_show_before_its_deadline_stops_the_demo_with_a_typed_error(capsys):
    """At 1.0 × rated load the motor settles at 105 °C, below the 150 °C trip limit (docs/conveyor-motor.md §5),
    so the fault code never comes: the demo must fail on that moment, clearly, and keep its evidence. The
    overload starts at report 3 here, so the printout's silence about it is checked off the default too."""
    settings = {"overload_multiple": 1.0, "overload_start": 3}
    with pytest.raises(MomentMissed) as missed:
        await asyncio.wait_for(overheat_demo(None, asyncio.Event(), settings=settings, deadline=6), 60)
    assert missed.value.moment == "Fault code reported"
    assert str(missed.value).startswith('The dashboard API did not show "Fault code reported" within 6 s')
    log = capsys.readouterr().out
    assert [line.split(" | ")[1] for line in log.splitlines() if line.startswith("Moment ")] == [
        "Motor current up", "Temperature rising"]
    assert [line.split(" | ")[-1] for line in log.splitlines() if line.startswith("Moment ")] == [
        "machine +3 min since the run began", "machine +4 min since the run began"]
    for text in (log, str(missed.value)):
        assert not re.search(r"inject|overload", text, re.I)
        assert not re.search(r"\breport 3\b", text)
    directory = Path(re.search(r"Demo stopped\. Retained data: (.+)", log)[1])
    assert (directory / "evidence.sqlite").exists()
