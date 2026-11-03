"""Persisted incident behavior through the public local HTTP application."""
from contextlib import contextmanager
import json
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from asyncua import ua
import pytest

from embodiq.dashboard import make_server
from embodiq.simulator import NAMESPACE
from embodiq.store import Store


@contextmanager
def application(path, workflow, **options):
    server = make_server(path, 0, workflow_path=workflow, **options)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def get(url, route="/api/incidents"):
    with urlopen(url + route) as response:
        return json.load(response)


def post(url, route, body):
    token = get(url)["write_token"]
    request = Request(url + route, json.dumps(body).encode(),
                      {"Content-Type": "application/json", "X-Embodiq-Token": token,
                       "Origin": url}, method="POST")
    with urlopen(request) as response:
        return json.load(response)


def report(store, value, source="line-a", session="one", at="2026-11-02T10:00:00+00:00", signal="FaultCode"):
    store.observe(source, "local", NAMESPACE, signal, signal,
                  ua.DataValue(ua.Variant(value)), at, session_id=session)


def test_history_sync_is_explicit_bounded_idempotent_and_survives_reopen(tmp_path):
    path, workflow = tmp_path / "evidence.sqlite", tmp_path / "workflow.sqlite"
    store = Store(path)
    report(store, 7)
    report(store, 7)
    report(store, 0)
    report(store, 7)
    report(store, False, source="line-b", signal="Running")
    store.close()
    before = path.read_bytes()
    with application(path, workflow) as url:
        assert get(url)["incidents"] == []
        assert not workflow.exists()
        first = post(url, "/api/incidents/sync", {"limit": 2})
        assert first["sync"]["more"] is True
        assert len(first["incidents"]) == 1
        post(url, "/api/incidents/sync", {"limit": 2})
        result = post(url, "/api/incidents/sync", {"limit": 2})
        ids = {item["id"] for item in result["incidents"]}
        assert len(ids) == 2
        assert all(item["origin"] == "recorded" for item in result["incidents"])
        assert result["notifications"] == []
        assert result["incidents"][0]["source"] == "line-a"
        assert {item["recovery"] for item in result["incidents"]} == {"reported", "unconfirmed"}
        assert {item["id"] for item in post(url, "/api/incidents/sync", {})["incidents"]} == ids
    with application(path, workflow) as url:
        assert {item["id"] for item in get(url)["incidents"]} == ids
        assert len(post(url, "/api/incidents/sync", {})["incidents"]) == 2
    assert path.read_bytes() == before


def test_fresh_facts_notify_multiple_stakeholders_and_team_actions_conflict_visibly(tmp_path):
    from embodiq.store import utc_now
    path, workflow = tmp_path / "evidence.sqlite", tmp_path / "workflow.sqlite"
    config = {"assets": [{"source": "line-a", "endpoint": "local", "name": "Demo conveyor",
                           "location": "Demo receiving", "demo": True, "response_team": "Conveyor response",
                           "stakeholders": ["Operators", "Maintenance"]}]}
    store = Store(path)
    report(store, 4, at=utc_now())  # Even fresh-looking imported reports are history.
    with application(path, workflow, workspace_config=config) as url:
        imported = post(url, "/api/incidents/sync", {})
        assert imported["notifications"] == []
        report(store, 0, at=utc_now())
        store.diagnostic("line-a", "local", "subscribed", "Monitoring", session_id="one")
        store.diagnostic("line-a", "local", "collector_heartbeat", "Monitored", session_id="one")
        report(store, 9, at=utc_now())
        synced = post(url, "/api/incidents/sync", {})
        incident = next(item for item in synced["incidents"] if item["origin"] == "live")
        assert incident["asset_name"] == "Demo conveyor"
        assert incident["response_team"] == "Conveyor response"
        assert incident["automatic_eligible"] is True
        notifications = synced["notifications"]
        assert {item["recipient"] for item in notifications} == {"Operators", "Maintenance"}
        assert all(item["asset_name"] == "Demo conveyor" and item["location"] == "Demo receiving" for item in notifications)
        assert all(item["incident_id"] == incident["id"] and "Physical cause is unresolved" in item["summary"] for item in notifications)
        acknowledged = post(url, f"/api/incidents/{incident['id']}/transition",
                            {"version": incident["version"], "actor": "Operator Ada", "status": "acknowledged"})
        assert acknowledged["status"] == "acknowledged"
        with pytest.raises(HTTPError) as conflict:
            post(url, f"/api/incidents/{incident['id']}/transition",
                 {"version": incident["version"], "actor": "Technician Bo", "status": "resolved", "note": "Checked"})
        assert conflict.value.code == 409
        with pytest.raises(HTTPError) as missing_note:
            post(url, f"/api/incidents/{incident['id']}/transition",
                 {"version": acknowledged["version"], "actor": "Technician Bo", "status": "resolved"})
        assert missing_note.value.code == 400
        resolved = post(url, f"/api/incidents/{incident['id']}/transition",
                        {"version": acknowledged["version"], "actor": "Technician Bo", "status": "resolved", "note": "Team verified response"})
        assert resolved["recovery"] == "unconfirmed"
        report(store, 0, at=utc_now())
        post(url, "/api/incidents/sync", {})
        detail = get(url, f"/api/incidents/{incident['id']}")
        assert (detail["status"], detail["recovery"]) == ("resolved", "reported")
        assert {item["actor"] for item in detail["activity"]} >= {"Operator Ada", "Technician Bo", "Evidence sync"}
        notification = notifications[0]
        read = post(url, f"/api/notifications/{notification['id']}/read",
                    {"version": notification["version"], "actor": "Technician Bo"})
        assert read["read_at"] and read["read_by"] == "Technician Bo"
        assert len(post(url, "/api/incidents/sync", {})["notifications"]) == 2
    store.close()
    with application(path, workflow, workspace_config=config) as url:
        assert get(url, f"/api/incidents/{incident['id']}")["resolution_note"] == "Team verified response"
        assert sum(item["read_at"] is not None for item in get(url)["notifications"]) == 1


