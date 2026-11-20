"""Setup command: download the model file once, then check the local runtime serves it (ADR 0005).

This is the only step that uses the internet. The investigator itself only talks to loopback.
"""
import hashlib
import os
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit
from urllib.request import urlopen

from .local_model import LocalModel

HUB = 'https://huggingface.co'
MODELS_DIR = 'data/models'


def download(profile, target, hub, out):
    part = target.with_name(target.name + '.part')
    digest, size, shown = hashlib.sha256(), 0, 0
    shown_size = f'{profile.size / 1e9:.2f} GB' if profile.size >= 1e8 else f'{profile.size / 1e6:.1f} MB'
    out(f'Downloading {profile.file} ({shown_size}) from {hub}/{profile.repo} ...')
    revision = getattr(profile, 'revision', 'main')
    try:
        with urlopen(f'{hub}/{profile.repo}/resolve/{revision}/{profile.file}', timeout=60) as response, part.open('wb') as file:
            while chunk := response.read(1 << 20):
                file.write(chunk)
                digest.update(chunk)
                size += len(chunk)
                if size > profile.size:
                    break
                if size * 10 // profile.size > shown:
                    shown = size * 10 // profile.size
                    out(f'  {shown * 10}%')
    except OSError as error:
        part.unlink(missing_ok=True)
        out(f'❌ Download failed: {error}. Check the internet connection for this one-time setup and retry.')
        return False
    if size != profile.size or digest.hexdigest() != profile.sha256:
        part.unlink(missing_ok=True)
        out('❌ Downloaded file failed its size or checksum check; it was discarded. Retry the setup command.')
        return False
    part.replace(target)
    out(f'✅ Downloaded {target}')
    return True


def setup_model(profile, models_dir=MODELS_DIR, base_url=None, check_only=False, hub=None, out=print):
    """Returns 0 when the model file is present and the runtime serves it, else 1. Every problem is reported."""
    directory = Path(models_dir)
    target = directory / profile.file
    runtime = LocalModel(base_url, profile) if base_url else LocalModel(model=profile)
    out(f'Local model: {profile.title} ({profile.id}, {profile.license})')
    if target.is_file() and target.stat().st_size == profile.size:
        out(f'✅ Model file already present: {target}')
        present = True
    elif check_only:
        out(f'❌ Model file missing: {target}\n   Download it once: uv run python -m embodiq setup-model --model {profile.id}')
        present = False
    else:
        directory.mkdir(parents=True, exist_ok=True)
        present = download(profile, target, (hub or os.environ.get('EMBODIQ_MODEL_HUB') or HUB).rstrip('/'), out)
    state = runtime.status()
    port = urlsplit(runtime.url).port or 80
    # An investigation prompt reaches ~3.8k tokens before the report; Ollama's default 4096 context is too tight.
    start = (f'   Start it with llama.cpp: llama-server -m {target} --alias {profile.served_name} --port {port} --jinja -c 8192\n'
             f'   or with Ollama: write a Modelfile with "FROM {target}" and "PARAMETER num_ctx 8192", run '
             f'ollama create {profile.served_name} -f Modelfile, then ollama serve')
    if state['runtime'] != 'ready':
        out(f"❌ {state['error'].split(';')[0]}. Install llama.cpp or Ollama on this machine.\n{start}")
    elif state['model'] != 'ready':
        out(f"❌ Local model runtime at {runtime.url} does not serve {profile.served_name} "
            f"(serves: {', '.join(state['served']) or 'nothing'}).\n{start}")
    else:
        out(f'✅ Local model runtime at {runtime.url} serves {profile.served_name}')
    ready = present and state['runtime'] == 'ready' and state['model'] == 'ready'
    out('✅ Local model ready; investigations run on this machine.' if ready else '❌ Local model not ready.')
    return 0 if ready else 1


def setup_tspulse(directory=None, hub=None, out=print):
    """Download the TSPulse weights once at their pinned revision, check them, and fit the healthy limits beside
    them. Returns 0 when TSPulse is ready to score on this machine, else 1. Every problem is reported."""
    from . import tspulse
    directory = tspulse.model_dir(directory)
    hub = (hub or os.environ.get('EMBODIQ_MODEL_HUB') or HUB).rstrip('/')
    out(f'TSPulse health score: {tspulse.REPO} at {tspulse.REVISION[:12]} (Apache-2.0)')
    directory.mkdir(parents=True, exist_ok=True)
    for name, (size, sha256) in tspulse.FILES.items():
        target = directory / name
        if target.is_file() and target.stat().st_size == size and \
                hashlib.sha256(target.read_bytes()).hexdigest() == sha256:
            out(f'✅ Already present: {target}')
            continue
        file = SimpleNamespace(file=name, size=size, sha256=sha256, repo=tspulse.REPO, revision=tspulse.REVISION)
        if not download(file, target, hub, out):
            return 1
    try:
        out('Fitting healthy limits on the simulated healthy runs (seeds 1–12) ...')
        tspulse.load(directory)
    except tspulse.Unavailable as reason:
        out(f'❌ {reason}')
        return 1
    out(f'✅ TSPulse ready; it scores on this machine from {directory}, with no network.')
    return 0


def setup_chronos(directory=None, hub=None, out=print):
    """Download the Chronos-Bolt tiny weights once at their pinned revision, check them and load them. Returns 0
    when Chronos is ready to forecast on this machine, else 1. Every problem is reported."""
    from . import early_warning
    directory = early_warning.model_dir(directory)
    hub = (hub or os.environ.get('EMBODIQ_MODEL_HUB') or HUB).rstrip('/')
    out(f'Chronos early warning: {early_warning.REPO} at {early_warning.REVISION[:12]} (Apache-2.0)')
    directory.mkdir(parents=True, exist_ok=True)
    for name, (size, sha256) in early_warning.FILES.items():
        target = directory / name
        if target.is_file() and target.stat().st_size == size and \
                hashlib.sha256(target.read_bytes()).hexdigest() == sha256:
            out(f'✅ Already present: {target}')
            continue
        file = SimpleNamespace(file=name, size=size, sha256=sha256, repo=early_warning.REPO,
                               revision=early_warning.REVISION)
        if not download(file, target, hub, out):
            return 1
    try:
        early_warning.ChronosForecaster(directory)
    except early_warning.Unavailable as reason:
        out(f'❌ {reason}')
        return 1
    out(f'✅ Chronos ready; it forecasts on this machine from {directory}, with no network.')
    return 0
