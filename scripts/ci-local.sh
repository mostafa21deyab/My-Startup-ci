#!/bin/sh
# Run the suite as CI does (.github/workflows/tests.yml): Python 3.12, a locked dev-only env in its own venv,
# no model files, no downloaded datasets and no local model runtime, browser checks required. Extra arguments go to pytest.
# `--print-venv` prints the venv path and exits.
# A log of its output must be your own file (e.g. in your worktree): never share one with another run or agent.
set -eu
cd "$(dirname "$0")/.."
# Its own venv outside $TMPDIR (P10: the OS prunes $TMPDIR files, and a venv that lost its dist-info files gave
# false pytest-asyncio failures), one per worktree (retro #83: two worktrees syncing one venv broke each other's run).
# The default path is keyed by a checksum of the worktree's top-level directory. CI_LOCAL_VENV moves it.
key=$(git rev-parse --show-toplevel | cksum | cut -d " " -f 1)  # POSIX cksum: on every runner
export UV_PROJECT_ENVIRONMENT="${CI_LOCAL_VENV:-${XDG_CACHE_HOME:-$HOME/.cache}/embodiq-ci-local-venv-$key}" UV_PYTHON=3.12
if [ "${1:-}" = --print-venv ]; then echo "$UV_PROJECT_ENVIRONMENT"; exit 0; fi
missing="$(mktemp -d)/missing"  # never created: every model path points here
export EMBODIQ_TSPULSE_DIR="$missing/tspulse" EMBODIQ_CHRONOS_DIR="$missing/chronos"
export EMBODIQ_CHRONOS_SMALL_DIR="$missing/chronos-small" EMBODIQ_CHRONOS_BASE_DIR="$missing/chronos-base"
export EMBODIQ_CHRONOS2_DIR="$missing/chronos-2" EMBODIQ_LIKELY_CAUSES_PHYSICS_DIR="$missing/likely-causes-physics"
export EMBODIQ_CASE_MEMORY_DIR="$missing/case-memory" EMBODIQ_EARLY_WARNING_DIR="$missing/early-warning"
export EMBODIQ_LIKELY_CAUSES_DIR="$missing/likely-causes" EMBODIQ_DATASETS_DIR="$missing/datasets"
export EMBODIQ_MODEL_URL="http://127.0.0.1:9/v1"  # no runtime listens here, as on the runner
export EMBODIQ_REQUIRE_BROWSER=1
export EMBODIQ_PLAYWRIGHT_MODULE="${EMBODIQ_PLAYWRIGHT_MODULE:-$HOME/Library/Caches/embodiq-browser/node_modules/playwright}"
uv sync --locked --group dev
uv run --locked --group dev python -m pytest -q --durations=25 "$@"
