"""The conveyor demo and the packaging demo, with the local model, with outbound network blocked (ADR 0005)."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

from test_agent_runs import completion, final_report, manifest, message, provider
from test_packaging_demo import model_dir  # noqa: F401  (module fixture)

# Loaded by every Python process started with this directory on PYTHONPATH (the rehearsal's weaker fallback,
# `embodiq.offline`). Loopback stays open; any other address, or a lookup of any other name, is refused and logged.
from embodiq.offline import GUARD


def offline(tmp_path, config):
    guard, log = tmp_path / 'guard', tmp_path / 'blocked.log'
    guard.mkdir()
    (guard / 'sitecustomize.py').write_text(GUARD)
    log.touch()
    return os.environ | {'PYTHONPATH': str(guard), 'EMBODIQ_BLOCK_LOG': str(log),
                         'EMBODIQ_MODEL_URL': config['base_url'], 'EMBODIQ_MODEL': config['model']}, log


def test_network_guard_refuses_outbound_connections(tmp_path):
    environment, log = offline(tmp_path, {'base_url': 'http://127.0.0.1:9/v1', 'model': 'gemma-4-e4b'})
    for target in ("('203.0.113.1', 80)", "('huggingface.co', 443)"):
        result = subprocess.run([sys.executable, '-c', f'import socket; socket.create_connection({target}, timeout=1)'],
                                env=environment, capture_output=True, text=True, timeout=20)
        assert result.returncode != 0 and 'outbound network blocked' in result.stderr
    assert '203.0.113.1' in log.read_text() and 'huggingface.co' in log.read_text()


def test_demo_investigation_completes_through_the_local_model_with_outbound_network_blocked(tmp_path):
    def respond(body, _):
        if body['messages'][0]['role'] != 'system':
            return 200, completion({'content': 'OK'}, 'length')
        return 200, message(final_report(manifest(body)))
    with provider(respond) as (config, requests):
        environment, log = offline(tmp_path, config)
        output, errors = tmp_path / 'demo.log', tmp_path / 'demo-errors.log'
        with output.open('w') as out, errors.open('w') as err:
            process = subprocess.Popen([sys.executable, '-m', 'embodiq', 'demo', '--live-investigation', '--duration', '90'],
                                       env=environment, stdout=out, stderr=err)
            try:
                deadline = time.monotonic() + 80
                while 'Investigation completed' not in output.read_text() and time.monotonic() < deadline:
                    assert process.poll() is None, output.read_text() + errors.read_text()
                    time.sleep(.1)
                process.send_signal(signal.SIGINT)
                process.wait(timeout=15)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
        stdout, stderr = output.read_text(), errors.read_text()
    assert process.returncode == 0, stderr
    assert 'Investigator: local model gemma-4-e4b-it-q4_0' in stdout
    assert 'Investigation completed by local model gemma-4-e4b-it-q4_0' in stdout, stdout + stderr
    assert 'Traceback' not in stderr
    assert all(body['model'] == 'gemma-4-e4b-it-q4_0' for body in requests)
    # The demo loads the model with one tiny request before automatic mode can spend its one attempt (ADR 0003),
    # so a cold load never times out the investigation.
    warm_up, *investigation = requests
    assert 'tools' not in warm_up and 'response_format' not in warm_up and warm_up['max_tokens'] == 1
    assert stdout.index('Local model loaded') < stdout.index('Investigator: local model')
    assert investigation and all(manifest(body) for body in investigation)
    assert log.read_text() == ''


def test_live_demo_without_a_local_runtime_fails_clearly_and_names_the_setup_command(tmp_path):
    environment, log = offline(tmp_path, {'base_url': 'http://127.0.0.1:9/v1', 'model': 'qwen3-4b-instruct-2507'})
    result = subprocess.run([sys.executable, '-m', 'embodiq', 'demo', '--live-investigation', '--duration', '5'],
                            env=environment, capture_output=True, text=True, timeout=40)
    assert result.returncode == 1
    assert 'Local model runtime not reachable' in result.stderr
    assert 'uv run python -m embodiq setup-model --model qwen3-4b-instruct-2507' in result.stderr
    assert 'Traceback' not in result.stderr
    assert log.read_text() == ''


# The packaging demo as `python -m embodiq demo --packaging ...`, with TSPulse and Chronos swapped for the tests'
# fakes at their seams (the default suite has no weights). A canary first: the guard refuses an outbound connection
# inside this very process (not logged, so the run's block log stays the proof).
PACKAGING = '''
import os, socket, sys
sys.path.insert(0, {tests!r})
log = os.environ.pop("EMBODIQ_BLOCK_LOG")
try:
    socket.create_connection(("203.0.113.1", 9), timeout=1)
except PermissionError:
    print("Network guard active in the demo process", flush=True)
os.environ["EMBODIQ_BLOCK_LOG"] = log
from embodiq import packaging_demo
from test_early_warning import FakeForecaster
from test_tspulse import HEALTH

def health_model(simulator=None):
    print("TSPulse health score on: fake scorer (tests), at its seam.", flush=True)
    return HEALTH

def forecaster():
    print("Chronos early warning on: fake forecaster (tests), at its seam.", flush=True)
    return FakeForecaster()

packaging_demo.health_model, packaging_demo.forecaster = health_model, forecaster
sys.argv = ["embodiq", *{argv!r}]
from embodiq.__main__ import main
main()
'''


def wording(body, _):
    """The full story's fake local model behind the loopback provider: answers the load request, then words each
    explanation from its prompt's view of the pack: an incident episode's, or a warning episode's (#75) by the
    warning's own wording, told apart by the writer's instructions. The read-only investigator (the watch starts it
    on episodes with no pack to word) gets its own answers: read every reference, then the structured report."""
    from test_agent_runs import calls
    from test_model_explanation import worded
    from test_warning_episodes import worded as worded_warning
    if body['max_tokens'] == 1:
        return 200, completion({'content': 'OK'})
    schema = (body.get('response_format') or {}).get('json_schema', {}).get('name')
    if body.get('tools') or schema == 'incident_report':
        context = manifest(body)
        if body.get('tools'):  # its tool round: read each reference in scope
            return 200, calls(*((f"read-{n}", 'read_evidence', {'reference_id': reference['id']})
                                for n, reference in enumerate(context['references'])))
        return 200, message(final_report(context))
    warning = body['messages'][0]['content'].startswith('You word the explanation of an early warning')
    view = json.loads(body['messages'][-1]['content'])
    return 200, completion({'content': json.dumps((worded_warning if warning else worded)(view))})


def test_the_full_story_fake_model_answers_the_read_only_investigator_too(tmp_path):
    """The demo's watch also starts the read-only investigator (tools, then a structured report) on episodes with no
    evidence pack to word. The full story's fake answered its manifest as if it were a pack (KeyError 'evidence',
    four per run, logged by the loopback server even when the test passed): it must answer the tool rounds."""
    from test_agent_runs import captured, wait_run
    from test_incidents import application, post
    source, workflow = captured(tmp_path)
    with provider(wording) as (config, requests):
        with application(source, workflow, investigation_config=config) as url:
            incident = post(url, "/api/incidents/sync", {})["incidents"][0]
            started = post(url, f"/api/incidents/{incident['id']}/investigations", {"version": incident["version"]})
            run = wait_run(url, started["id"])
    assert run["status"] == "completed", run["error"]
    assert [a["tool"] for a in run["activity"]] == ["read_evidence"] * len(manifest(requests[-1])["references"])


def test_the_full_story_fake_model_words_a_warning_episode_too(tmp_path):
    """The demo words the warning episode it opens before a stop (#84) through the same loopback model as each
    incident episode. A warning pack has no fault report and its warning fact has no from/to, so the fake must word
    it as a warning (as `test_model_explanation`'s automatic-flow test does), or the full story fails whenever the
    warning opens in time."""
    from datetime import datetime, timezone
    from embodiq import writer
    from conftest import FakeChatModel
    from test_warning_episodes import detail, opened, rising, served, wait_for
    evidence = tmp_path / 'evidence.sqlite'
    rising(evidence, datetime.now(timezone.utc))
    with served(tmp_path, evidence) as url:
        [episode] = opened(url)
        pack = wait_for(lambda: (v := detail(url, episode))['evidence_pack'] and v, 30)['evidence_pack']

    class Loopback(FakeChatModel):  # the writer's chat seam, answered as the loopback provider answers it
        def chat(self, messages, *, timeout, tools=None, schema=None, max_tokens=2400):
            choice = wording({'messages': messages, 'max_tokens': max_tokens}, 1)[1]['choices'][0]
            return {'content': choice['message']['content'], 'tool_calls': [],
                    'finish_reason': choice['finish_reason']}
    shown = writer.write(pack, Loopback(), timeout=5)
    assert shown['writer'] == 'model', shown['explanation'].get('fallback')


def test_the_packaging_full_story_runs_every_model_layer_with_outbound_network_blocked(tmp_path, model_dir):
    """ADR 0005: "a test with the network blocked proves it", for the packaging demo. The default full story plays
    with every layer on (bands, TSPulse, likely causes, early warning with Chronos, case memory, the incident
    explanation by the local model, the scorecard), every Python process started with the in-process guard. No
    connection left loopback. The guard does not cover Mosquitto (not Python); `embodiq rehearse` blocks at the OS
    level.

    Spec Seam 1, the no-cause similar episode: maintenance resolves the third stop (the sealer's first valve stop)
    with no cause found, so the sealer's second valve stop shows it as a similar episode ("no cause found last
    time"), never as a case match. (`test_packaging_demo`'s full story confirms that stop's cause instead: a case
    match and a recurrence. In the full story only those two stops are close, so one run cannot show both.)"""
    import re
    from test_packaging_demo import get as get_json, post as post_json

    def until(text, seconds):
        deadline = time.monotonic() + seconds
        while text not in output.read_text():
            assert process.poll() is None, output.read_text() + errors.read_text()
            assert time.monotonic() < deadline, f'no {text!r} in time:\n' + output.read_text()
            time.sleep(0.1)

    argv = ['demo', '--packaging', '--simulator', 'legacy', '--run-seconds', '30', '--duration', '8', '--likely-causes-model', model_dir,
            '--live-investigation']
    with provider(wording) as (config, requests):
        environment, log = offline(tmp_path, config)
        output, errors = tmp_path / 'demo.log', tmp_path / 'demo-errors.log'
        code = PACKAGING.format(tests=str(Path(__file__).parent), argv=argv)
        with output.open('w') as out, errors.open('w') as err:
            process = subprocess.Popen([sys.executable, '-c', code], env=environment, stdout=out, stderr=err)
            try:
                until('(3 of 6)', 240)
                url = re.search(r'Live board: (http://127\.0\.0\.1:\d+)', output.read_text())[1]
                faults = lambda: [i for i in reversed(get_json(url, '/api/incidents')['incidents'])  # noqa: E731
                                  if i['kind'] == 'fault']
                third = faults()[2]
                post_json(url, f"/api/incidents/{third['id']}/transition", {
                    'version': get_json(url, f"/api/incidents/{third['id']}")['version'], 'actor': 'Demo maintenance',
                    'status': 'resolved', 'note': 'Restarted, no cause found'})
                until('Run ended', 300)
                sixth = faults()[5]
                remembered = get_json(url, f"/api/incidents/{sixth['id']}")['case_memory']
                process.wait(timeout=120)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
        stdout, stderr = output.read_text(), errors.read_text()
    assert process.returncode == 0, stdout + stderr
    assert 'Traceback' not in stderr, stderr
    assert 'Network guard active in the demo process' in stdout
    for layer in ('TSPulse health score on: fake scorer', 'Chronos early warning on: fake forecaster',
                  'Case memory on: ', 'Loading local model gemma-4-e4b-it-q4_0', 'Fault scenario: full-story',
                  '(6 of 6)', 'Run ended', 'Scorecard: ', 'Demo stopped'):
        assert layer in stdout, (layer, stdout)
    assert stdout.count('An inference from the evidence, not a confirmed cause.') == 6  # likely causes, each episode
    assert stdout.count('written by the local model') >= 1
    assert any(body['max_tokens'] != 1 for body in requests), 'the local model was asked over loopback'
    assert log.read_text() == '', 'no outbound connection at runtime: ' + log.read_text()
    # The no-cause similar episode, shown as specified: context, never a case match or a recurrence.
    assert (third['source'], sixth['source']) == ('sealer-sim', 'sealer-sim')
    assert [s['incident_id'] for s in remembered['similar_episodes']] == [third['id']], remembered
    assert remembered['similar_episodes'][0]['resolution_note'] == 'Restarted, no cause found'
    assert remembered['cases'] == [] and remembered['recurrence'] is None
    assert ('Case memory: similar to an episode resolved with no cause found (Restarted, no cause found). Inferred '
            'from earlier episodes, not a confirmed cause.') in stdout
