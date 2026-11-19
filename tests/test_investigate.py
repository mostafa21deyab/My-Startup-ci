"""Investigate read model, read through the public /api/investigate endpoint on retained evidence.

One machine and one change time open a ±10 min window of lanes: reported state segments, fault code changes and
gaps (with kind and side). Fixtures and the pinned clock come from tests/test_live_board.py.
"""

import json
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen

import pytest

from embodiq.robot_store import HOST_CONNECTED, HOST_STOPPED, ROBOT_DEATH
from embodiq.store import Store
from test_combined_timeline import observe
from test_dashboard import dashboard
from test_live_board import CONVEYOR_ENDPOINT, RUNNING_BOTH, Clock, diagnose, record


def investigate(url, machine, at, **extra):
    with urlopen(url + "/api/investigate?" + urlencode({"machine": machine, "at": at, **extra})) as response:
        return json.load(response)


def segments(lane, *keys):
    return [tuple(item[key] for key in ("start", "end", *keys)) for item in lane]


def fault_then_robot_death(path, clock):
    """Conveyor Faulted 31 for 1 s (10:00:05–10:00:06); robot idle at 10:00:03, then its death at 10:00:07."""
    record(path, clock,
           conveyor=[("2026-11-05T10:00:01+00:00", "Running", True), ("2026-11-05T10:00:01+00:00", "FaultCode", 0),
                     ("2026-11-05T10:00:05+00:00", "FaultCode", 31), ("2026-11-05T10:00:06+00:00", "FaultCode", 0)],
           robot=[("2026-11-05T10:00:01+00:00", "picking", 0), ("2026-11-05T10:00:03+00:00", "idle", 0)])
    diagnose(path, clock, "2026-11-05T10:00:07+00:00", conveyor=["collector_heartbeat"], robot=[ROBOT_DEATH])
    clock.at("2026-11-05T10:00:10+00:00")


def test_a_fault_change_opens_ten_minutes_each_side_with_state_and_fault_code_lanes(tmp_path, monkeypatch):
    path = tmp_path / "evidence.sqlite"
    fault_then_robot_death(path, Clock(monkeypatch, "2026-11-05T10:00:00+00:00"))
    with dashboard(path) as url:
        view = investigate(url, "sim", "2026-11-05T10:00:05+00:00")
    assert view["status"] == "ok"
    assert (view["generated_at"], view["time_zone"]) == ("2026-11-05T10:00:10+00:00", "UTC")
    assert view["window"] == {"start": "2026-11-05T09:50:05+00:00", "end": "2026-11-05T10:10:05+00:00",
                              "minutes": 10, "received_until": "2026-11-05T10:00:10+00:00"}
    assert view["selected"] == {"machine": "sim", "at": "2026-11-05T10:00:05+00:00", "state": "Faulted",
                                "fault_code": 31, "label": "Faulted 31 · still reports running"}
    assert (view["machine"]["id"], view["machine"]["source_label"], view["machine"]["area"]) == (
        "sim", "Conveyor · OPC UA", "Unassigned")
    lanes = view["lanes"]
    assert segments(lanes["reported_state"], "state") == [
        ("2026-11-05T10:00:01+00:00", "2026-11-05T10:00:05+00:00", "Running"),
        ("2026-11-05T10:00:05+00:00", "2026-11-05T10:00:06+00:00", "Faulted"),
        ("2026-11-05T10:00:06+00:00", "2026-11-05T10:00:10+00:00", "Running")]
    assert segments(lanes["fault_code"], "fault_code") == [
        ("2026-11-05T10:00:01+00:00", "2026-11-05T10:00:05+00:00", 0),
        ("2026-11-05T10:00:05+00:00", "2026-11-05T10:00:06+00:00", 31),
        ("2026-11-05T10:00:06+00:00", "2026-11-05T10:00:10+00:00", 0)]
    assert lanes["gaps"] == []


