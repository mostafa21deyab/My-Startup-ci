"""Connected operations behavior at the public HTTP boundary."""
import time
from contextlib import closing
import pytest

from embodiq.store import Store, utc_now
from test_incidents import application, get, post, report
from test_agent_runs import provider, message, final_report, wait_run
from test_checklists import CONFIG

CONFIG = {"assets": [CONFIG["assets"][0] | {"stakeholders": ["Operators", "Maintenance"]}]}


def eventually_http(predicate):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(.03)
    raise AssertionError('HTTP state did not converge')


def live_fault(store, value=7):
    store.diagnostic('line-a', 'local', 'subscribed', 'Monitoring', session_id='one')
    store.diagnostic('line-a', 'local', 'collector_heartbeat', 'Monitoring', session_id='one')
    report(store, value, at=utc_now())


def test_watch_is_explicit_defaults_off_and_detects_without_browser_or_provider(tmp_path):
    path, workflow = tmp_path / 'evidence.sqlite', tmp_path / 'workflow.sqlite'
    with closing(Store(path)) as store:
        report(store, 0)
        with application(path, workflow, investigation_config={}, workspace_config=CONFIG) as url:
            assert get(url, '/api/agents')['watch']['enabled'] is False
            assert not workflow.exists()
            settings = post(url, '/api/watch', {'enabled': True, 'automatic': False, 'limit': 2})
            assert settings['watch']['enabled'] is True
            live_fault(store)
            result = eventually_http(lambda: (body := get(url))['notifications'] and body)
            assert len(result['notifications']) == 2
            assert get(url, '/api/agents')['runs'] == []
            assert get(url, '/api/agents')['availability'] == 'not_configured'
        with application(path, workflow, investigation_config={}) as url:
            assert get(url, '/api/agents')['watch']['enabled'] is True
            assert len(get(url)['notifications']) == 2


@pytest.mark.parametrize("failure", ["auth", "invalid_citation"])
def test_automatic_attempt_is_facts_first_once_and_budget_survives_failure_and_restart(tmp_path, failure):
    import json
    from threading import Event
    from urllib.error import HTTPError
    import pytest
    path, workflow = tmp_path / 'evidence.sqlite', tmp_path / 'workflow.sqlite'
    entered, release = Event(), Event()
    def respond(body, number):
        entered.set()
        release.wait(3)
        if failure == 'auth':
            return 401, {'error': {'message': 'fixture authentication failure'}}
        result = final_report(json.loads(body['input'][0]['content']))
        result['findings'][0]['evidence_ids'] = [999999]
        return 200, message(result)
    with closing(Store(path)) as store, provider(respond) as (config, requests):
        report(store, 0)
        with application(path, workflow, investigation_config=config, workspace_config=CONFIG) as url:
            post(url, '/api/incidents/sync', {})
            live_fault(store)
            old = post(url, '/api/incidents/sync', {})['incidents'][0]
            post(url, '/api/watch', {'enabled': True, 'automatic': True, 'limit': 1})
            assert get(url, '/api/agents')['runs'] == []  # pre-enable eligible history excluded
            report(store, 0, at=utc_now())
            live_fault(store, 8)
            assert entered.wait(3)
            facts = get(url)
            assert len(facts['incidents']) == 2 and len(facts['notifications']) == 4
            incident = facts['incidents'][0]
            assert incident['id'] != old['id']
            run = get(url, '/api/agents')['runs'][0]
            assert run['incident_id'] == incident['id'] and run['status'] == 'running'
            assert all('Physical cause is unresolved' in item['summary'] for item in facts['notifications'])
            release.set()
            assert wait_run(url, run['id'])['status'] == 'failed'
            status = get(url, '/api/agents')['watch']
            assert status['used'] == 1 and status['remaining'] == 0
            assert len(requests) == 1
            post(url, '/api/incidents/sync', {})
            report(store, 0, at=utc_now())
            live_fault(store, 9)
            eventually_http(lambda: len(get(url)['incidents']) == 3)
            assert len(get(url, '/api/agents')['runs']) == 1
            alerts = get(url)['notifications']
            failed_alert = next(item for item in alerts if item['incident_id'] == incident['id'])
            assert failed_alert['investigation']['status'] == 'failed'
            with pytest.raises(HTTPError) as unavailable:
                post(url, '/api/watch', {'enabled': True, 'automatic': True, 'limit': 0})
            assert unavailable.value.code == 400
        with application(path, workflow, investigation_config=config) as url:
            status = get(url, '/api/agents')
            assert status['watch']['used'] == 1
            assert status['runs'][0]['id'] == run['id']
            post(url, '/api/incidents/sync', {})
            time.sleep(.6)
            assert len(requests) == 1
            detail = get(url, '/api/incidents/' + incident['id'])
            manual = post(url, '/api/incidents/' + incident['id'] + '/investigations', {'version': detail['version']})
            assert wait_run(url, manual['id'])['status'] == 'failed'
            assert len(requests) == 2  # explicit manual start remains available after automatic allowance


