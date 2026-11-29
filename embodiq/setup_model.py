"""Setup command: download the model file once, then check the local runtime serves it (ADR 0005).

This is the only step that uses the internet. The investigator itself only talks to loopback.
"""
import hashlib
import os
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

from .datasets import fetch
from .local_model import LocalModel

HUB = 'https://huggingface.co'
MODELS_DIR = 'data/models'


def download(profile, target, hub, out):
    revision = getattr(profile, 'revision', 'main')
    return fetch(f'{hub}/{profile.repo}/resolve/{revision}/{profile.file}', target, profile.size, profile.sha256,
                 out, label=f'{profile.file} from {hub}/{profile.repo}')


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


def _weights(weights, directory, hub, out):
    """Download a time-series model's pinned weight files (`model_files.Weights`) once, checking each. Returns
    False when one could not be fetched or checked (already reported)."""
    for name, (size, sha256) in weights.files.items():
        target = directory / name
        if target.is_file() and target.stat().st_size == size and \
                hashlib.sha256(target.read_bytes()).hexdigest() == sha256:
            out(f'✅ Already present: {target}')
            continue
        file = SimpleNamespace(file=name, size=size, sha256=sha256, repo=weights.repo, revision=weights.revision)
        if not download(file, target, hub, out):
            return False
    return True


def setup_tspulse(directory=None, hub=None, out=print, revision='main'):
    """Download the TSPulse weights once at their pinned revision, check them, and fit the healthy limits beside
    them. Returns 0 when TSPulse is ready to score on this machine, else 1. Every problem is reported. Revision
    "dualhead" (the similarity-search revision, #72) is only downloaded and loaded: it has no health limits."""
    from . import tspulse
    weights = tspulse.REVISIONS[revision]
    directory = tspulse.model_dir(directory, revision)
    hub = (hub or os.environ.get('EMBODIQ_MODEL_HUB') or HUB).rstrip('/')
    out(f'TSPulse {revision}: {weights.repo} at {weights.revision[:12]} (Apache-2.0)')
    directory.mkdir(parents=True, exist_ok=True)
    if not _weights(weights, directory, hub, out):
        return 1
    if revision != 'main':
        try:
            tspulse.TSPulseScorer(directory, revision)
        except tspulse.Unavailable as reason:
            out(f'❌ {reason}')
            return 1
        out(f'✅ TSPulse {revision} ready in {directory}, with no network.')
        return 0
    try:
        out('Fitting healthy limits on the simulated healthy runs (seeds 1–12) ...')
        tspulse.load(directory)
    except tspulse.Unavailable as reason:
        out(f'❌ {reason}')
        return 1
    out(f'✅ TSPulse ready; it scores on this machine from {directory}, with no network.')
    return 0


def setup_chronos(directory=None, hub=None, out=print, size='tiny'):
    """Download one Chronos model's weights once at their pinned revision (Chronos-Bolt `size` tiny, small or base,
    or Chronos-2 for size "2"), check them and load them. Returns 0 when it is ready to forecast on this machine,
    else 1. Every problem is reported."""
    from . import early_warning
    weights = early_warning.SIZES[size]
    directory = early_warning.model_dir(directory, size)
    hub = (hub or os.environ.get('EMBODIQ_MODEL_HUB') or HUB).rstrip('/')
    megabytes = sum(s for s, _ in weights.files.values()) / 1e6
    out(f'Chronos early warning: {weights.repo} at {weights.revision[:12]} (Apache-2.0, {megabytes:.0f} MB)')
    directory.mkdir(parents=True, exist_ok=True)
    if not _weights(weights, directory, hub, out):
        return 1
    try:
        if size == '2':
            early_warning.Chronos2Forecaster(directory)
        else:
            early_warning.ChronosForecaster(directory, size)
    except early_warning.Unavailable as reason:
        out(f'❌ {reason}')
        return 1
    out(f'✅ Chronos ready; it forecasts on this machine from {directory}, with no network.')
    return 0