def test_a_robot_death_is_a_machine_side_gap_and_our_outage_is_a_collector_side_gap(tmp_path, monkeypatch):
    death, outage = tmp_path / "death.sqlite", tmp_path / "outage.sqlite"
    clock = Clock(monkeypatch, "2026-11-05T10:00:00+00:00")
    fault_then_robot_death(death, clock)
    with dashboard(death) as url:
        view = investigate(url, "robot-sim", "2026-11-05T10:00:07+00:00")
    assert (view["selected"]["state"], view["selected"]["label"]) == ("Silent", "Silent")
    assert view["machine"]["reporting_status"] == "Silent" and view["machine"]["stale"] is True
    assert view["lanes"]["gaps"] == [{
        "start": "2026-11-05T10:00:07+00:00", "end": "2026-11-05T10:00:10+00:00",
        "began_at": "2026-11-05T10:00:07+00:00", "open": True, "side": "machine", "kind": "robot_death",
        "label": "Silent"}]
    assert segments(view["lanes"]["fault_code"], "fault_code") == [
        ("2026-11-05T10:00:01+00:00", "2026-11-05T10:00:07+00:00", 0)]  # not known while Silent

    record(outage, clock.at("2026-11-05T10:00:00+00:00"), **RUNNING_BOTH)
    diagnose(outage, clock, "2026-11-05T10:00:03+00:00", conveyor=["collector_stopped"], robot=[HOST_STOPPED])
    diagnose(outage, clock, "2026-11-05T10:00:08+00:00", conveyor=["collector_started", "connection_started"])
    diagnose(outage, clock, "2026-11-05T10:00:09+00:00", conveyor=["subscribed", "collector_heartbeat"],
             robot=[HOST_CONNECTED])
    store = Store(outage)
    observe(store, "FaultCode", 31, "2026-11-05T10:00:10+00:00")
    store.close()
    clock.at("2026-11-05T10:00:12+00:00")
    with dashboard(outage) as url:
        view = investigate(url, "sim", "2026-11-05T10:00:10+00:00")
        robot = investigate(url, "robot-sim", "2026-11-05T10:00:03+00:00")
    assert segments(view["lanes"]["reported_state"], "state") == [
        ("2026-11-05T10:00:01+00:00", "2026-11-05T10:00:03+00:00", "Running"),
        ("2026-11-05T10:00:03+00:00", "2026-11-05T10:00:09+00:00", "Not listening"),
        ("2026-11-05T10:00:09+00:00", "2026-11-05T10:00:10+00:00", "Running"),
        ("2026-11-05T10:00:10+00:00", "2026-11-05T10:00:12+00:00", "Faulted")]
    assert view["lanes"]["gaps"] == [{
        "start": "2026-11-05T10:00:03+00:00", "end": "2026-11-05T10:00:09+00:00",
        "began_at": "2026-11-05T10:00:03+00:00", "open": False, "side": "collector", "kind": "not_listening",
        "label": "Embodiq not listening 10:00:03–10:00:09"}]
    assert segments(view["lanes"]["fault_code"], "fault_code") == [
        ("2026-11-05T10:00:01+00:00", "2026-11-05T10:00:03+00:00", 0),
        ("2026-11-05T10:00:09+00:00", "2026-11-05T10:00:10+00:00", 0),
        ("2026-11-05T10:00:10+00:00", "2026-11-05T10:00:12+00:00", 31)]
    assert [(g["side"], g["kind"], g["end"]) for g in robot["lanes"]["gaps"]] == [
        ("collector", "not_listening", "2026-11-05T10:00:09+00:00")]
    assert robot["selected"]["state"] == "Not listening"


def error(url, query):
    with pytest.raises(HTTPError) as caught:
        urlopen(url + "/api/investigate?" + query)
    return caught.value.code, json.load(caught.value)["error"]


def test_bad_parameters_unknown_machine_or_change_starting_and_unavailable_database_are_distinct(
        tmp_path, monkeypatch):
    path, missing, broken = tmp_path / "evidence.sqlite", tmp_path / "missing", tmp_path / "broken"
    fault_then_robot_death(path, Clock(monkeypatch, "2026-11-05T10:00:00+00:00"))
    broken.write_bytes(b"not a database, " * 64)
    at = "at=2026-11-05T10%3A00%3A05%2B00%3A00"
    with dashboard(path) as url:
        for query in ("machine=sim", at, "machine=&" + at, "machine=sim&at=yesterday",
                      "machine=sim&at=2026-11-05T10:00:05", "machine=sim&" + at + "&minutes=5"):
            assert error(url, query)[0] == 400, query
        assert error(url, "machine=nope&" + at) == (404, "Machine nope not found")
        assert error(url, "machine=sim&at=2026-11-05T10%3A00%3A04%2B00%3A00") == (
            404, "No change of sim at 2026-11-05T10:00:04+00:00")
        assert investigate(url, "sim", "2026-11-05T10:00:05Z")["selected"]["at"] == "2026-11-05T10:00:05+00:00"
    with dashboard(missing) as url:
        view = investigate(url, "sim", "2026-11-05T10:00:05+00:00")
    assert (view["status"], view["selected"], view["lanes"]) == ("starting", None, {})
    assert not missing.exists()
    with dashboard(broken) as url:
        assert error(url, "machine=sim&" + at) == (503, "Evidence database unavailable")
