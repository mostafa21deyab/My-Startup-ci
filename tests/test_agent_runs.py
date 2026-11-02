"""Real app orchestration, substituting only the external provider HTTP boundary."""
import json
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from urllib.error import HTTPError

import pytest

from embodiq.store import Store
from test_incidents import application, get, post, report
from test_checklists import CONFIG, catalog_file


@contextmanager
def provider(respond, body_delay=0):
    requests = []
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            requests.append(body)
            status, payload = respond(body, len(requests))
            raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
            self.send_response(status)
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            if body_delay:
                time.sleep(body_delay)
            try:
                self.wfile.write(raw)
            except (BrokenPipeError, ConnectionResetError):
                pass
        def log_message(self, *_):
            pass
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield {'api_key': 'private-fixture-key', 'model': 'fixture-explicit-model',
               'base_url': f'http://127.0.0.1:{server.server_port}/v1'}, requests
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def wait_run(url, run_id):
    for _ in range(200):
        run = get(url, '/api/investigations/' + run_id)
        if run['status'] not in ('queued', 'running'):
            return run
        time.sleep(.02)
    pytest.fail('Persisted run did not finish')


def final_report(context):
    return {'summary': 'The source reports a fault; physical cause is unresolved.',
            'cause_status': 'unresolved',
            'findings': [{'text': 'Fault code 7 was reported.', 'evidence_ids': [context['references'][0]['id']]}],
            'likely_explanations': [], 'unresolved_causes': ['The physical cause is not established.'],
            'missing_evidence': ['Independent physical inspection.'],
            'proposed_steps': []}


def message(report):
    return {'status': 'completed', 'output': [{'type': 'message', 'role': 'assistant',
            'content': [{'type': 'output_text', 'text': json.dumps(report)}]}]}


def captured(tmp_path):
    source, workflow = tmp_path / 'evidence.sqlite', tmp_path / 'workflow.sqlite'
    store = Store(source)
    report(store, 7)
    store.close()
    return source, workflow


def test_unconfigured_agent_is_explicit_and_does_not_create_a_run(tmp_path):
    source, workflow = captured(tmp_path)
    before = source.read_bytes()
    with application(source, workflow, investigation_config={}) as url:
        status = get(url, '/api/agents')
        assert status['availability'] == 'not_configured' and status['runs'] == []
        assert not workflow.exists()
        incident = post(url, '/api/incidents/sync', {})['incidents'][0]
        with pytest.raises(HTTPError) as unavailable:
            post(url, f"/api/incidents/{incident['id']}/investigations", {'version': incident['version']})
        assert unavailable.value.code == 503
        assert get(url, '/api/agents')['runs'] == []
        assert get(url, f"/api/incidents/{incident['id']}")['investigation']['availability'] == 'not_configured'
    assert source.read_bytes() == before


