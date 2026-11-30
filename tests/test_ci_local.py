"""scripts/ci-local.sh gives each worktree its own venv by default (retro of #83: two worktrees syncing one shared venv
broke each other's run). The default path is keyed by the worktree's top-level directory; CI_LOCAL_VENV moves it.
Tested through `--print-venv`, which prints the path and exits before anything is synced."""
import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def venv(checkout, **env):
    environment = {k: v for k, v in os.environ.items() if k != "CI_LOCAL_VENV"} | env
    done = subprocess.run(["sh", str(checkout / "scripts" / "ci-local.sh"), "--print-venv"], env=environment,
                          capture_output=True, text=True, timeout=30, check=True)
    return done.stdout.strip()


def worktree(path):
    """A git checkout at `path` holding a copy of ci-local.sh."""
    (path / "scripts").mkdir(parents=True)
    shutil.copy(ROOT / "scripts" / "ci-local.sh", path / "scripts")
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    return path


def test_each_worktree_gets_its_own_venv_under_the_cache(tmp_path):
    cache = tmp_path / "cache"
    one, two = worktree(tmp_path / "one"), worktree(tmp_path / "two")
    first, second = venv(one, XDG_CACHE_HOME=str(cache)), venv(two, XDG_CACHE_HOME=str(cache))
    assert first != second
    assert all(Path(p).parent == cache and Path(p).name.startswith("embodiq-ci-local-venv-") for p in (first, second))
    assert venv(one, XDG_CACHE_HOME=str(cache)) == first  # the same worktree keeps its venv


def test_ci_local_venv_moves_it(tmp_path):
    assert venv(ROOT, CI_LOCAL_VENV=str(tmp_path / "mine")) == str(tmp_path / "mine")
