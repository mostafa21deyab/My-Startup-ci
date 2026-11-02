"""Shared checklist behavior through the agreed public HTTP application."""
import json
from urllib.error import HTTPError

import pytest

from embodiq.store import Store
from test_incidents import application, get, post, report


def catalog_file(tmp_path):
    path = tmp_path / "procedures.json"
    catalog = {"procedures": [{
        "id": "fictional-conveyor-review", "version": "1", "title": "Fictional conveyor evidence review",
        "status": "approved", "fictional": True,
        "source": {"id": "demo-handbook", "title": "Fictional demo handbook", "section": "Review 1"},
        "applicability": {"source": "line-a", "endpoint": "local", "incident_kinds": ["fault"]},
        "steps": [{"id": "review-report", "section": "1.1", "instruction": "In this fictional demo, inspect the retained fault report."},
                  {"id": "record-unknowns", "section": "1.2", "instruction": "Record what the fictional source does not establish."}]
    }]}
    path.write_text(json.dumps(catalog))
    return path, catalog


CONFIG = {"assets": [{"source": "line-a", "endpoint": "local", "demo": True}]}


def test_team_creates_source_linked_snapshot_and_reopens_it(tmp_path):
    source, workflow = tmp_path / "evidence.sqlite", tmp_path / "workflow.sqlite"
    catalog, _ = catalog_file(tmp_path)
    store = Store(source)
    report(store, 7)
    store.close()
    before = source.read_bytes()
    with application(source, workflow, workspace_config=CONFIG, procedure_catalog=catalog) as url:
        incident = post(url, "/api/incidents/sync", {})["incidents"][0]
        route = f"/api/incidents/{incident['id']}"
        detail = get(url, route)
        plan = detail["response_plan"]
        assert plan["state"] == "ready"
        procedure = plan["applicable_procedures"][0]
        assert procedure["source"]["id"] == "demo-handbook"
        created = post(url, route + "/checklist", {
            "version": detail["version"], "actor": "Operator Ada", "procedure_id": procedure["id"],
            "procedure_version": "1", "source_signature": procedure["source_signature"]})
        checklist = created["response_plan"]["checklist"]
        assert checklist["procedure"]["version"] == "1"
        assert checklist["procedure"]["fictional"] is True
        assert [(step["id"], step["section"], step["state"]) for step in checklist["steps"]] == [
            ("review-report", "1.1", "pending"), ("record-unknowns", "1.2", "pending")]
        assert checklist["created_by"] == "Operator Ada" and checklist["created_at"]
        saved_id = checklist["id"]
        assert get(url, route + "/checklist/source")["source"]["id"] == "demo-handbook"
    with application(source, workflow, workspace_config=CONFIG, procedure_catalog=catalog) as url:
        reopened = get(url, route)["response_plan"]["checklist"]
        assert reopened["id"] == saved_id
        assert reopened["procedure"]["steps"][0]["instruction"].startswith("In this fictional demo")
    assert source.read_bytes() == before


def test_shared_step_progress_conflicts_and_never_resolves_incident(tmp_path):
    source, workflow = tmp_path / "evidence.sqlite", tmp_path / "workflow.sqlite"
    catalog, _ = catalog_file(tmp_path)
    store = Store(source)
    report(store, 7)
    store.close()
    with application(source, workflow, workspace_config=CONFIG, procedure_catalog=catalog) as url:
        incident = post(url, '/api/incidents/sync', {})['incidents'][0]
        route = f"/api/incidents/{incident['id']}"
        detail = get(url, route)
        procedure = detail['response_plan']['applicable_procedures'][0]
        detail = post(url, route + '/checklist', {'version': detail['version'], 'actor': 'Ada',
                      'procedure_id': procedure['id'], 'procedure_version': '1', 'source_signature': procedure['source_signature']})
        checklist = detail['response_plan']['checklist']
        change = route + '/checklist/steps/review-report'
        updated = post(url, change, {'version': checklist['version'], 'actor': 'Bo', 'state': 'in-progress'})
        shared = updated['response_plan']['checklist']
        assert shared['steps'][0]['state'] == 'in-progress'
        assert shared['steps'][0]['updated_by'] == 'Bo'
        with pytest.raises(HTTPError) as stale:
            post(url, change, {'version': checklist['version'], 'actor': 'Ada', 'state': 'complete'})
        assert stale.value.code == 409
        for step in shared['steps']:
            updated = post(url, route + '/checklist/steps/' + step['id'], {
                'version': updated['response_plan']['checklist']['version'], 'actor': 'Ada', 'state': 'complete'})
        assert updated['status'] == 'open' and updated['recovery'] == 'unconfirmed'
        checklist = updated['response_plan']['checklist']
        assert checklist['progress'] == {'complete': 2, 'total': 2}
        assert get(url)['checklists'][0]['progress'] == {'complete': 2, 'total': 2}
        assert {event['actor'] for event in checklist['history']} == {'Ada', 'Bo'}
        assert checklist['history'][-1]['from_state'] == 'pending'
        assert any(event['action'] == 'checklist step updated' for event in updated['activity'])
    with application(source, workflow, workspace_config=CONFIG, procedure_catalog=catalog) as url:
        saved = get(url, route)['response_plan']['checklist']
        assert saved['steps'][0]['state'] == 'complete' and saved['history'] == checklist['history']


