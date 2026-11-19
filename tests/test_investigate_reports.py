"""Late reports, raw reports and truncation in Investigate, read through /api/investigate and
/api/investigate/reports on retained evidence. Fixtures and the pinned clock come from tests/test_live_board.py.
"""

import json
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen

import pytest

from embodiq.robot_store import HOST_CONNECTED, HOST_STOPPED, RobotStore
from embodiq.store import Store
from test_combined_timeline import observe, robot_report
from test_dashboard import dashboard
from test_investigate import investigate
from test_live_board import RUNNING_BOTH, Clock, diagnose, record


def held_reports_after_our_outage(path, clock):
    """Both collectors stopped 10:00:03–10:00:09. The robot held two reports it claims are from 10:00:04 and
    10:00:06; they arrived late at 10:00:10. A live robot report arrived 10:00:11. Now is 10:00:12."""
    record(path, clock, **RUNNING_BOTH)
    diagnose(path, clock, "2026-11-05T10:00:03+00:00", conveyor=["collector_stopped"], robot=[HOST_STOPPED])
    diagnose(path, clock, "2026-11-05T10:00:08+00:00", conveyor=["collector_started", "connection_started"])
    diagnose(path, clock, "2026-11-05T10:00:09+00:00", conveyor=["subscribed", "collector_heartbeat"],
             robot=[HOST_CONNECTED])
    robots = RobotStore(path)
    for claimed in ("2026-11-05T10:00:04.000+00:00", "2026-11-05T10:00:06.000+00:00"):
        robot_report(robots, "2026-11-05T10:00:10+00:00", "picking", 0, asserted=claimed, historical=True)
    robot_report(robots, "2026-11-05T10:00:11+00:00", "picking", 0, asserted="2026-11-05T10:00:10.900+00:00")
    robots.close()
    clock.at("2026-11-05T10:00:12+00:00")


def test_late_reports_keep_claimed_and_received_times_and_the_gap_stays(tmp_path, monkeypatch):
    path = tmp_path / "evidence.sqlite"
    held_reports_after_our_outage(path, Clock(monkeypatch, "2026-11-05T10:00:00+00:00"))
    with dashboard(path) as url:
        robot = investigate(url, "robot-sim", "2026-11-05T10:00:03+00:00")
        conveyor = investigate(url, "sim", "2026-11-05T10:00:01+00:00")
    late = robot["lanes"]["late_reports"]
    assert [(r["claimed_time"], r["received_at"], r["label"]) for r in late] == [
        ("2026-11-05T10:00:04.000+00:00", "2026-11-05T10:00:10+00:00", "time not verified, arrived 10:00:10"),
        ("2026-11-05T10:00:06.000+00:00", "2026-11-05T10:00:10+00:00", "time not verified, arrived 10:00:10")]
    assert all(r["inspect"] == f"/api/robot-reports/{r['id']}" for r in late)
    # The gap is still there, whole, under the late reports.
    assert [(g["start"], g["end"], g["side"]) for g in robot["lanes"]["gaps"]] == [
        ("2026-11-05T10:00:03+00:00", "2026-11-05T10:00:09+00:00", "collector")]
    assert [s["state"] for s in robot["lanes"]["reported_state"]] == ["Running", "Not listening", "Running"]
    assert conveyor["lanes"]["late_reports"] == []


def rows(reports, *keys):
    return [tuple(row[key] for key in keys) for row in reports["reports"]]


