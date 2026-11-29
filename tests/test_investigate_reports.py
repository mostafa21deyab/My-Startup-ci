"""Late reports, raw reports and truncation in Investigate, read through /api/investigate and
/api/investigate/reports on retained evidence. Fixtures and the pinned clock come from tests/test_live_board.py.
"""

import json
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen

import pytest

from embodiq.robot_store import RobotStore
from embodiq.store import Store
from test_combined_timeline import observe, robot_report
from test_dashboard import dashboard
from test_investigate import investigate
from test_live_board import RUNNING_BOTH, Clock, diagnose, our_outage, record


def held_reports_after_our_outage(path, clock):
    """Both collectors stopped 10:00:03–10:00:09. The robot held two reports it claims are from 10:00:04 and
    10:00:06; they arrived late at 10:00:10. A live robot report arrived 10:00:11. Now is 10:00:12."""
    our_outage(path, clock)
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


def test_every_late_mark_has_a_raw_row_even_when_it_arrived_after_the_window(tmp_path, monkeypatch):
    """The robot held a report it claims is from 10:00:05; it arrived at 10:15:00, after the ±10 min window of its
    10:00:01 change. Now is 10:16:00."""
    path = tmp_path / "evidence.sqlite"
    clock = Clock(monkeypatch, "2026-11-05T10:00:00+00:00")
    record(path, clock, **RUNNING_BOTH)
    robots = RobotStore(path)
    robot_report(robots, "2026-11-05T10:15:00+00:00", "picking", 0, asserted="2026-11-05T10:00:05.000+00:00",
                 historical=True)
    robots.close()
    diagnose(path, clock, "2026-11-05T10:15:59+00:00", conveyor=["collector_heartbeat"])
    clock.at("2026-11-05T10:16:00+00:00")
    with dashboard(path) as url:
        view = investigate(url, "robot-sim", "2026-11-05T10:00:01+00:00")
    late = view["lanes"]["late_reports"]
    assert [r["claimed_time"] for r in late] == ["2026-11-05T10:00:05.000+00:00"]
    raw = {row["id"]: row for row in view["reports"]["reports"]}
    assert set(raw) >= {r["id"] for r in late}, "every late mark has a raw row"
    row = raw[late[0]["id"]]
    assert (row["received_at"], row["claimed_time"], row["late"], row["claimed_time_note"]) == (
        "2026-11-05T10:15:00+00:00", "2026-11-05T10:00:05.000+00:00", True, "time not verified")


def test_too_many_late_reports_is_a_truncation_flag_not_a_gap(tmp_path, monkeypatch):
    path = tmp_path / "evidence.sqlite"
    clock = Clock(monkeypatch, "2026-11-05T10:00:00+00:00")
    record(path, clock, **RUNNING_BOTH)
    robots = RobotStore(path)
    for n in range(501):
        robot_report(robots, "2026-11-05T10:00:10+00:00", "picking", 0,
                     asserted=f"2026-11-05T10:00:{2 + n // 100:02d}.{n % 100:02d}0+00:00", historical=True)
    robots.close()
    clock.at("2026-11-05T10:00:12+00:00")
    with dashboard(path) as url:
        view = investigate(url, "robot-sim", "2026-11-05T10:00:01+00:00")
    assert len(view["lanes"]["late_reports"]) == 500
    assert (view["late_reports"]["limit"], view["late_reports"]["truncated"]) == (500, True)
    assert view["late_reports"]["notice"] == "Showing newest 500 late reports. Older late reports not shown."
    assert view["lanes"]["gaps"] == []


def test_raw_rows_carry_the_claimed_time_note_the_page_shows(tmp_path, monkeypatch):
    path = tmp_path / "evidence.sqlite"
    held_reports_after_our_outage(path, Clock(monkeypatch, "2026-11-05T10:00:00+00:00"))
    with dashboard(path) as url:
        robot = investigate(url, "robot-sim", "2026-11-05T10:00:03+00:00")
        conveyor = investigate(url, "sim", "2026-11-05T10:00:01+00:00")
    assert rows(robot["reports"], "late", "claimed_time_note")[:2] == [
        (False, "unverified publisher-asserted"), (True, "time not verified")]
    assert {row["claimed_time_note"] for row in conveyor["reports"]["reports"]} == {"source"}
    assert (robot["late_reports"]["truncated"], robot["late_reports"]["notice"]) == (False, None)
