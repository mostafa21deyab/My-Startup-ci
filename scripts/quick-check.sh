#!/bin/sh
# Instant checks, run before the test suite: pyflakes rules through ruff, a syntax check of the browser JS, and the
# fast word guards. Used by CI (quick-check job) and .githooks/pre-commit.
set -e
cd "$(dirname "$0")/.."
uv run --group dev ruff check .
for file in embodiq/*.js; do node --check "$file"; done
# Fast guards (retro #83): static scans with no server, so banned words fail at commit time, not after the suite.
# Keep this step under ~15 s. A guard listed here must not need conftest.py (stdlib only).
uv run --group dev python -m pytest -q --noconftest -p no:cacheprovider \
  tests/test_glossary_guard.py tests/test_known_flaky.py
echo "quick checks passed"
