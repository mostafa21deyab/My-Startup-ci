"""Model file defaults in a git worktree: a model the worktree's own data/ lacks is read from the main checkout's
data/ (found through `git rev-parse --git-common-dir`); the env var and the worktree's own copy still win."""

import subprocess

import pytest

from embodiq import early_warning, tspulse
from embodiq.model_files import likely_causes_dir

MODELS = [(tspulse.WEIGHTS.env, tspulse.WEIGHTS.default_dir, tspulse.model_dir),
          (early_warning.WEIGHTS.env, early_warning.WEIGHTS.default_dir, early_warning.model_dir),
          ("EMBODIQ_LIKELY_CAUSES_DIR", "data/models/likely-causes", likely_causes_dir)]


def git(*args, cwd):
    subprocess.run(["git", "-c", "user.name=test", "-c", "user.email=test@example.invalid", *args], cwd=cwd,
                   check=True, capture_output=True)


@pytest.fixture
def checkouts(tmp_path, monkeypatch):
    """(main checkout, worktree of it); the shell is in the worktree."""
    main, worktree = tmp_path / "main", tmp_path / "worktree"
    main.mkdir()
    git("init", "-q", cwd=main)
    git("commit", "-q", "--allow-empty", "-m", "start", cwd=main)
    git("worktree", "add", "-q", str(worktree), cwd=main)
    monkeypatch.chdir(worktree)
    for env, _, _ in MODELS:
        monkeypatch.delenv(env, raising=False)
    return main, worktree


@pytest.mark.parametrize("env, default, find", MODELS)
def test_a_worktree_without_the_model_reads_the_main_checkouts_copy(checkouts, env, default, find):
    main, _ = checkouts
    (main / default).mkdir(parents=True)
    assert find().resolve() == (main / default).resolve()


@pytest.mark.parametrize("env, default, find", MODELS)
def test_the_worktrees_own_copy_wins(checkouts, env, default, find):
    main, worktree = checkouts
    (main / default).mkdir(parents=True)
    (worktree / default).mkdir(parents=True)
    assert find().resolve() == (worktree / default).resolve()


@pytest.mark.parametrize("env, default, find", MODELS)
def test_the_env_var_wins(checkouts, monkeypatch, tmp_path, env, default, find):
    main, _ = checkouts
    (main / default).mkdir(parents=True)
    monkeypatch.setenv(env, str(tmp_path / "missing"))
    assert find() == tmp_path / "missing"


@pytest.mark.parametrize("env, default, find", MODELS)
def test_with_no_copy_anywhere_a_worktree_sets_up_into_the_main_checkout(checkouts, env, default, find):
    # P64: setup run from a worktree saved the weights into the worktree, which may be cleaned away with it.
    main, _ = checkouts
    assert find().resolve() == (main / default).resolve()


def test_in_the_main_checkout_the_default_is_the_repos_data_path(checkouts, monkeypatch):
    main, _ = checkouts
    monkeypatch.chdir(main)
    assert likely_causes_dir().resolve() == (main / "data/models/likely-causes").resolve()


def test_outside_git_the_default_is_the_repos_data_path(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("EMBODIQ_LIKELY_CAUSES_DIR", raising=False)
    assert str(likely_causes_dir()) == "data/models/likely-causes"