def test_real_tool_exchange_validates_and_persists_frozen_evidence_and_procedure(tmp_path):
    source, workflow = captured(tmp_path)
    catalog, _ = catalog_file(tmp_path)
    original = source.read_bytes()
    context = {}
    def respond(body, number):
        if number == 1:
            context.update(json.loads(body['input'][0]['content']))
            proc = context['procedures'][0]
            return 200, {'status': 'completed', 'output': [
                {'type': 'reasoning', 'id': 'rs_fixture', 'summary': [], 'encrypted_content': 'hidden-fixture-marker'},
                {'type': 'function_call', 'call_id': 'incident', 'name': 'read_incident',
                 'arguments': json.dumps({'incident_id': context['id']})},
                {'type': 'function_call', 'call_id': 'report', 'name': 'read_evidence',
                 'arguments': json.dumps({'reference_id': context['references'][0]['id']})},
                {'type': 'function_call', 'call_id': 'procedure', 'name': 'read_procedure',
                 'arguments': json.dumps({'procedure_id': proc['id'], 'procedure_version': proc['version'],
                                          'source_signature': proc['source_signature']})}]}
        outputs = {item['call_id']: json.loads(item['output']) for item in body['input'] if item.get('type') == 'function_call_output'}
        assert outputs['incident']['id'] == context['id']
        assert outputs['report']['report']['decoded_datavalue']['value'] == 7
        assert outputs['procedure']['steps'][0]['id'] == 'review-report'
        result = final_report(context)
        proc = context['procedures'][0]
        result['proposed_steps'] = [{'procedure_id': proc['id'], 'procedure_version': proc['version'],
                                    'source_signature': proc['source_signature'], 'step_id': 'review-report'}]
        return 200, message(result)
    with provider(respond) as (config, requests):
        with application(source, workflow, workspace_config=CONFIG, procedure_catalog=catalog,
                         investigation_config=config) as url:
            incident = post(url, '/api/incidents/sync', {})['incidents'][0]
            route = f"/api/incidents/{incident['id']}/investigations"
            started = post(url, route, {'version': incident['version']})
            assert started['status'] == 'queued'
            run = wait_run(url, started['id'])
            assert run['status'] == 'completed', run['error']
            assert run['environment'] == 'local_provider_fixture'
            assert 'hidden-fixture-marker' not in json.dumps(run)
            assert run['provider'] == 'openai_responses' and run['model'] == 'fixture-explicit-model'
            assert run['rounds'] == 2 and run['tool_calls'] == 3
            assert len(run['activity']) == 3 and 'arguments' not in json.dumps(run['activity'])
            assert run['result']['proposed_steps'][0]['instruction'].startswith('In this fictional demo')
            assert run['result']['proposed_steps'][0]['state'] == 'awaiting_human_action'
            assert run['context']['dataset_id'] == incident['dataset_id']
            assert run['context']['version'] and run['context']['incident_version'] == incident['version']
            assert 'Physical cause remains unresolved' in run['constraints']
            assert get(url, f"/api/incidents/{incident['id']}")['response_plan']['checklist'] is None
            assert get(url, '/api/agents')['runs'][0]['id'] == started['id']
            assert 'private-fixture-key' not in json.dumps(run)
            assert requests[0]['store'] is False
            assert requests[0]['text']['format']['type'] == 'json_schema'
            assert all(tool['strict'] for tool in requests[0]['tools'])
            assert any(item.get('type') == 'reasoning' for item in requests[1]['input'])
        with application(source, workflow, investigation_config={}) as url:
            reopened = get(url, '/api/investigations/' + started['id'])
            assert reopened['status'] == 'completed' and reopened['result'] == run['result']
    assert source.read_bytes() == original


@pytest.mark.parametrize('case, expected', [
    ('forbidden', 'Forbidden tool'), ('incident', 'outside the frozen scope'),
    ('evidence', 'outside the frozen incident scope'), ('arguments', 'Invalid structured'),
    ('citation', 'evidence citation'), ('step', 'procedure step'), ('signature', 'approved incident scope'),
    ('cause', 'must remain unresolved'), ('refusal', 'refused'), ('incomplete', 'incomplete'),
    ('malformed', 'Malformed provider'), ('badjson', 'Malformed structured'),
    ('auth', 'authentication'), ('http', 'HTTP request failed'), ('output', 'response limit'),
    ('duplicate_call', 'duplicate provider call'), ('rounds', 'provider-round limit'),
    ('calls', 'tool-call limit'), ('unknown_output', 'Forbidden provider'),
])
def test_unsafe_or_failed_provider_output_never_becomes_a_completed_report(tmp_path, case, expected):
    source, workflow = captured(tmp_path)
    catalog, _ = catalog_file(tmp_path)
    def respond(body, number):
        context = json.loads(body['input'][0]['content'])
        result = final_report(context)
        call = {'type': 'function_call', 'call_id': 'same', 'name': 'read_incident',
                'arguments': json.dumps({'incident_id': context['id']})}
        if case == 'forbidden':
            call['name'] = 'write_machine'
        elif case == 'incident':
            call['arguments'] = json.dumps({'incident_id': 'another-incident'})
        elif case == 'evidence':
            call.update(name='read_evidence', arguments=json.dumps({'reference_id': 999999}))
        elif case == 'arguments':
            call['arguments'] = json.dumps({'incident_id': context['id'], 'shell': 'anything'})
        elif case == 'citation':
            result['findings'][0]['evidence_ids'] = [999999]
        elif case in ('step', 'signature'):
            proc = context['procedures'][0]
            result['proposed_steps'] = [{'procedure_id': proc['id'], 'procedure_version': proc['version'],
                'source_signature': 'invented' if case == 'signature' else proc['source_signature'],
                'step_id': 'invented' if case == 'step' else 'review-report'}]
        elif case == 'cause':
            result['cause_status'] = 'confirmed_motor_damage'
        elif case == 'refusal':
            return 200, {'status': 'completed', 'output': [{'type': 'message', 'content': [{'type': 'refusal', 'refusal': 'No'}]}]}
        elif case == 'incomplete':
            return 200, {'status': 'incomplete', 'incomplete_details': {'reason': 'max_output_tokens'}}
        elif case == 'malformed':
            return 200, b'not json'
        elif case == 'badjson':
            return 200, {'status': 'completed', 'output': [{'type': 'message', 'content': [{'type': 'output_text', 'text': '{'}]}]}
        elif case in ('auth', 'http'):
            return (401 if case == 'auth' else 500), {'error': {'message': 'private-fixture-key must never be shown'}}
        elif case == 'output':
            return 200, b'x' * 262145
        elif case == 'unknown_output':
            return 200, {'status': 'completed', 'output': [{'type': 'web_search_call'}]}
        if case in ('forbidden', 'incident', 'evidence', 'arguments', 'duplicate_call', 'rounds', 'calls'):
            if case == 'rounds':
                call['call_id'] = str(number)
            return 200, {'status': 'completed', 'output': [call] * (9 if case == 'calls' else 1)}
        return 200, message(result)
    with provider(respond) as (config, requests):
        with application(source, workflow, investigation_config=config, workspace_config=CONFIG, procedure_catalog=catalog) as url:
            incident = post(url, '/api/incidents/sync', {})['incidents'][0]
            run = post(url, f"/api/incidents/{incident['id']}/investigations", {'version': incident['version']})
            finished = wait_run(url, run['id'])
            assert finished['status'] == 'failed' and finished['result'] is None
            assert expected in finished['error'], finished['error']
            assert 'private-fixture-key' not in json.dumps(finished)
            assert len(requests) <= 4