def test_catalog_is_read_directly_and_saved_provenance_survives_source_changes(tmp_path):
    source, workflow = tmp_path / 'evidence.sqlite', tmp_path / 'workflow.sqlite'
    path, catalog = catalog_file(tmp_path)
    store = Store(source)
    report(store, 7)
    store.close()
    with application(source, workflow, workspace_config=CONFIG, procedure_catalog=path) as url:
        assert get(url, '/api/procedures')['procedures'][0]['version'] == '1'
        incident = post(url, '/api/incidents/sync', {})['incidents'][0]
        route = f"/api/incidents/{incident['id']}"
        original = get(url, route)['response_plan']['applicable_procedures'][0]
        create = {'version': incident['version'], 'actor': 'Ada', 'procedure_id': original['id'],
                  'procedure_version': '1', 'source_signature': original['source_signature']}
        # The same version's edited content must not pass a stale review.
        catalog['procedures'][0]['steps'][0]['instruction'] = 'Changed fictional demo wording.'
        path.write_text(json.dumps(catalog))
        with pytest.raises(HTTPError) as changed:
            post(url, route + '/checklist', create)
        assert changed.value.code == 409
        current = get(url, '/api/procedures')['procedures'][0]
        create['source_signature'] = current['source_signature']
        saved = post(url, route + '/checklist', create)['response_plan']['checklist']
        catalog['procedures'][0]['version'] = '2'
        catalog['procedures'][0]['steps'][0]['instruction'] = 'Version two fictional instructions.'
        path.write_text(json.dumps(catalog))
        assert get(url, '/api/procedures')['procedures'][0]['version'] == '2'
        checklist = get(url, route)['response_plan']['checklist']
        assert checklist['catalog_state'] == 'unavailable'
        assert checklist['procedure'] == saved['procedure']
        assert get(url, route + '/checklist/source')['steps'][0]['instruction'] == 'Changed fictional demo wording.'
        path.unlink()
        plan = get(url, route)['response_plan']
        assert plan['catalog_error'] and plan['checklist']['procedure']['version'] == '1'
        # Missing current catalog cannot erase or block work on the retained snapshot.
        updated = post(url, route + '/checklist/steps/review-report', {
            'version': checklist['version'], 'actor': 'Bo', 'state': 'complete'})
        assert updated['response_plan']['checklist']['steps'][0]['state'] == 'complete'
    with application(source, workflow, workspace_config=CONFIG, procedure_catalog=path) as url:
        assert get(url, route)['response_plan']['checklist']['procedure'] == saved['procedure']


def test_missing_unsuitable_withdrawn_and_invalid_procedures_cannot_invent_steps(tmp_path):
    source, workflow = tmp_path / 'evidence.sqlite', tmp_path / 'workflow.sqlite'
    path, catalog = catalog_file(tmp_path)
    store = Store(source)
    report(store, 7)
    report(store, 7, source='line-b')
    store.close()
    with application(source, workflow, procedure_catalog=path) as url:
        incidents = post(url, '/api/incidents/sync', {})['incidents']
        for incident in incidents:
            route = f"/api/incidents/{incident['id']}"
            plan = get(url, route)['response_plan']
            assert plan['state'] == 'procedure_needed' and plan['checklist'] is None
            assert plan['review_task'].startswith('Procedure needed')
            for procedure_id in ['fictional-conveyor-review', 'invented']:
                with pytest.raises(HTTPError) as unsuitable:
                    post(url, route + '/checklist', {'version': incident['version'], 'actor': 'Ada',
                        'procedure_id': procedure_id, 'procedure_version': '1', 'source_signature': 'invalid'})
                assert unsuitable.value.code == 409
    with application(source, workflow, workspace_config=CONFIG, procedure_catalog=path) as url:
        incident = next(item for item in get(url)['incidents'] if item['source'] == 'line-a')
        route = f"/api/incidents/{incident['id']}"
        catalog['procedures'][0]['status'] = 'withdrawn'
        path.write_text(json.dumps(catalog))
        assert get(url, route)['response_plan']['state'] == 'procedure_needed'
        catalog['procedures'][0]['status'] = 'approved'
        catalog['procedures'][0]['steps'].append(catalog['procedures'][0]['steps'][0])
        path.write_text(json.dumps(catalog))
        with pytest.raises(HTTPError) as invalid:
            get(url, '/api/procedures')
        assert invalid.value.code == 503
        assert get(url, route)['response_plan']['catalog_error']