def test_raw_reports_keep_received_and_claimed_time_apart_and_mark_late_reports(tmp_path, monkeypatch):
    path = tmp_path / "evidence.sqlite"
    held_reports_after_our_outage(path, Clock(monkeypatch, "2026-11-05T10:00:00+00:00"))
    with dashboard(path) as url:
        robot = investigate(url, "robot-sim", "2026-11-05T10:00:03+00:00")["reports"]
        conveyor = investigate(url, "sim", "2026-11-05T10:00:01+00:00")["reports"]
    assert (robot["limit"], robot["truncated"], robot["more"]) == (500, False, None)
    assert rows(robot, "received_at", "summary", "claimed_time", "late") == [
        ("2026-11-05T10:00:11+00:00", 'Mode = "picking", FaultCode = 0', "2026-11-05T10:00:10.900+00:00", False),
        ("2026-11-05T10:00:10+00:00", 'Mode = "picking", FaultCode = 0', "2026-11-05T10:00:06.000+00:00", True),
        ("2026-11-05T10:00:10+00:00", 'Mode = "picking", FaultCode = 0', "2026-11-05T10:00:04.000+00:00", True),
        ("2026-11-05T10:00:01+00:00", 'Mode = "picking", FaultCode = 0', "2020-01-01T00:00:00.000+00:00", False)]
    assert {row["claimed_time_basis"] for row in robot["reports"]} == {"unverified publisher-asserted"}
    assert {row["quality"] for row in robot["reports"]} == {None}
    assert all(row["inspect"] == f"/api/robot-reports/{row['id']}" for row in robot["reports"])
    assert rows(conveyor, "received_at", "summary", "claimed_time", "claimed_time_basis", "quality", "late") == [
        ("2026-11-05T10:00:01+00:00", "FaultCode = 0", None, "OPC UA source timestamp", "Good", False),
        ("2026-11-05T10:00:01+00:00", "Running = true", None, "OPC UA source timestamp", "Good", False)]
    assert all(row["inspect"] == f"/api/observations/{row['id']}" for row in conveyor["reports"])


def busy_conveyor(path, clock, readings=503):
    """The conveyor ran from 10:00:01 and sent a temperature reading every 0.1 s after it. Now is 10:01:00."""
    record(path, clock, **RUNNING_BOTH)
    store = Store(path)
    for n in range(readings):
        observe(store, "MotorTemperature", 38.0, f"2026-11-05T10:00:{2 + n // 10:02d}.{n % 10}00000+00:00")
    store.close()
    diagnose(path, clock, "2026-11-05T10:00:59+00:00", conveyor=["collector_heartbeat"])
    clock.at("2026-11-05T10:01:00+00:00")


def get(url, link):
    with urlopen(url + link) as response:
        return json.load(response)


def test_a_cut_window_is_a_truncation_flag_not_a_gap_and_load_more_fetches_the_older_reports(tmp_path, monkeypatch):
    path = tmp_path / "evidence.sqlite"
    busy_conveyor(path, Clock(monkeypatch, "2026-11-05T10:00:00+00:00"))
    with dashboard(path) as url:
        view = investigate(url, "sim", "2026-11-05T10:00:01+00:00")
        first = view["reports"]
        assert (len(first["reports"]), first["truncated"]) == (500, True)
        assert first["reports"][0]["received_at"] == "2026-11-05T10:00:52.200000+00:00"
        assert first["reports"][-1]["received_at"] == "2026-11-05T10:00:02.300000+00:00"
        assert first["more"].startswith("/api/investigate/reports?")
        assert view["lanes"]["gaps"] == []  # truncation is a flag, never a gap
        assert [s["state"] for s in view["lanes"]["reported_state"]] == ["Running"]
        older = get(url, first["more"])
    assert rows(older, "received_at", "summary") == [
        ("2026-11-05T10:00:02.200000+00:00", "MotorTemperature = 38.0"),
        ("2026-11-05T10:00:02.100000+00:00", "MotorTemperature = 38.0"),
        ("2026-11-05T10:00:02.000000+00:00", "MotorTemperature = 38.0"),
        ("2026-11-05T10:00:01+00:00", "FaultCode = 0"),
        ("2026-11-05T10:00:01+00:00", "Running = true")]
    assert (older["limit"], older["truncated"], older["more"]) == (500, False, None)
    ids = [row["id"] for row in first["reports"] + older["reports"]]
    assert len(set(ids)) == len(ids) == 505


def test_load_more_rejects_bad_parameters_and_unknown_changes(tmp_path, monkeypatch):
    path = tmp_path / "evidence.sqlite"
    held_reports_after_our_outage(path, Clock(monkeypatch, "2026-11-05T10:00:00+00:00"))
    at = urlencode({"at": "2026-11-05T10:00:03+00:00"})
    with dashboard(path) as url:
        for query in ("machine=robot-sim&" + at, "machine=robot-sim&before=1", "machine=robot-sim&before=x&" + at,
                      "machine=robot-sim&before=1&minutes=5&" + at):
            with pytest.raises(HTTPError) as caught:
                urlopen(url + "/api/investigate/reports?" + query)
            assert caught.value.code == 400, query
        with pytest.raises(HTTPError) as caught:
            urlopen(url + "/api/investigate/reports?machine=nope&before=1&" + at)
        assert caught.value.code == 404