def test_gap_retries_sources_and_recovery_are_distinct_from_team_resolution(tmp_path, monkeypatch):
    import embodiq.store as storage
    path, workflow = tmp_path / "evidence.sqlite", tmp_path / "workflow.sqlite"
    clock = ["2026-11-02T10:00:00+00:00"]
    monkeypatch.setattr(storage, "utc_now", lambda: clock[0])
    store = Store(path)
    store.diagnostic("line-a", "local", "coverage_interrupted", "Connection lost", session_id="one")
    clock[0] = "2026-11-02T10:00:02+00:00"
    store.diagnostic("line-a", "local", "coverage_interrupted", "Retry", session_id="two")
    store.diagnostic("line-b", "local", "coverage_interrupted", "Other source", session_id="other")
    with application(path, workflow) as url:
        result = post(url, "/api/incidents/sync", {"limit": 1})
        while result["sync"]["more"]:
            result = post(url, "/api/incidents/sync", {"limit": 1})
        assert len(result["incidents"]) == 2
        line_a = next(item for item in result["incidents"] if item["source"] == "line-a")
        assert "unknown" in line_a["summary"]
        opening = get(url, line_a["references"][0]["url"])
        assert opening["kind"] == "diagnostic"
        assert opening["report"]["session_id"] == "one"
        assert opening["report"]["detail"] == "Connection lost"
        clock[0] = "2026-11-02T10:00:03+00:00"
        store.diagnostic("line-a", "local", "subscribed", "Restored", session_id="three")
        post(url, "/api/incidents/sync", {})
        recovered = get(url, f"/api/incidents/{line_a['id']}")
        assert (recovered["status"], recovered["recovery"]) == ("open", "reported")
        assert len(recovered["references"]) == 2
        assert "earlier gap remains unknown" in recovered["activity"][0]["note"]
    store.close()