def test_overview_uses_configured_assets_unknown_state_and_uncapped_workflow_counts(tmp_path):
    path, workflow = tmp_path / 'evidence.sqlite', tmp_path / 'workflow.sqlite'
    config = {'assets': [{'source': 'line-a', 'endpoint': 'local', 'name': 'Fictional A', 'demo': True},
                         {'source': 'absent', 'endpoint': 'other', 'name': 'Unreported asset', 'location': 'Demo B'}]}
    with application(path, workflow, workspace_config=config, investigation_config={}) as url:
        summary = get(url, '/api/overview')
        assert [item['name'] for item in summary['assets']] == ['Fictional A', 'Unreported asset']
        assert all(item['machine']['state'] == 'unknown' for item in summary['assets'])
        assert summary['counts']['attention'] == 0
        assert not workflow.exists() and not path.exists()
        with closing(Store(path)) as store:
            for _ in range(503):
                report(store, 7)
                report(store, 0)
        post(url, '/api/incidents/sync', {'limit': 2000})
        summary = get(url, '/api/overview')
        assert summary['counts']['incidents'] == 503
        assert summary['counts']['attention'] == 503
        assert summary['counts']['recovered_follow_up'] == 503
        assert len(get(url)['incidents']) == 500
        incident = get(url)['incidents'][0]
        post(url, '/api/incidents/' + incident['id'] + '/transition',
             {'version': incident['version'], 'actor': 'Ada', 'status': 'resolved', 'note': 'Reviewed demo evidence'})
        assert get(url, '/api/overview')['counts']['attention'] == 502