def test_duplicate_queue_concurrency_and_restart_are_visible_and_never_resubmit(tmp_path):
    from threading import Event
    source, workflow = captured(tmp_path)
    store = Store(source)
    report(store, 8, source='line-b')
    report(store, 9, source='line-c')
    store.close()
    entered, release = Event(), Event()
    def respond(body, number):
        entered.set()
        release.wait(5)
        return 200, message(final_report(json.loads(body['input'][0]['content'])))
    with provider(respond) as (config, requests):
        config.update(max_concurrent=1, max_pending=2)
        try:
            with application(source, workflow, investigation_config=config) as url:
                incidents = post(url, '/api/incidents/sync', {})['incidents']
                def start(item):
                    return post(url, f"/api/incidents/{item['id']}/investigations", {'version': item['version']})
                running = start(incidents[0])
                assert entered.wait(2)
                with pytest.raises(HTTPError) as duplicate:
                    start(incidents[0])
                assert duplicate.value.code == 409
                queued = start(incidents[1])
                assert get(url, '/api/investigations/' + queued['id'])['status'] == 'queued'
                with pytest.raises(HTTPError) as full:
                    start(incidents[2])
                assert full.value.code == 409
                assert len(requests) == 1
            with application(source, workflow, investigation_config=config) as url:
                assert all(run['status'] == 'interrupted' for run in get(url, '/api/agents')['runs'])
                assert len(requests) == 1
                release.set()
                time.sleep(.1)
                assert get(url, '/api/investigations/' + running['id'])['status'] == 'interrupted'
        finally:
            release.set()


@pytest.mark.parametrize('limit, expected', [('request_timeout', 'timed out'), ('deadline_seconds', 'deadline')])
def test_provider_timeouts_and_overall_deadline_are_bounded(tmp_path, limit, expected):
    source, workflow = captured(tmp_path)
    def respond(body, number):
        time.sleep(.3)
        return 200, message(final_report(json.loads(body['input'][0]['content'])))
    with provider(respond) as (config, requests):
        config[limit] = .05
        with application(source, workflow, investigation_config=config) as url:
            incident = post(url, '/api/incidents/sync', {})['incidents'][0]
            started_at = time.monotonic()
            run = post(url, f"/api/incidents/{incident['id']}/investigations", {'version': incident['version']})
            finished = wait_run(url, run['id'])
            assert finished['status'] == 'failed' and expected in finished['error']
            assert time.monotonic() - started_at < .25
            time.sleep(.35)
            assert get(url, '/api/investigations/' + run['id'])['status'] == 'failed'


