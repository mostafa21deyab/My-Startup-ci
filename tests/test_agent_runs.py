"""Real app orchestration, substituting only the local model runtime with a small fake local model."""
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


SERVED = 'gemma-4-e4b-it-q4_0'


@contextmanager
def provider(respond, body_delay=0, served=(SERVED,)):
    """A small fake local model: an OpenAI-compatible chat server on loopback, like llama.cpp or Ollama."""
    requests = []
    class Handler(BaseHTTPRequestHandler):
        def reply(self, status, payload):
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
        def do_GET(self):
            if self.path != '/v1/models':
                return self.reply(404, {'error': 'not found'})
            self.reply(200, {'object': 'list', 'data': [{'id': name, 'object': 'model'} for name in served]})
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            if self.path != '/v1/chat/completions':
                return self.reply(404, {'error': 'not found'})
            requests.append(body)
            self.reply(*respond(body, len(requests)))
        def log_message(self, *_):
            pass
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield {'model': 'gemma-4-e4b', 'base_url': f'http://127.0.0.1:{server.server_port}/v1'}, requests
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def manifest(body):
    """The frozen incident manifest the investigator sends as its first user message."""
    return json.loads(next(item for item in body['messages'] if item['role'] == 'user')['content'])


def completion(message, finish='stop'):
    return {'object': 'chat.completion', 'model': SERVED,
            'choices': [{'index': 0, 'finish_reason': finish, 'message': {'role': 'assistant'} | message}]}


def calls(*items):
    """Tool calls as (call_id, name, arguments) in chat-completions form."""
    return completion({'content': None, 'tool_calls': [
        {'id': call_id, 'type': 'function', 'function': {'name': name, 'arguments': json.dumps(arguments)}}
        for call_id, name, arguments in items]}, 'tool_calls')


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
    return completion({'content': json.dumps(report)})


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


def test_local_model_tool_exchange_validates_and_persists_frozen_evidence_and_procedure(tmp_path):
    source, workflow = captured(tmp_path)
    catalog, _ = catalog_file(tmp_path)
    original = source.read_bytes()
    context = {}
    def respond(body, number):
        if number == 1:
            context.update(manifest(body))
            proc = context['procedures'][0]
            reply = calls(('incident', 'read_incident', {'incident_id': context['id']}),
                          ('report', 'read_evidence', {'reference_id': context['references'][0]['id']}),
                          ('procedure', 'read_procedure', {'procedure_id': proc['id'], 'procedure_version': proc['version'],
                                                           'source_signature': proc['source_signature']}))
            reply['choices'][0]['message']['reasoning_content'] = 'hidden-fixture-marker'
            return 200, reply
        outputs = {item['tool_call_id']: json.loads(item['content']) for item in body['messages'] if item['role'] == 'tool'}
        assert outputs['incident']['id'] == context['id']
        assert outputs['report']['report']['decoded_datavalue']['value'] == 7
        assert outputs['procedure']['steps'][0]['id'] == 'review-report'
        assert 'hidden-fixture-marker' not in json.dumps(body)
        result = final_report(context)
        proc = context['procedures'][0]
        result['proposed_steps'] = [{'procedure_id': proc['id'], 'procedure_version': proc['version'],
                                    'source_signature': proc['source_signature'], 'step_id': 'review-report'}]
        return 200, message(result)
    with provider(respond) as (config, requests):
        with application(source, workflow, workspace_config=CONFIG, procedure_catalog=catalog,
                         investigation_config=config) as url:
            assert get(url, '/api/agents')['availability'] == 'configured'
            incident = post(url, '/api/incidents/sync', {})['incidents'][0]
            route = f"/api/incidents/{incident['id']}/investigations"
            started = post(url, route, {'version': incident['version']})
            assert started['status'] == 'queued'
            run = wait_run(url, started['id'])
            assert run['status'] == 'completed', run['error']
            assert run['provider'] == 'local_model' and run['environment'] == 'local_runtime'
            assert run['model'] == SERVED
            assert 'hidden-fixture-marker' not in json.dumps(run)
            # One tool round reads the whole scope, then the schema-constrained report request.
            assert run['rounds'] == 2 and run['tool_calls'] == 3
            assert len(run['activity']) == 3 and 'arguments' not in json.dumps(run['activity'])
            assert run['result']['proposed_steps'][0]['instruction'].startswith('In this fictional demo')
            assert run['result']['proposed_steps'][0]['state'] == 'awaiting_human_action'
            assert run['context']['dataset_id'] == incident['dataset_id']
            assert run['context']['version'] and run['context']['incident_version'] == incident['version']
            assert 'Physical cause remains unresolved' in run['constraints']
            assert get(url, f"/api/incidents/{incident['id']}")['response_plan']['checklist'] is None
            assert get(url, '/api/agents')['runs'][0]['id'] == started['id']
            first = requests[0]
            assert first['model'] == SERVED and first['messages'][0]['role'] == 'system'
            assert requests[-1]['response_format']['type'] == 'json_schema'
            schema = requests[-1]['response_format']['json_schema']['schema']['properties']
            assert schema['cause_status']['enum'] == ['unresolved']
            # The answer schema itself only offers this incident's evidence IDs and approved procedure steps.
            cited = schema['findings']['items']['properties']['evidence_ids']
            assert cited['minItems'] == 1 and cited['items']['enum'] == [ref['id'] for ref in incident['references']]
            step = schema['proposed_steps']['items']['properties']
            assert step['step_id']['enum'] == ['review-report', 'record-unknowns'] and step['procedure_id']['enum'] == [context['procedures'][0]['id']]
            assert schema['unresolved_causes']['minItems'] == 1
            assert first['temperature'] == 0 and first['stream'] is False
            assert {tool['function']['name'] for tool in first['tools']} == {'read_incident', 'read_evidence', 'read_procedure'}
            assert all(tool['type'] == 'function' for tool in first['tools'])
            assert requests[1]['messages'][2]['tool_calls'][0]['id'] == 'incident'
        with application(source, workflow, investigation_config={}) as url:
            reopened = get(url, '/api/investigations/' + started['id'])
            assert reopened['status'] == 'completed' and reopened['result'] == run['result']
    assert source.read_bytes() == original