async def test_real_collected_fault_to_report_checklist_team_recovery_and_reopen(tmp_path, unused_tcp_port):
    import asyncio
    import json
    from threading import Event
    from urllib.error import HTTPError
    import pytest
    from embodiq.collector import collect
    from embodiq.simulator import conveyor, update
    from test_checklists import catalog_file
    from test_observations import eventually
    from test_investigation_transport import interruptible_link
    from urllib.parse import urlsplit
    # Use an owned real OPC transport, with a cuttable network boundary.
    upstream_port = unused_tcp_port
    endpoint = f'opc.tcp://127.0.0.1:{upstream_port}/embodiq/'
    path, workflow = tmp_path / 'real.sqlite', tmp_path / 'workflow.sqlite'
    catalog, procedures = catalog_file(tmp_path)
    entered, release = Event(), Event()
    manifest = {}
    def respond(body, number):
        if number == 1:
            manifest.update(json.loads(body['input'][0]['content']))
            entered.set()
            release.wait(5)
            procedure = manifest['procedures'][0]
            return 200, {'status': 'completed', 'output': [
                {'type': 'function_call', 'call_id': 'incident', 'name': 'read_incident',
                 'arguments': json.dumps({'incident_id': manifest['id']})},
                {'type': 'function_call', 'call_id': 'evidence', 'name': 'read_evidence',
                 'arguments': json.dumps({'reference_id': manifest['references'][0]['id']})},
                {'type': 'function_call', 'call_id': 'procedure', 'name': 'read_procedure',
                 'arguments': json.dumps({'procedure_id': procedure['id'], 'procedure_version': procedure['version'],
                                          'source_signature': procedure['source_signature']})}]}
        outputs = {entry['call_id']: json.loads(entry['output']) for entry in body['input'] if entry.get('type') == 'function_call_output'}
        assert outputs['evidence']['report']['decoded_datavalue']['value'] == 42
        assert outputs['incident']['id'] == manifest['id']
        assert outputs['procedure']['steps'][0]['id'] == 'review-report'
        result = final_report(manifest)
        result['findings'][0]['text'] = 'The fictional source reported fault code 42.'
        proc = manifest['procedures'][0]
        result['proposed_steps'] = [{'procedure_id': proc['id'], 'procedure_version': proc['version'],
            'source_signature': proc['source_signature'], 'step_id': 'review-report'}]
        return 200, message(result)
    stop = asyncio.Event()
    with provider(respond) as (config, requests):
        async with conveyor(endpoint) as nodes, interruptible_link(upstream_port) as (port, link):
            observed_endpoint = f'opc.tcp://127.0.0.1:{port}/embodiq/'
            asset = CONFIG['assets'][0] | {'source': 'conveyor-sim', 'endpoint': observed_endpoint,
                'name': 'Fictional conveyor', 'location': 'Demo receiving', 'response_team': 'Demo response'}
            procedures['procedures'][0]['applicability'].update(source='conveyor-sim', endpoint=observed_endpoint)
            catalog.write_text(json.dumps(procedures))
            task = asyncio.create_task(collect(path, observed_endpoint, stop=stop))
            try:
                with application(path, workflow, workspace_config={'assets': [asset]},
                                 procedure_catalog=catalog, investigation_config=config) as url:
                    await eventually(lambda: get(url, '/api/overview')['assets'][0]['machine']['state'] == 'running')
                    assert not workflow.exists()  # GET-only remains passive
                    post(url, '/api/watch', {'enabled': True, 'automatic': True, 'limit': 1})
                    await update(nodes, 6)
                    await eventually(entered.is_set)
                    facts = get(url)
                    assert len(facts['incidents']) == 1 and len(facts['notifications']) == 2
                    incident = facts['incidents'][0]
                    identifier, notification_ids = incident['id'], {item['id'] for item in facts['notifications']}
                    assert incident['origin'] == 'live' and incident['asset_name'] == 'Fictional conveyor'
                    assert get(url, '/api/overview')['assets'][0]['machine']['state'] == 'fault'
                    run_id = get(url, '/api/agents')['runs'][0]['id']
                    post(url, '/api/incidents/sync', {})
                    assert len(get(url, '/api/agents')['runs']) == 1
                    release.set()
                    await eventually(lambda: get(url, '/api/investigations/' + run_id)['status'] == 'completed')
                    run = get(url, '/api/investigations/' + run_id)
                    assert run['tool_calls'] == 3 and run['rounds'] == 2
                    assert run['environment'] == 'local_provider_fixture'
                    assert run['result']['proposed_steps'][0]['state'] == 'awaiting_human_action'
                    assert {item['id'] for item in get(url)['notifications']} == notification_ids
                    detail = get(url, '/api/incidents/' + identifier)
                    assert detail['response_plan']['checklist'] is None
                    procedure = detail['response_plan']['applicable_procedures'][0]
                    route = '/api/incidents/' + identifier
                    detail = post(url, route + '/checklist', {'version': detail['version'], 'actor': 'Ada',
                        'procedure_id': procedure['id'], 'procedure_version': procedure['version'], 'source_signature': procedure['source_signature']})
                    version = detail['response_plan']['checklist']['version']
                    post(url, route + '/checklist/steps/review-report', {'version': version, 'actor': 'Bo', 'state': 'complete'})
                    with pytest.raises(HTTPError) as stale:
                        post(url, route + '/checklist/steps/review-report', {'version': version, 'actor': 'Ada', 'state': 'in-progress'})
                    assert stale.value.code == 409
                    assert get(url, route + '/checklist/source')['version'] == procedure['version']
                    detail = get(url, route)
                    post(url, route + '/transition', {'version': detail['version'], 'actor': 'Ada', 'status': 'acknowledged'})
                    # Loss is unknown, not a machine stop; a later usable session recovers separately.
                    link(False)
                    await eventually(lambda: get(url, '/api/overview')['assets'][0]['machine']['state'] == 'unknown')
                    await update(nodes, 8)
                    link(True)
                    await eventually(lambda: get(url, '/api/overview')['assets'][0]['machine']['state'] == 'running')
                    await eventually(lambda: get(url, route)['recovery'] == 'reported')
                    detail = get(url, route)
                    assert detail['status'] == 'acknowledged'
                    assert detail['response_plan']['checklist']['progress'] == {'complete': 1, 'total': 2}
                    post(url, route + '/transition', {'version': detail['version'], 'actor': 'Bo', 'status': 'resolved', 'note': 'Reviewed fictional source; cause remains unresolved'})
                    assert len(requests) == 2  # one job, two real Responses exchanges; coverage exceeds allowance
                    retained = get(url, detail['references'][0]['url'])
                    assert retained['report']['decoded_datavalue']['value'] == 42
                    stop.set()
                    await asyncio.wait_for(task, 8)
                    post(url, '/api/incidents/sync', {})
                    before = path.read_bytes()
                with application(path, workflow, investigation_config=config) as url:
                    assert get(url, route)['status'] == 'resolved'
                    assert get(url, '/api/investigations/' + run_id)['status'] == 'completed'
                    assert get(url, detail['references'][0]['url']) == retained
                    post(url, '/api/incidents/sync', {})
                    await asyncio.sleep(.6)
                    assert len(requests) == 2
                assert path.read_bytes() == before
            finally:
                release.set()
                stop.set()
                await asyncio.wait_for(task, 8)


