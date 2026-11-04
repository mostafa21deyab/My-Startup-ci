"""Robot coverage gaps, safe rebirth recovery and the publish gate, through a real broker and the public API."""

import json
import time
from urllib.request import Request, urlopen

from asyncua import ua

from embodiq.simulator import NAMESPACE
from embodiq.store import Store
from test_dashboard import dashboard
from test_robot_reports import (HOST, broker, embodiq, evidence, free_port, publish_as_robot, robot, running,
                                wait_until)  # noqa: F401  (broker is a fixture)


def recorder(path, broker_address, *args):
    process = embodiq("collect-mqtt", "--broker", broker_address, "--source", "robot-sim", "--db", str(path),
                      "--reorder-timeout", "0.5", *HOST, *args)
    line = process.stdout.readline()
    assert "Subscribed" in line, line + process.stderr.read()
    return running(process)


def kinds(data):
    return [row["kind"] for row in data["robot_coverage"]["diagnostics"]]


def test_robot_death_is_a_robot_only_gap_not_a_fault_and_conveyor_coverage_is_unaffected(tmp_path, broker):
    """Spec tests 2 and 6. tck-id-operational-behavior-edge-node-intentional-offline / host death handling:
    an NDEATH (here the broker-sent Will after an abrupt dropout) closes the robot's coverage."""
    path = tmp_path / "evidence.sqlite"
    conveyor = Store(path)
    conveyor.observe("conveyor-sim", "opc.tcp://127.0.0.1:4840/embodiq/conveyor", NAMESPACE, "Running", "Running",
                     ua.DataValue(ua.Variant(True), ua.StatusCode(0)))
    conveyor.diagnostic("conveyor-sim", "opc.tcp://127.0.0.1:4840/embodiq/conveyor", "subscribed", "Subscribed")
    conveyor.close()
    with recorder(path, broker):
        robot(broker, "--scenario", "dropout", "--ticks", "4", "--period", "0.1")
        with dashboard(path) as url:
            data = wait_until(lambda: (lambda d: len(d["robot_coverage"]["gaps"]) == 2 and d)(evidence(url)))
            with urlopen(Request(url + "/api/incidents")) as response:
                token = json.load(response)["write_token"]
            sync = Request(url + "/api/incidents/sync", data=b"{}", method="POST",
                           headers={"Content-Type": "application/json", "X-Embodiq-Token": token})
            with urlopen(sync) as response:
                incidents = json.load(response)["incidents"]
    found = list(reversed(kinds(data)))  # oldest first
    assert found[:6] == ["mqtt_host_connected", "mqtt_robot_birth", "mqtt_robot_death", "mqtt_stale_marked",
                         "mqtt_robot_birth", "mqtt_observed_recovery"]
    # The dropout gap closed on the new birth; the robot's final intentional NDEATH opens another.
    dropout, final = data["robot_coverage"]["gaps"]
    for gap in (dropout, final):
        assert gap["scope"] == "robot" and gap["cause"] == "robot_death"
        assert gap["edge_node"] == "embodiq-demo/robot-cell-1"
        assert gap["machine_state"] == "unknown"
    assert not dropout["open"] and dropout["closed_by"] == "mqtt_observed_recovery"
    assert final["open"] and final["end"] is None
    stale = next(row for row in data["robot_coverage"]["diagnostics"] if row["kind"] == "mqtt_stale_marked")
    assert set(stale["facts"]["metrics"]) == {"Mode", "FaultCode", "PickCount"}
    # Offline is not broken: no fault or stopped assessment, and no robot rows leak into conveyor coverage.
    assert all(row["endpoint"].startswith("opc.tcp://") for row in data["diagnostics"])
    assert [s["source"] for s in data["investigation"]["sources"]] == ["conveyor-sim"]
    assert data["investigation"]["sources"][0]["gaps"] == []
    assert [s["source"] for s in data["live"]["sources"]] == ["conveyor-sim"]
    assert incidents == []
    assert data["outgoing_publications"] == []


def test_persisting_sequence_gap_gets_exactly_one_rebirth_confirmed_by_a_new_birth(tmp_path, broker):
    """Spec test 3. tck-id-operational-behavior-edge-node-birth-sequence-reorder and
    tck-id-operational-behavior-host-reordering-rebirth: a seq gap past the reorder timeout -> one NCMD rebirth."""
    path = tmp_path / "evidence.sqlite"
    with recorder(path, broker, "--allow-publish", "rebirth"):
        robot(broker, "--scenario", "skip_seq", "--ticks", "14", "--period", "0.1")
        with dashboard(path) as url:
            data = wait_until(lambda: (lambda d: "mqtt_observed_recovery" in kinds(d) and d)(evidence(url)))
    found = list(reversed(kinds(data)))
    assert found[:5] == ["mqtt_host_connected", "mqtt_robot_birth", "mqtt_sequence_gap", "mqtt_rebirth_requested",
                         "mqtt_robot_birth"]
    assert found[5] == "mqtt_observed_recovery"
    seq_gap = next(row for row in data["robot_coverage"]["diagnostics"] if row["kind"] == "mqtt_sequence_gap")
    assert (seq_gap["facts"]["expected_seq"], seq_gap["facts"]["received_seq"]) == (3, 4)
    [publication] = data["outgoing_publications"]
    assert publication["topic"] == "spBv1.0/embodiq-demo/NCMD/robot-cell-1"
    assert publication["kind"] == "rebirth" and publication["decision"] == "allowed"
    assert publication["reason"].startswith("Sequence gap persisted")
    assert publication["outcome"] == "confirmed" and publication["confirmed_at"]
    births = [r for r in data["robot_reports"] if r["message_type"] == "NBIRTH"]
    assert publication["confirmed_by_report_id"] == births[0]["id"]  # the newest birth
    assert publication["attempted_at"] < publication["confirmed_at"]
    gap = data["robot_coverage"]["gaps"][0]
    assert (gap["cause"], gap["open"], gap["closed_by"]) == ("sequence_gap", False, "mqtt_observed_recovery")
    # Our own NCMD is not recorded as a robot report (MQTT 5 No Local subscription).
    assert not [r for r in data["robot_reports"] if r["message_type"] == "NCMD"]


def test_rebirth_is_refused_and_recorded_when_the_allowlist_is_empty_by_default(tmp_path, broker):
    """Spec test 7 (default-deny): without configuration nothing is published, but the attempt is recorded."""
    path = tmp_path / "evidence.sqlite"
    with recorder(path, broker):
        robot(broker, "--scenario", "skip_seq", "--ticks", "10", "--period", "0.1")
        with dashboard(path) as url:
            data = wait_until(lambda: (lambda d: d["outgoing_publications"] and d)(evidence(url)))
            time.sleep(0.5)
            data = evidence(url)
    [publication] = data["outgoing_publications"]
    assert publication["decision"] == "refused" and publication["outcome"] == "not_sent"
    assert "allowlist" in publication["refusal_reason"]
    assert "mqtt_rebirth_refused" in kinds(data) and "mqtt_observed_recovery" not in kinds(data)
    assert data["robot_coverage"]["gaps"][0]["cause"] == "sequence_gap"