def test_source_replacement_never_redirects_old_citations_even_at_same_path(tmp_path):
    import os
    import sqlite3
    path, workflow = tmp_path / "evidence.sqlite", tmp_path / "workflow.sqlite"
    store = Store(path)
    report(store, 7)
    store.close()
    with application(path, workflow) as url:
        incident = post(url, "/api/incidents/sync", {})["incidents"][0]
        ref = incident["references"][0]
        inspected = get(url, ref["url"])
        assert inspected["report"]["value_json"] == "7"
        assert inspected["report"]["decoded_datavalue"]["value_type"] == "Int64"
        assert inspected["report"]["decoded_datavalue"]["value"] == 7
        assert inspected["report"]["namespace_uri"] == NAMESPACE
        # Reuse the same row ID in place, without changing inode or path.
        with sqlite3.connect(path) as db:
            db.execute("UPDATE observations SET value_json='8' WHERE id=1")
        db.close()
        with pytest.raises(HTTPError) as changed:
            get(url, ref["url"])
        assert changed.value.code == 409
        with pytest.raises(HTTPError) as changed_sync:
            post(url, "/api/incidents/sync", {})
        assert changed_sync.value.code == 409
        # A replacement with the same observation ID must have its own generation.
        replacement = tmp_path / "replacement.sqlite"
        other = Store(replacement)
        report(other, 11, source="line-b")
        other.close()
        os.replace(replacement, path)
        with pytest.raises(HTTPError) as replaced:
            post(url, "/api/incidents/sync", {})
        assert replaced.value.code == 409
        result = post(url, "/api/incidents/sync", {"new_dataset": True})
        new = next(item for item in result["incidents"] if item["source"] == "line-b")
        assert new["dataset_id"] != incident["dataset_id"]
        assert new["origin"] == "recorded" and result["notifications"] == []
        assert get(url, new["references"][0]["url"])["report"]["value_json"] == "11"
        with pytest.raises(HTTPError) as old:
            get(url, ref["url"])
        assert old.value.code == 409


def test_declared_simulator_rules_keep_episode_state_across_small_sync_pages_and_reopen(tmp_path, monkeypatch):
    import embodiq.store as storage
    path, workflow = tmp_path / "evidence.sqlite", tmp_path / "workflow.sqlite"
    clock = ["2026-11-02T10:00:00+00:00"]
    monkeypatch.setattr(storage, "utc_now", lambda: clock[0])
    store = Store(path)
    for signal, value in (("Running", False), ("DownstreamAvailable", False), ("FaultCode", 0)):
        report(store, value, signal=signal)
    with application(path, workflow) as url:
        result = post(url, "/api/incidents/sync", {"limit": 1})
        while result["sync"]["more"]:
            result = post(url, "/api/incidents/sync", {"limit": 1})
        assert len(result["incidents"]) == 1
        downstream = result["incidents"][0]
        assert downstream["kind"] == "rule"
        assert "simulator rule" in downstream["title"]
        assert len(downstream["references"]) == 3
    clock[0] = "2026-11-02T10:00:01+00:00"
    for signal, value in (("DownstreamAvailable", True), ("RunCommand", True), ("MotorFeedback", False)):
        report(store, value, signal=signal, at=clock[0])
    clock[0] = "2026-11-02T10:00:03+00:00"
    store.diagnostic("line-a", "local", "collector_heartbeat", "Actual settling evidence", session_id="one")
    with application(path, workflow) as url:
        result = post(url, "/api/incidents/sync", {"limit": 1})
        while result["sync"]["more"]:
            result = post(url, "/api/incidents/sync", {"limit": 1})
        assert len(result["incidents"]) == 2
        mismatch = next(item for item in result["incidents"] if "mismatch" in item["title"])
        assert "physical cause" in mismatch["summary"].lower()
        assert any(ref["kind"] == "diagnostic" for ref in mismatch["references"])
        assert get(url, f"/api/incidents/{downstream['id']}")["recovery"] == "reported"
        assert len(post(url, "/api/incidents/sync", {})["incidents"]) == 2
    store.close()


def test_workflow_write_boundary_rejects_cross_origin_invalid_input_and_source_writes(tmp_path):
    path, workflow = tmp_path / "missing.sqlite", tmp_path / "workflow.sqlite"
    with application(path, workflow) as url:
        token = get(url)["write_token"]
        attempts = [
            ({"Content-Type": "application/json"}, b"{}", 403),
            ({"Content-Type": "application/json", "X-Embodiq-Token": token, "Origin": "https://other.test"}, b"{}", 403),
            ({"Content-Type": "text/plain", "X-Embodiq-Token": token}, b"{}", 415),
            ({"Content-Type": "application/json", "X-Embodiq-Token": token}, b"[]", 400),
            ({"Content-Type": "application/json", "X-Embodiq-Token": token}, b'{"limit":true}', 400),
            ({"Content-Type": "application/json", "X-Embodiq-Token": token}, b'{"path":"other"}', 400),
            ({"Content-Type": "application/json", "X-Embodiq-Token": token}, b" " * 16385, 413),
        ]
        for headers, body, code in attempts:
            with pytest.raises(HTTPError) as rejected:
                urlopen(Request(url + "/api/incidents/sync", body, headers, method="POST"))
            assert rejected.value.code == code
        for route in ("/api/evidence", "/api/observations/1", "/api/workspace"):
            with pytest.raises(HTTPError) as rejected:
                post(url, route, {})
            assert rejected.value.code == 501
        assert not path.exists() and not workflow.exists()