def test_automatic_requires_configuration_and_watch_does_not_reattach_replaced_source(tmp_path):
    from urllib.error import HTTPError
    import pytest
    path, workflow = tmp_path / 'evidence.sqlite', tmp_path / 'workflow.sqlite'
    with closing(Store(path)) as store:
        report(store, 7)
    with application(path, workflow, investigation_config={}) as url:
        with pytest.raises(HTTPError) as unavailable:
            post(url, '/api/watch', {'enabled': True, 'automatic': True, 'limit': 1})
        assert unavailable.value.code == 409
        assert not workflow.exists()
        post(url, '/api/watch', {'enabled': True, 'automatic': False, 'limit': 1})
        dataset = get(url)['dataset']['id']
        replacement = tmp_path / 'replacement.sqlite'
        with closing(Store(replacement)) as store:
            live_fault(store)
        replacement.replace(path)
        error = eventually_http(lambda: get(url, '/api/agents')['watch']['error'])
        assert 'replaced' in error
        assert get(url)['dataset']['id'] == dataset
        assert get(url)['notifications'] == []
        assert get(url, '/api/agents')['runs'] == []
        post(url, '/api/watch', {'enabled': False, 'automatic': False, 'limit': 1})
        assert get(url, '/api/agents')['watch']['status'] == 'off'


