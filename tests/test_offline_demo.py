"""The existing conveyor demo, investigated by a local model with outbound network blocked (ADR 0005)."""
import os
import signal
import subprocess
import sys
import time

from test_agent_runs import completion, final_report, manifest, message, provider

# Loaded by every Python process started with this directory on PYTHONPATH. Loopback stays open;
# any other address, or a lookup of any other name, is refused and logged.
GUARD = '''
import os, socket
LOOPBACK = {'127.0.0.1', '::1', 'localhost'}
def refuse(target):
    with open(os.environ['EMBODIQ_BLOCK_LOG'], 'a') as log:
        log.write(repr(target) + '\\n')
    raise PermissionError('outbound network blocked by test: %r' % (target,))
def checked(original):
    def call(self, address, *args):
        if self.family in (socket.AF_INET, socket.AF_INET6) and address[0] not in LOOPBACK:
            refuse(address)
        return original(self, address, *args)
    return call
socket.socket.connect = checked(socket.socket.connect)
socket.socket.connect_ex = checked(socket.socket.connect_ex)
lookup = socket.getaddrinfo
def getaddrinfo(host, *args, **kwargs):
    if host not in LOOPBACK and host is not None:
        refuse(host)
    return lookup(host, *args, **kwargs)
socket.getaddrinfo = getaddrinfo
def sendto(self, data, *args):
    if args[-1][0] not in LOOPBACK:
        refuse(args[-1])
    return send(self, data, *args)
send = socket.socket.sendto
socket.socket.sendto = sendto
'''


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
        assert result.returncode != 0 and 'outbound network blocked by test' in result.stderr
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
