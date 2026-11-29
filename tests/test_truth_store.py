"""The injected-fault truth store: the experiment's ground truth, kept apart from evidence and the workflow store,
and readable (by the scorecard) only after the run has ended."""

import pytest

from embodiq.fault_scenarios import load_scenario
from embodiq.truth import RunStillLive, TruthStore, read_run


def test_injected_faults_are_unreadable_while_the_run_is_live_and_readable_after_it_ends(tmp_path):
    path = tmp_path / "truth.sqlite"
    scenario = load_scenario("air-leak")
    with TruthStore(path) as truth:
        run = truth.start_run(scenario, seed=45, run_seconds=60)
        fault = scenario["faults"][0]
        truth.fault_began(run, fault, machine_hours=10.0)
        with pytest.raises(RunStillLive):
            read_run(path)
        truth.end_run(run)
    result = read_run(path)
    assert result["scenario"]["name"] == "air-leak" and result["seed"] == 45 and result["run_seconds"] == 60
    assert result["ended_at"] is not None
    [injected] = result["injected_faults"]
    assert injected["id"] == "A1" and injected["cause"] == "A" and injected["station"] == "pusher"
    assert injected["component"] == "fitting P1-F2" and injected["known_cause"] == "pusher · fitting leak"
    assert injected["began_machine_hours"] == 10.0 and injected["began_at"]


def test_each_injected_fault_records_when_maintenance_repaired_it_if_it_did(tmp_path):
    path = tmp_path / "truth.sqlite"
    scenario = load_scenario("full-story")
    with TruthStore(path) as truth:
        run = truth.start_run(scenario, seed=47, run_seconds=60)
        first, second = scenario["faults"][:2]
        truth.fault_began(run, first, machine_hours=2.0)
        truth.fault_began(run, second, machine_hours=12.0)
        truth.fault_repaired(run, first["id"], machine_hours=10.6)
        truth.end_run(run)
    a1, b1 = read_run(path)["injected_faults"]
    assert (a1["id"], a1["repaired_machine_hours"]) == ("A1", 10.6) and a1["repaired_at"]
    assert (b1["id"], b1["repaired_machine_hours"], b1["repaired_at"]) == ("B1", None, None)
    assert b1["known_cause"] == "pusher · extended end sensor dead or shifted" and b1["params"]["mode"] == "dead"


def test_a_scheduled_fault_the_run_never_reached_is_not_reported_as_injected(tmp_path):
    path = tmp_path / "truth.sqlite"
    with TruthStore(path) as truth:
        run = truth.start_run(load_scenario("air-leak"), seed=45, run_seconds=60)
        truth.end_run(run)
    assert read_run(path)["injected_faults"] == []


def test_the_scorecard_reads_the_latest_ended_run(tmp_path):
    path = tmp_path / "truth.sqlite"
    with TruthStore(path) as truth:
        first = truth.start_run(load_scenario("healthy"), seed=1, run_seconds=60)
        truth.end_run(first)
        truth.start_run(load_scenario("air-leak"), seed=2, run_seconds=30)
    with pytest.raises(RunStillLive):
        read_run(path)  # the latest run never ended (the demo was killed): still treated as live
    assert read_run(path, run_id=first)["scenario"]["name"] == "healthy"