def test_tool_rounds_and_the_schema_answer_are_separate_requests_with_thinking_off(tmp_path):
    """Like Gemma on Ollama: offered tools and a response schema together, it skips the tools and invents a report."""
    source, workflow = captured(tmp_path)
    def respond(body, number):
        context = manifest(body)
        outputs = [json.loads(item['content']) for item in body['messages'] if item['role'] == 'tool']
        if body.get('tools') and body.get('response_format'):
            invented = final_report(context)
            invented['summary'] = 'A database outage stopped the line.'
            return 200, message(invented)
        if body.get('tools') and not outputs:
            reply = calls(('incident', 'read_incident', {'incident_id': context['id']}))
            reply['choices'][0]['message']['reasoning'] = 'hidden-fixture-marker'
            return 200, reply
        if body.get('tools'):
            return 200, calls(('report', 'read_evidence', {'reference_id': context['references'][0]['id']}))
        grounded = final_report(context)
        grounded['summary'] = f"The source reported fault code {outputs[-1]['report']['decoded_datavalue']['value']}."
        return 200, message(grounded)
    with provider(respond) as (config, requests):
        with application(source, workflow, investigation_config=config) as url:
            incident = post(url, '/api/incidents/sync', {})['incidents'][0]
            run = post(url, f"/api/incidents/{incident['id']}/investigations", {'version': incident['version']})
            done = wait_run(url, run['id'])
    assert done['status'] == 'completed', done['error']
    assert done['result']['summary'] == 'The source reported fault code 7.'
    assert 'hidden-fixture-marker' not in json.dumps(done)
    for body in requests:
        assert not (body.get('tools') and body.get('response_format'))
        # Ollama ignores chat_template_kwargs and thinks unless reasoning_effort is none; llama.cpp reads the kwargs.
        assert body['reasoning_effort'] == 'none' and body['chat_template_kwargs'] == {'enable_thinking': False}
    # Once every reference (and any procedure) in scope was read, the report is asked for at once.
    *tool_rounds, final = requests
    assert len(tool_rounds) == 2 and all(body['tools'] and 'response_format' not in body for body in tool_rounds)
    assert 'tools' not in final and final['response_format']['json_schema']['name'] == 'incident_report'
    assert [item['tool_call_id'] for item in final['messages'] if item['role'] == 'tool'] == ['incident', 'report']
    assert 'hidden-fixture-marker' not in json.dumps(final)
    assert all(body['max_tokens'] < final['max_tokens'] for body in tool_rounds)


