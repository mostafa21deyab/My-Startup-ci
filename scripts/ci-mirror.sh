#!/bin/sh
# Run GitHub CI for a commit on the public mirror mostafa21deyab/My-Startup-ci (the private repo's Actions are blocked).
# Pushes a filtered snapshot to ci/<short-sha> and starts tests.yml by hand. Prints the run id.
# Filter: never publish investor/competitor material: docs/demo/, docs/pitch/, docs/HYPOTHESES.md, and any
# docs/research/ note the mirror's main doesn't already carry. The workflow file comes from the mirror's main
# (it has the workflow_dispatch trigger); jobs are the same.
# Usage: scripts/ci-mirror.sh <commit-ish>
set -eu
REF=${1:?commit-ish}
MIRROR=mostafa21deyab/My-Startup-ci
SHA=$(git rev-parse "$REF^{commit}"); SHORT=$(printf %.7s "$SHA")
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
gh api "repos/$MIRROR/git/trees/main?recursive=1" --jq '.tree[]|select(.type=="blob")|.path' | sort > "$TMP/mirror.txt"
gh api "repos/$MIRROR/contents/.github/workflows/tests.yml?ref=main" --jq .content | base64 -d > "$TMP/tests.yml"
export GIT_INDEX_FILE="$TMP/index"
git read-tree "$SHA"
{ git ls-tree -r --name-only "$SHA" -- docs/demo docs/pitch docs/HYPOTHESES.md
  git ls-tree -r --name-only "$SHA" -- docs/research | sort | comm -23 - "$TMP/mirror.txt"; } > "$TMP/excluded.txt"
[ -s "$TMP/excluded.txt" ] && xargs git rm --cached -q < "$TMP/excluded.txt"
BLOB=$(git hash-object -w "$TMP/tests.yml")
git update-index --cacheinfo "100644,${BLOB},.github/workflows/tests.yml"
COMMIT=$(git commit-tree "$(git write-tree)" -m "CI snapshot of $SHORT (filtered)")
unset GIT_INDEX_FILE
echo "excluded from the public mirror:" >&2; sed 's/^/  /' "$TMP/excluded.txt" >&2
git push -q -f "git@github.com:$MIRROR.git" "${COMMIT}:refs/heads/ci/${SHORT}"
sleep 3
gh workflow run tests.yml -R "$MIRROR" --ref "ci/${SHORT}"
sleep 8
gh run list -R "$MIRROR" --branch "ci/${SHORT}" --limit 1 --json databaseId -q '.[0].databaseId'
