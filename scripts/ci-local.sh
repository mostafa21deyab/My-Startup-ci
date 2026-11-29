#!/bin/sh
# Run the suite as CI does (.github/workflows/tests.yml): Python 3.12, a locked dev-only env in its own venv,
# no model files, no downloaded datasets and no local model runtime, browser checks required. Extra arguments go to pytest.
set -eu
cd "$(dirname "$0")/.."
missing="$(mktemp -d)/missing"  # never created: every model path points here
# Its own venv outside $TMPDIR (P10: the OS prunes $TMPDIR files, and a venv that lost its dist-info files gave
# false pytest-asyncio failures). CI_LOCAL_VENV moves it.
export UV_PROJECT_ENVIRONMENT="${CI_LOCAL_VENV:-${XDG_CACHE_HOME:-$HOME/.cache}/embodiq-ci-local-venv}" UV_PYTHON=3.12
export EMBODIQ_TSPULSE_DIR="$missing/tspulse" EMBODIQ_CHRONOS_DIR="$missing/chronos"
export EMBODIQ_CHRONOS_SMALL_DIR="$missing/chronos-small" EMBODIQ_CHRONOS_BASE_DIR="$missing/chronos-base"
export EMBODIQ_CHRONOS2_DIR="$missing/chronos-2" EMBODIQ_LIKELY_CAUSES_PHYSICS_DIR="$missing/likely-causes-physics"
export EMBODIQ_CASE_MEMORY_DIR="$missing/case-memory" EMBODIQ_EARLY_WARNING_DIR="$missing/early-warning"
export EMBODIQ_LIKELY_CAUSES_DIR="$missing/likely-causes" EMBODIQ_DATASETS_DIR="$missing/datasets"
export EMBODIQ_WARNING_CAUSES_PHYSICS_DIR="$missing/warning-causes-physics"
export EMBODIQ_WARNING_CAUSES_LEGACY_DIR="$missing/warning-causes-legacy"
export EMBODIQ_MODEL_URL="http://127.0.0.1:9/v1"  # no runtime listens here, as on the runner
export EMBODIQ_REQUIRE_BROWSER=1
export EMBODIQ_PLAYWRIGHT_MODULE="${EMBODIQ_PLAYWRIGHT_MODULE:-$HOME/Library/Caches/embodiq-browser/node_modules/playwright}"
uv sync --locked --group dev
uv run --locked --group dev python -m pytest -q --durations=25 "$@"
