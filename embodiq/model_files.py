"""Local weight files of the time-series models (TSPulse, Chronos; ADR 0005): where they live, the check that they
are all there, and loading them with the network off. `python -m embodiq setup-tspulse` / `setup-chronos`
download them once (`embodiq.setup_model`)."""

from dataclasses import dataclass
import os
from pathlib import Path
import subprocess


class Unavailable(Exception):
    """A model cannot run here; the message says what is missing and how to set it up."""


def default_dir(env, relative):
    """A model directory: `env` when set; else `relative` (under the repo's data/). In a git worktree that lacks
    it, the main checkout's, so worktrees share one set of model files, and a setup run from a worktree saves there
    too, not into a worktree that may be cleaned away (P64)."""
    if os.environ.get(env):
        return Path(os.environ[env])
    path = Path(relative)
    if not path.exists():
        main = _main_checkout()
        if main is not None:
            return main / relative
    return path


def _main_checkout():
    """The main checkout of the git repo here (the parent of `git rev-parse --git-common-dir`), or None."""
    try:
        common = subprocess.run(["git", "rev-parse", "--git-common-dir"], capture_output=True, text=True,
                                timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return Path(common).resolve().parent if common else None


def likely_causes_dir(simulator=None):
    """The trained likely-causes model's default directory for the simulated cell whose incidents it learns from
    (EMBODIQ_LIKELY_CAUSES_DIR moves the legacy cell's, EMBODIQ_LIKELY_CAUSES_PHYSICS_DIR the physics cell's)."""
    if simulator in (None, "legacy"):
        return default_dir("EMBODIQ_LIKELY_CAUSES_DIR", "data/models/likely-causes")
    return default_dir(f"EMBODIQ_LIKELY_CAUSES_{simulator.upper()}_DIR", f"data/models/likely-causes-{simulator}")


def warning_causes_dir(simulator=None):
    """The trained warning-time likely-causes model's default directory for the simulated cell it learns from
    (EMBODIQ_WARNING_CAUSES_LEGACY_DIR or EMBODIQ_WARNING_CAUSES_PHYSICS_DIR moves it)."""
    simulator = simulator or "legacy"
    return default_dir(f"EMBODIQ_WARNING_CAUSES_{simulator.upper()}_DIR", f"data/models/warning-causes-{simulator}")


def case_memory_dir():
    """Where `calibrate-case-memory` keeps the physics cell's generated incidents for case memory
    (EMBODIQ_CASE_MEMORY_DIR moves it)."""
    return default_dir("EMBODIQ_CASE_MEMORY_DIR", "data/models/case-memory")


@dataclass(frozen=True)
class Weights:
    """One model's pinned weight files: {name: (size in bytes, sha256)} from `repo` at `revision`. `env` names
    the variable that moves `default_dir`; `setup` is the command that downloads them; `group` the uv dependency
    group its runtime needs."""
    label: str
    repo: str
    revision: str
    files: dict
    env: str
    default_dir: str
    setup: str
    group: str
    unavailable: type = Unavailable

    @property
    def version(self):
        return self.files["model.safetensors"][1][:12]

    def directory(self, directory=None):
        return Path(directory) if directory else default_dir(self.env, self.default_dir)

    def check(self, directory=None):
        """The weight directory, after checking every file is there at its pinned size (raises `unavailable`).
        Also turns the Hugging Face libraries offline: they load these files only, never the network."""
        directory = self.directory(directory)
        for name, (size, _) in self.files.items():
            path = directory / name
            if not path.is_file() or path.stat().st_size != size:
                raise self.unavailable(f"{self.label} weights missing in {directory} ({name}); download them once: "
                                       f"{self.setup}")
        os.environ["HF_HUB_OFFLINE"] = os.environ["TRANSFORMERS_OFFLINE"] = "1"
        return directory

    def missing_runtime(self, error, package):
        """The `unavailable` error for an ImportError of torch or `package`."""
        return self.unavailable(f"{self.label} needs torch and {package} ({error.name} missing): "
                                f"uv sync --group dev --group {self.group}")
