"""Local weight files of the time-series models (TSPulse, Chronos; ADR 0005): where they live, the check that they
are all there, and loading them with the network off. `python -m embodiq setup-tspulse` / `setup-chronos`
download them once (`embodiq.setup_model`)."""

from dataclasses import dataclass
import os
from pathlib import Path


class Unavailable(Exception):
    """A model cannot run here; the message says what is missing and how to set it up."""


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
        return Path(directory or os.environ.get(self.env) or self.default_dir)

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