def test_a_model_that_stops_reading_early_still_gets_a_separate_report_request(tmp_path):
    source, workflow = captured(tmp_path)
    def respond(body, number):
        if body.get('tools'):
            # A done note cut at the short tool-round output budget is not an error, and is not kept.
            return 200, completion({'content': 'I have read enough. Observations: cut-off-note'}, 'length')
        return 200, message(final_report(manifest(body)))
    with provider(respond) as (config, requests):
        with application(source, workflow, investigation_config=config) as url:
            incident = post(url, '/api/incidents/sync', {})['incidents'][0]
            run = post(url, f"/api/incidents/{incident['id']}/investigations", {'version': incident['version']})
            done = wait_run(url, run['id'])
    assert done['status'] == 'completed', done['error']
    assert done['rounds'] == 2 and done['tool_calls'] == 0
    tool_round, final = requests
    assert tool_round['tools'] and 'tools' not in final and final['response_format']
    assert 'cut-off-note' not in json.dumps(final)


@pytest.mark.parametrize('case, expected', [
    ('forbidden', 'Forbidden tool'), ('incident', 'outside the frozen scope'),
    ('evidence', 'outside the frozen incident scope'), ('arguments', 'Invalid structured'),
    ('citation', 'evidence citation'), ('step', 'procedure step'), ('signature', 'approved incident scope'),
    ('cause', 'must remain unresolved'), ('empty', 'Missing or oversized'), ('incomplete', 'incomplete'),
    ('malformed', 'Malformed local model'), ('badjson', 'Malformed structured'),
    ('unserved', 'does not serve gemma-4-e4b-it-q4_0'), ('http', 'HTTP request failed'), ('output', 'response limit'),
    ('duplicate_call', 'duplicate local model call'), ('rounds', 'model-round limit'),
    ('calls', 'tool-call limit'), ('unknown_output', 'Forbidden local model output'),
])
def test_unsafe_or_failed_local_model_output_never_becomes_a_completed_report(tmp_path, case, expected):
    source, workflow = captured(tmp_path)
    catalog, _ = catalog_file(tmp_path)
    def respond(body, number):
        context = manifest(body)
        result = final_report(context)
        call = ['same', 'read_incident', {'incident_id': context['id']}]
        if case == 'forbidden':
            call[1] = 'write_machine'
        elif case == 'incident':
            call[2] = {'incident_id': 'another-incident'}
        elif case == 'evidence':
            call[1:] = ['read_evidence', {'reference_id': 999999}]
        elif case == 'arguments':
            call[2] = {'incident_id': context['id'], 'shell': 'anything'}
        elif case == 'citation':
            result['findings'][0]['evidence_ids'] = [999999]
        elif case in ('step', 'signature'):
            proc = context['procedures'][0]
            result['proposed_steps'] = [{'procedure_id': proc['id'], 'procedure_version': proc['version'],
                'source_signature': 'invented' if case == 'signature' else proc['source_signature'],
                'step_id': 'invented' if case == 'step' else 'review-report'}]
        elif case == 'cause':
            result['cause_status'] = 'confirmed_motor_damage'
        elif case == 'empty':
            return 200, completion({'content': ''})
        elif case == 'incomplete':
            return 200, completion({'content': '{"summary": "cut'}, 'length')
        elif case == 'malformed':
            return 200, b'not json'
        elif case == 'badjson':
            return 200, completion({'content': '{'})
        elif case in ('unserved', 'http'):
            return (404 if case == 'unserved' else 500), {'error': {'message': 'raw runtime text must never be shown'}}
        elif case == 'output':
            return 200, b'x' * 262145
        elif case == 'unknown_output':
            return 200, completion({'content': None, 'tool_calls': [{'id': 'web', 'type': 'web_search'}]})
        if case in ('forbidden', 'incident', 'evidence', 'arguments', 'duplicate_call', 'rounds', 'calls'):
            if case == 'rounds':
                call[0] = str(number)
            return 200, calls(*[tuple(call)] * (9 if case == 'calls' else 1))
        return 200, message(result)
    with provider(respond) as (config, requests):
        with application(source, workflow, investigation_config=config, workspace_config=CONFIG, procedure_catalog=catalog) as url:
            incident = post(url, '/api/incidents/sync', {})['incidents'][0]
            run = post(url, f"/api/incidents/{incident['id']}/investigations", {'version': incident['version']})
            finished = wait_run(url, run['id'])
            assert finished['status'] == 'failed' and finished['result'] is None
            assert expected in finished['error'], finished['error']
            assert 'raw runtime text' not in json.dumps(finished)
            assert len(requests) <= get(url, '/api/agents')['limits']['max_rounds'] == 6


