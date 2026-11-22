#!/bin/sh
# Instant checks, run before the test suite: pyflakes rules through ruff, and a syntax check of the browser JS.
# Used by CI (quick-check job) and .githooks/pre-commit.
set -e
cd "$(dirname "$0")/.."
uv run --group dev ruff check .
for file in embodiq/*.js; do node --check "$file"; done
echo "quick checks passed"
