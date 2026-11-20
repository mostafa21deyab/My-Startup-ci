"""The setup command: download the model file once, then report what is missing (ADR 0005)."""
from contextlib import contextmanager
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import subprocess
import sys
from threading import Thread

from embodiq.local_model import ModelProfile
from embodiq.setup_model import setup_model
from test_agent_runs import provider
from test_offline_demo import offline

WEIGHTS = b'GGUF tiny fake weights' * 100
TINY = ModelProfile('tiny', 'Tiny test model', 'tiny-q4', 'example/tiny-gguf', 'tiny.gguf', len(WEIGHTS),
                    hashlib.sha256(WEIGHTS).hexdigest())


@contextmanager
def hub(content=WEIGHTS):
    """A small fake model hub serving one file at the Hugging Face download path."""
    downloads = []
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            downloads.append(self.path)
            if self.path != '/example/tiny-gguf/resolve/main/tiny.gguf':
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header('Content-Length', str(len(content)))
            self.end_headers()
            self.wfile.write(content)
        def log_message(self, *_):
            pass
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f'http://127.0.0.1:{server.server_port}', downloads
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def run(*args, **options):
    lines = []
    code = setup_model(*args, out=lines.append, **options)
    return code, '\n'.join(lines)


def test_setup_downloads_the_model_file_once_and_reports_ready_when_the_runtime_serves_it(tmp_path):
    with hub() as (address, downloads), provider(lambda *_: (500, {}), served=('tiny-q4',)) as (config, _):
        code, text = run(TINY, tmp_path, config['base_url'], hub=address)
        assert code == 0, text
        assert (tmp_path / 'tiny.gguf').read_bytes() == WEIGHTS
        assert not list(tmp_path.glob('*.part'))
        assert 'Downloaded' in text and 'ready' in text
        code, text = run(TINY, tmp_path, config['base_url'], hub=address)
        assert code == 0 and len(downloads) == 1
        assert 'already present' in text


def test_check_only_reports_a_missing_model_file_and_runtime_without_downloading(tmp_path):
    with hub() as (address, downloads):
        code, text = run(TINY, tmp_path, 'http://127.0.0.1:9/v1', check_only=True, hub=address)
    assert code == 1 and downloads == []
    assert f"Model file missing: {tmp_path / 'tiny.gguf'}" in text
    assert 'Local model runtime not reachable at http://127.0.0.1:9/v1' in text
    assert f"llama-server -m {tmp_path / 'tiny.gguf'} --alias tiny-q4 --port 9 --jinja" in text


def test_an_ollama_runtime_listing_the_model_with_its_latest_tag_counts_as_serving_it(tmp_path):
    (tmp_path / 'tiny.gguf').write_bytes(WEIGHTS)
    with provider(lambda *_: (500, {}), served=('tiny-q4:latest',)) as (config, _):
        code, text = run(TINY, tmp_path, config['base_url'], check_only=True)
    assert code == 0, text


def test_a_runtime_that_does_not_serve_the_model_is_reported(tmp_path):
    (tmp_path / 'tiny.gguf').write_bytes(WEIGHTS)
    with provider(lambda *_: (500, {}), served=('other-model',)) as (config, _):
        code, text = run(TINY, tmp_path, config['base_url'], check_only=True)
    assert code == 1
    assert 'does not serve tiny-q4' in text and 'other-model' in text


def test_a_corrupt_download_is_discarded_and_reported(tmp_path):
    with hub(b'x' * len(WEIGHTS)) as (address, _):
        code, text = run(TINY, tmp_path, 'http://127.0.0.1:9/v1', hub=address)
    assert code == 1
    assert 'checksum' in text
    assert list(tmp_path.iterdir()) == []


def test_setup_command_reports_missing_default_model_and_runtime_with_network_blocked(tmp_path):
    environment, log = offline(tmp_path, {'base_url': 'http://127.0.0.1:9/v1', 'model': 'gemma-4-e4b'})
    result = subprocess.run([sys.executable, '-m', 'embodiq', 'setup-model', '--check-only',
                             '--models-dir', str(tmp_path / 'models')], env=environment, capture_output=True, text=True, timeout=30)
    assert result.returncode == 1, result.stderr
    assert 'Gemma 4 E4B' in result.stdout
    assert 'Model file missing' in result.stdout and 'gemma-4-E4B_q4_0-it.gguf' in result.stdout
    assert 'Local model runtime not reachable' in result.stdout
    assert 'Traceback' not in result.stderr and log.read_text() == ''


def test_setup_command_selects_the_backup_model_by_configuration(tmp_path):
    environment, _ = offline(tmp_path, {'base_url': 'http://127.0.0.1:9/v1', 'model': 'qwen3-4b-instruct-2507'})
    result = subprocess.run([sys.executable, '-m', 'embodiq', 'setup-model', '--check-only',
                             '--models-dir', str(tmp_path / 'models')], env=environment, capture_output=True, text=True, timeout=30)
    assert result.returncode == 1
    assert 'Qwen3-4B-Instruct-2507' in result.stdout and 'Qwen3-4B-Instruct-2507-Q4_K_M.gguf' in result.stdout