def test_excessively_nested_json_is_rejected_without_mutation_and_http_remains_usable(tmp_path):
    path, workflow = tmp_path / "missing.sqlite", tmp_path / "workflow.sqlite"
    with application(path, workflow) as url:
        token = get(url)["write_token"]
        # Valid JSON, 2411 bytes: decoding depth, rather than the body-size limit.
        nested = b'{"limit":' + b'[' * 1200 + b'0' + b']' * 1200 + b'}'
        request = Request(url + "/api/incidents/sync", nested,
                          {"Content-Type": "application/json", "X-Embodiq-Token": token,
                           "Origin": url}, method="POST")
        with pytest.raises(HTTPError) as rejected:
            urlopen(request)
        assert rejected.value.code == 400
        assert json.load(rejected.value)["error"]
        assert get(url)["incidents"] == []
        assert get(url, "/api/overview")["assets"] == []
        assert not path.exists() and not workflow.exists()


async def test_real_collector_fault_and_transport_gap_create_factual_local_notifications(tmp_path):
    import asyncio
    import socket
    from embodiq.collector import collect
    from embodiq.simulator import conveyor, update
    from test_investigation_transport import interruptible_link
    from test_observations import eventually

    path, workflow = tmp_path / "real.sqlite", tmp_path / "workflow.sqlite"
    Store(path).close()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        upstream_port = sock.getsockname()[1]
    stop = asyncio.Event()
    async with conveyor(f"opc.tcp://127.0.0.1:{upstream_port}/embodiq/") as nodes:
        async with interruptible_link(upstream_port) as (proxy_port, enable):
            endpoint = f"opc.tcp://127.0.0.1:{proxy_port}/embodiq/"
            config = {"assets": [{"source": "conveyor-sim", "endpoint": endpoint,
                       "response_team": "Demo shared team", "stakeholders": ["Operators", "Maintenance"], "demo": True}]}
            with application(path, workflow, workspace_config=config) as url:
                post(url, "/api/incidents/sync", {})
                task = asyncio.create_task(collect(path, endpoint, stop=stop))
                try:
                    await eventually(lambda: get(url, "/api/evidence")["live"]["sources"] and
                        get(url, "/api/evidence")["live"]["sources"][0]["machine"]["state"] == "running")
                    await update(nodes, 6)
                    await eventually(lambda: get(url, "/api/evidence")["live"]["sources"][0]["machine"]["state"] == "fault")
                    result = post(url, "/api/incidents/sync", {})
                    fault = next(item for item in result["incidents"] if item["kind"] == "fault")
                    assert fault["origin"] == "live"
                    assert get(url, fault["references"][0]["url"])["report"]["value_json"] == "42"
                    assert len(result["notifications"]) == 2
                    enable(False)
                    await eventually(lambda: any(row["kind"] == "coverage_interrupted" for row in get(url, "/api/evidence")["diagnostics"]))
                    result = post(url, "/api/incidents/sync", {})
                    gap = next(item for item in result["incidents"] if item["kind"] == "coverage")
                    assert "unknown" in gap["summary"] and gap["status"] == "open"
                    assert gap["origin"] == "live"
                    assert len(result["notifications"]) == 4
                    await update(nodes, 8)
                    enable(True)
                    await eventually(lambda: get(url, "/api/evidence")["live"]["sources"][0]["machine"]["state"] == "running")
                    post(url, "/api/incidents/sync", {})
                    assert get(url, f"/api/incidents/{gap['id']}")["recovery"] == "reported"
                    assert get(url, f"/api/incidents/{gap['id']}")["status"] == "open"
                    assert get(url, f"/api/incidents/{fault['id']}")["recovery"] == "reported"
                finally:
                    stop.set()
                    await asyncio.wait_for(task, 8)
    with application(path, workflow, workspace_config=config) as url:
        assert len(get(url)["incidents"]) == 2
        assert len(get(url)["notifications"]) == 4
