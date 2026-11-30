#!/bin/sh
# Check that a spec came through /to-spec and its open tickets through /to-tickets (retro of #83). implement-spec runs
# it first and refuses to start when it fails. It fails unless:
# - the spec body has the `<!-- to-spec -->` marker and the to-spec sections;
# - the spec has open sub-issues, and each carries the `<!-- to-tickets: spec #<spec> -->` marker.
# Prints each problem. Exit 0: pass; 1: a check failed; 2: usage.
# Usage: scripts/check-spec-provenance.sh <spec-number>   (SPEC_REPO=<owner/repo> reads another repository)
set -eu
case "${1:-}" in ''|*[!0-9]*) echo "usage: $0 <spec-number>" >&2; exit 2;; esac
SPEC=$1
REPO=${SPEC_REPO:-mostafa21deyab/My-Startup}
MARK="<!-- to-tickets: spec #$SPEC -->"
failed=0
fail() { echo "FAIL: $*"; failed=1; }

body=$(gh issue view "$SPEC" -R "$REPO" --json body -q .body)
printf '%s\n' "$body" | grep -qF '<!-- to-spec -->' || fail "spec #$SPEC has no <!-- to-spec --> marker (publish it with /to-spec)"
for section in "Problem Statement" "Solution" "User Stories" "Implementation Decisions" "Testing Decisions" \
  "Out of Scope"; do
  printf '%s\n' "$body" | grep -qE "^## $section[[:space:]]*$" || fail "spec #$SPEC has no '## $section' section"
done

# One line per open sub-issue: "<number> <true|false>", true when its body has this spec's to-tickets marker.
tickets=$(gh api --paginate "repos/$REPO/issues/$SPEC/sub_issues" \
  --jq ".[] | select(.state == \"open\") | \"\(.number) \(.body // \"\" | contains(\"$MARK\"))\"")
[ -n "$tickets" ] || fail "spec #$SPEC has no open sub-issues (publish its tickets with /to-tickets)"
printf '%s\n' "$tickets" | while read -r number marked; do
  [ -z "$number" ] || [ "$marked" = true ] || echo "FAIL: ticket #$number has no $MARK marker (publish it with /to-tickets)"
done | grep . && failed=1

if [ "$failed" = 1 ]; then echo "spec #$SPEC: provenance check failed"; exit 1; fi
echo "spec #$SPEC: provenance check passed ($(printf '%s\n' "$tickets" | wc -l | tr -d ' ') open tickets)"
