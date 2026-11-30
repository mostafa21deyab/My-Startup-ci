## Agent skills

### Issue tracker

Track issues and specs in GitHub Issues for `mostafa21deyab/My-Startup`. Read `docs/agents/issue-tracker.md` before working with tickets.

### Triage labels

Use Matt's five default triage labels. Read `docs/agents/triage-labels.md` before assigning triage state.

### Coding standards

Read `CODING_STANDARDS.md` before writing or reviewing code.

### Domain docs

Use a single-context layout under `docs/`: `docs/GLOSSARY.md` and `docs/adr/`. Read `docs/agents/domain.md` before exploring the codebase or creating domain documentation.

### CI gate

This repo's GitHub Actions do not start. After pushing a merge, run `scripts/ci-mirror.sh <pushed-sha>` and `gh run watch <id> -R mostafa21deyab/My-Startup-ci --exit-status`. A merge is done only when that run is green. Locally, run the tests the change affects. See README "Repeat the experiment". Never push anything else to the mirror.