def test_replaced_evidence_cannot_be_accepted_by_a_valid_frozen_citation(tmp_path):
    from threading import Event
    source, workflow = captured(tmp_path)
    entered, release = Event(), Event()
    def respond(body, number):
        entered.set()
        release.wait(3)
        return 200, message(final_report(json.loads(body['input'][0]['content'])))
    with provider(respond) as (config, requests):
        with application(source, workflow, investigation_config=config) as url:
            incident = post(url, '/api/incidents/sync', {})['incidents'][0]
            run = post(url, f"/api/incidents/{incident['id']}/investigations", {'version': incident['version']})
            try:
                assert entered.wait(2)
                import sqlite3
                with sqlite3.connect(source) as db:
                    db.execute("UPDATE observations SET value_json='99' WHERE id=1")
                release.set()
                finished = wait_run(url, run['id'])
                assert finished['status'] == 'failed' and 'Evidence changed' in finished['error']
                assert finished['result'] is None
            finally:
                release.set()



def test_one_request_budget_includes_slow_headers_and_slow_body(tmp_path):
    source, workflow = captured(tmp_path)
    def respond(body, number):
        time.sleep(.08)
        return 200, message(final_report(json.loads(body['input'][0]['content'])))
    with provider(respond, body_delay=.08) as (config, requests):
        config.update(request_timeout=.12, deadline_seconds=1)
        with application(source, workflow, investigation_config=config) as url:
            incident = post(url, '/api/incidents/sync', {})['incidents'][0]
            run = post(url, f"/api/incidents/{incident['id']}/investigations", {'version': incident['version']})
            finished = wait_run(url, run['id'])
            assert finished['status'] == 'failed' and 'timed out' in finished['error']


def test_reports_keep_fault_gap_and_hidden_feedback_constraints_independent_of_model_text(tmp_path, monkeypatch):
    from asyncua import ua
    import embodiq.store as storage
    source, workflow = tmp_path / 'semantics.sqlite', tmp_path / 'workflow.sqlite'
    clock = ['2026-11-02T10:00:00+00:00']
    monkeypatch.setattr(storage, 'utc_now', lambda: clock[0])
    store = Store(source)
    store.observe('fault-line', 'local', 'urn:demo', 'Running', 'Running',
                  ua.DataValue(Value=ua.Variant(True), StatusCode=ua.StatusCode(ua.StatusCodes.Bad)), clock[0], session_id='one')
    report(store, 42, source='fault-line')
    store.diagnostic('gap-line', 'local', 'coverage_interrupted', 'Missing coverage', session_id='one')
    clock[0] = '2026-11-02T10:00:01+00:00'
    store.diagnostic('gap-line', 'local', 'subscribed', 'Recovered', session_id='two')
    # Both hidden feedback cases expose the same visible reports, with no physical cause in evidence.
    for line in ('feedback-a', 'feedback-b', 'downstream'):
        for signal, value in [('Running', False), ('DownstreamAvailable', line != 'downstream'),
                              ('FaultCode', 0), ('RunCommand', True), ('MotorFeedback', False)]:
            report(store, value, source=line, signal=signal, at=clock[0])
    clock[0] = '2026-11-02T10:00:03+00:00'
    for line in ('feedback-a', 'feedback-b'):
        store.diagnostic(line, 'local', 'collector_heartbeat', 'Settled visible mismatch', session_id='one')
    store.close()
    def respond(body, number):
        context = json.loads(body['input'][0]['content'])
        result = final_report(context)
        result['summary'] = context['summary']
        result['findings'][0]['text'] = 'The incident anchor is retained for source review.'
        result['likely_explanations'] = [{'text': 'Motor power loss is one possible hypothesis requiring independent verification.',
                                          'evidence_ids': [context['references'][0]['id']]}]
        return 200, message(result)
    with provider(respond) as (config, requests):
        with application(source, workflow, investigation_config=config) as url:
            incidents = post(url, '/api/incidents/sync', {})['incidents']
            assert len(incidents) == 5
            for incident in incidents:
                run = post(url, f"/api/incidents/{incident['id']}/investigations", {'version': incident['version']})
                done = wait_run(url, run['id'])
                assert done['status'] == 'completed', done['error']
                assert done['result']['cause_status'] == 'unresolved'
                assert 'Physical cause remains unresolved' in done['constraints']
                assert 'Valid fault reports stand independently of Running quality' in done['constraints']
                assert 'Collection gaps remain unknown; recovery does not fill missing evidence' in done['constraints']
                assert 'Hidden feedback causes are indistinguishable without independent physical evidence' in done['constraints']
                original = get(url, f"/api/incidents/{incident['id']}")
                assert original['status'] == 'open'
                if incident['source'] == 'gap-line':
                    assert original['recovery'] == 'reported' and 'unknown' in original['summary']
                if incident['source'] == 'fault-line':
                    assert original['kind'] == 'fault' and '42' in original['title']
                if incident['source'].startswith('feedback'):
                    assert original['kind'] == 'rule' and 'physical cause is unknown' in original['summary']