def test_missing_local_runtime_fails_visibly_and_names_the_setup_command(tmp_path):
    import socket
    source, workflow = captured(tmp_path)
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        closed = probe.getsockname()[1]
    config = {'model': 'qwen3-4b-instruct-2507', 'base_url': f'http://127.0.0.1:{closed}/v1'}
    with application(source, workflow, investigation_config=config) as url:
        agents = get(url, '/api/agents')
        assert agents['availability'] == 'configured' and agents['model'] == 'qwen3-4b-instruct-2507-q4_k_m'
        incident = post(url, '/api/incidents/sync', {})['incidents'][0]
        run = post(url, f"/api/incidents/{incident['id']}/investigations", {'version': incident['version']})
        finished = wait_run(url, run['id'])
        assert finished['status'] == 'failed' and finished['result'] is None
        assert 'not reachable' in finished['error'] and 'setup-model' in finished['error']


@pytest.mark.parametrize('url', ['https://api.openai.com/v1', 'http://192.0.2.10:11434/v1', 'http://user:x@127.0.0.1:11434/v1'])
def test_only_a_loopback_runtime_can_be_configured(tmp_path, url):
    source, workflow = captured(tmp_path)
    with pytest.raises(ValueError, match='loopback'):
        with application(source, workflow, investigation_config={'model': 'gemma-4-e4b', 'base_url': url}):
            pass


def test_unknown_model_and_hosted_provider_settings_are_rejected(tmp_path):
    source, workflow = captured(tmp_path)
    with pytest.raises(ValueError, match='Unknown local model'):
        with application(source, workflow, investigation_config={'model': 'llama-3.2-3b'}):
            pass
    with pytest.raises(ValueError, match='Invalid server investigator configuration'):
        with application(source, workflow, investigation_config={'model': 'gemma-4-e4b', 'api_key': 'x'}):
            pass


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
        return 200, message(final_report(manifest(body)))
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
    """The limit, not the provider, ends the run: the provider holds its answer far longer than the limit (until
    released), so the run can only have failed in time if the limit cut it off. No wall-clock margin on the runner."""
    from threading import Event
    source, workflow = captured(tmp_path)
    hold = 10  # seconds the provider would keep silent: 200x the .05 s limit
    release, answered = Event(), Event()
    def respond(body, number):
        release.wait(hold)
        answered.set()
        return 200, message(final_report(manifest(body)))
    with provider(respond) as (config, requests):
        config[limit] = .05
        try:
            with application(source, workflow, investigation_config=config) as url:
                incident = post(url, '/api/incidents/sync', {})['incidents'][0]
                started_at = time.monotonic()
                run = post(url, f"/api/incidents/{incident['id']}/investigations", {'version': incident['version']})
                finished = wait_run(url, run['id'])
                assert finished['status'] == 'failed' and expected in finished['error']
                assert not answered.is_set(), 'the run ended only because the provider answered'
                assert time.monotonic() - started_at < hold / 2
                # The provider's late answer changes nothing: the run stays failed.
                release.set()
                assert answered.wait(5)
                time.sleep(.1)
                assert get(url, '/api/investigations/' + run['id'])['status'] == 'failed'
        finally:
            release.set()


def test_replaced_evidence_cannot_be_accepted_by_a_valid_frozen_citation(tmp_path):
    from threading import Event
    source, workflow = captured(tmp_path)
    entered, release = Event(), Event()
    def respond(body, number):
        entered.set()
        release.wait(3)
        return 200, message(final_report(manifest(body)))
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
        return 200, message(final_report(manifest(body)))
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
        context = manifest(body)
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
        context = manifest(body)
        if mode == 'tool':
            return 200, calls(('foreign', 'read_evidence', {'reference_id': foreign['id']}))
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
        return 200, message(final_report(manifest(body)))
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
        context = manifest(body)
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