def test_automatic_active_run_is_interrupted_on_shutdown_and_not_retried(tmp_path):
    from threading import Event
    from urllib.error import HTTPError
    path, workflow = tmp_path / 'evidence.sqlite', tmp_path / 'workflow.sqlite'
    entered, release = Event(), Event()
    def respond(body, number):
        entered.set()
        release.wait(4)
        import json
        return 200, message(final_report(json.loads(body['input'][0]['content'])))
    with closing(Store(path)) as store, provider(respond) as (config, requests):
        report(store, 0)
        with application(path, workflow, investigation_config=config | {'max_pending': 1}, workspace_config=CONFIG) as url:
            post(url, '/api/watch', {'enabled': True, 'automatic': True, 'limit': 2})
            live_fault(store)
            assert entered.wait(3)
            incident = get(url)['incidents'][0]
            run_id = get(url, '/api/agents')['runs'][0]['id']
            with pytest.raises(HTTPError) as racing_manual:
                post(url, '/api/incidents/' + incident['id'] + '/investigations', {'version': incident['version']})
            assert racing_manual.value.code == 409
        with application(path, workflow, investigation_config=config) as url:
            status = get(url, '/api/agents')
            assert status['runs'][0]['status'] == 'interrupted'
            assert status['watch']['used'] == 1 and status['watch']['remaining'] == 1
            assert get(url)['notifications'][0]['investigation']['status'] == 'interrupted'
            release.set()
            time.sleep(.6)
            assert get(url, '/api/investigations/' + run_id)['status'] == 'interrupted'
            assert len(requests) == 1


@pytest.mark.parametrize("stop_mode", ["duration", "interrupt"])
def test_keyless_demo_owns_fresh_paths_ports_and_ignores_inherited_provider_settings(tmp_path, stop_mode):
    import json
    import os
    from pathlib import Path
    import re
    import socket
    import subprocess
    import sys
    from urllib.parse import urlsplit
    environment = os.environ | {'OPENAI_API_KEY': 'test-only-inherited-value', 'EMBODIQ_OPENAI_MODEL': 'test-only-model'}
    if stop_mode == 'duration':
        result = subprocess.run([sys.executable, '-m', 'embodiq', 'demo', '--duration', '.2'],
            env=environment, capture_output=True, text=True, timeout=25)
    else:
        import signal
        from types import SimpleNamespace
        output, errors = tmp_path / 'demo.log', tmp_path / 'demo-errors.log'
        with output.open('w') as out, errors.open('w') as err:
            process = subprocess.Popen([sys.executable, '-m', 'embodiq', 'demo'], env=environment, stdout=out, stderr=err)
            try:
                deadline = time.monotonic() + 15
                while 'Owned demo data/config:' not in output.read_text() and time.monotonic() < deadline:
                    assert process.poll() is None, errors.read_text()
                    time.sleep(.05)
                assert 'Owned demo data/config:' in output.read_text()
                process.send_signal(signal.SIGINT)
                process.wait(timeout=10)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
        result = SimpleNamespace(returncode=process.returncode, stdout=output.read_text(), stderr=errors.read_text())
        assert 'CancelledError' not in result.stderr and 'Traceback' not in result.stderr
    assert result.returncode == 0, result.stderr
    assert 'Investigator: Not configured' in result.stdout
    assert 'test-only-inherited-value' not in result.stdout + result.stderr
    directory = Path(re.search(r'Owned demo data/config: (.+)', result.stdout)[1])
    workspace = json.loads((directory / 'workspace.json').read_text())
    procedures = json.loads((directory / 'procedures.json').read_text())
    endpoint = workspace['assets'][0]['endpoint']
    assert endpoint == procedures['procedures'][0]['applicability']['endpoint']
    assert workspace['assets'][0]['demo'] is True and procedures['procedures'][0]['fictional'] is True
    assert (directory / 'evidence.sqlite').exists() and (directory / 'workflow.sqlite').exists()
    dashboard = re.search(r'walkthrough: (http://[^/]+)', result.stdout)[1]
    for port in (urlsplit(endpoint).port, urlsplit(dashboard).port):
        with socket.socket() as probe:
            assert probe.connect_ex(('127.0.0.1', port)) != 0