@pytest.mark.parametrize('mode', ['tool', 'citation'])
def test_a_real_reference_from_another_incident_cannot_cross_scope(tmp_path, mode):
    source, workflow = captured(tmp_path)
    store = Store(source)
    report(store, 9, source='line-b')
    store.close()
    foreign = {}
    def respond(body, number):
        context = json.loads(body['input'][0]['content'])
        if mode == 'tool':
            return 200, {'status': 'completed', 'output': [{'type': 'function_call', 'call_id': 'foreign',
                'name': 'read_evidence', 'arguments': json.dumps({'reference_id': foreign['id']})}]}
        result = final_report(context)
        result['findings'][0]['evidence_ids'] = [foreign['id']]
        return 200, message(result)
    with provider(respond) as (config, requests):
        with application(source, workflow, investigation_config=config) as url:
            incidents = post(url, '/api/incidents/sync', {})['incidents']
            selected = next(item for item in incidents if item['source'] == 'line-a')
            foreign.update(next(item for item in incidents if item['source'] == 'line-b')['references'][0])
            assert get(url, foreign['url'])['report']['value_json'] == '9'
            run = post(url, f"/api/incidents/{selected['id']}/investigations", {'version': selected['version']})
            done = wait_run(url, run['id'])
            assert done['status'] == 'failed' and done['result'] is None
            assert ('scope' if mode == 'tool' else 'citation') in done['error']


def test_crashed_process_jobs_are_interrupted_at_startup_without_another_provider_call(tmp_path):
    import subprocess
    import sys
    from threading import Event
    source, workflow = captured(tmp_path)
    entered, release = Event(), Event()
    def respond(body, number):
        entered.set()
        release.wait(4)
        return 200, message(final_report(json.loads(body['input'][0]['content'])))
    child_code = '''
import json, sys
from embodiq.dashboard import make_server
with make_server(sys.argv[1], 0, workflow_path=sys.argv[2], investigation_config=json.loads(sys.argv[3])) as server:
    print(server.server_port, flush=True)
    server.serve_forever()
'''
    with provider(respond) as (config, requests):
        child = subprocess.Popen([sys.executable, '-c', child_code, str(source), str(workflow), json.dumps(config)],
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            port = int(child.stdout.readline())
            url = f'http://127.0.0.1:{port}'
            incident = post(url, '/api/incidents/sync', {})['incidents'][0]
            run = post(url, f"/api/incidents/{incident['id']}/investigations", {'version': incident['version']})
            assert entered.wait(2)
            assert get(url, '/api/investigations/' + run['id'])['status'] == 'running'
            child.kill()
            child.wait(timeout=3)
            with application(source, workflow, investigation_config=config) as reopened:
                saved = get(reopened, '/api/investigations/' + run['id'])
                assert saved['status'] == 'interrupted' and saved['result'] is None
                assert len(requests) == 1
        finally:
            release.set()
            if child.poll() is None:
                child.kill()
                child.wait(timeout=3)
            child.stdout.close()
            child.stderr.close()


def test_original_procedure_instruction_expansion_stays_within_final_report_limit(tmp_path):
    source, workflow = captured(tmp_path)
    catalog, data = catalog_file(tmp_path)
    data['procedures'][0]['steps'] = [{'id': f'review-{index}', 'section': str(index), 'instruction': 'x' * 2000} for index in range(20)]
    catalog.write_text(json.dumps(data))
    def respond(body, number):
        context = json.loads(body['input'][0]['content'])
        result = final_report(context)
        proc = context['procedures'][0]
        result['proposed_steps'] = [{'procedure_id': proc['id'], 'procedure_version': proc['version'],
            'source_signature': proc['source_signature'], 'step_id': f'review-{index}'} for index in range(20)]
        return 200, message(result)
    with provider(respond) as (config, requests):
        with application(source, workflow, investigation_config=config, workspace_config=CONFIG, procedure_catalog=catalog) as url:
            incident = post(url, '/api/incidents/sync', {})['incidents'][0]
            run = post(url, f"/api/incidents/{incident['id']}/investigations", {'version': incident['version']})
            done = wait_run(url, run['id'])
            assert done['status'] == 'failed' and 'Final report limit' in done['error']
