---
name: implement-spec
description: "Implement the result of /to-spec and /to-tickets in code."
disable-model-invocation: true
---

You have been provided a spec. This spec should have tickets associated with it, describing how to implement the spec.

The issue tracker should have been provided to you. If not, tell the user to run `/setup-matt-pocock-skills`.

The goal is the entire spec implemented on a single **integration branch**, with every ticket resolved the way the issue tracker closes work.

The tickets are not a list of steps. They are a **task graph** with blocking relationships between them. This means there is always a **frontier** of tickets which are ready to be grabbed.

Communication to and from subagents should be sparse. Communicate primarily through **context pointers**: to the spec, tickets, research notes, and previous commits. Don't duplicate information already available via pointers.

**Implementer subagents** should be run in the background where possible for maximum concurrency.

## Steps

1. Run `scripts/check-spec-provenance.sh <spec-number>`. If it fails, refuse to start.
   - Tell the owner each failure it printed. The spec goes through `/to-spec` and its tickets through `/to-tickets`; the owner runs them.
   - Never add the markers or the `ready-for-agent` label yourself.
   - When it passes, read the spec and tickets to understand the task graph.

2. (optional) Use an **exploration subagent** to conduct any exploration required by the tickets - relevant codebase files or external documentation. This lets **implementer subagents** focus on implementation rather than exploration.
   - Keep all notes in `.scratch/<spec-number>/` in the main checkout (gitignored): exploration notes, the implementer brief, handoff notes and the issues register.
   - Worktrees do not share that folder, so pass its absolute path to every subagent. If the Write tool is refused there, write with the shell (`cat > <abs path>` / `>>`).

3. Create the integration branch. If the issue tracker closes work through PRs, or the user asks for one, open a draft PR after the first merge in step 5 (a branch with no commits ahead of main can't open one), marked as closing the spec and tickets.

4. Use **implementer subagents** to implement each ticket, each in its own worktree on its own branch. Each implementer subagent:
   - confirms its worktree is based on the integration branch before starting; if not, creates its branch from it with `git checkout -b <branch> <integration-branch>` (`git reset --hard` is denied in `.claude/settings.json`);
   - calls the Skill tool with `tdd` to build the ticket;
   - takes its test seams from the spec's Seams section. Unattended, it skips the tdd skill's "confirm with the user" step;
   - never dismisses a failing test as flaky (see **Failing tests**);
   - writes any test log to a file of its own, never one another agent uses;
   - merges the integration branch tip into its own branch before reporting done

5. Once an **implementer subagent** completes, merge its work to the integration branch with a **merger subagent**. The merger:
   1. Fetches, then creates a local branch from the integration branch's origin tip: `git checkout -b merge/<ticket> origin/<integration-branch>`. It never checks out the integration branch itself.
   2. Merges the ticket branch into `merge/<ticket>`.
   3. Runs the tests the merge affects, locally. After a fix, it reruns only the failed tests (`pytest --lf`). The full suite runs on the mirror (step 5.5), not locally.
   4. Pushes with `git push origin HEAD:<integration-branch>`. Never force-pushes. If the push is rejected, it fetches, merges `origin/<integration-branch>` into `merge/<ticket>` and pushes again.
   5. Runs the CI gate on the pushed commit. A merge is done only when that run is green:
      - This repo's GitHub Actions jobs never start (billing; check the job annotations). The gate is the public mirror, not local CI alone: `sh scripts/ci-mirror.sh <pushed-sha>`, then `gh run watch <run-id> -R mostafa21deyab/My-Startup-ci --exit-status`.
      - If GitHub Actions do start, the gate is `gh run watch <run-id> --exit-status` on this repo.
      - The mirror's full run is authoritative. If it is red, fix, push and watch again.
      - Run the full suite once per merged tip that will be pushed, not on tips about to be superseded.
   6. To reproduce a red run locally (Python 3.12, fresh venv, no model files), runs `scripts/ci-local.sh`. Each worktree gets its own venv by default; a log of its output must be the merger's own file.
   7. Never dismisses a failing test as flaky (see **Failing tests**).
   8. Never uses a broad `pkill` (such as `pkill -f pytest` or `pkill python`): it stops only processes it started, by their PID.

6. If this changes the **frontier** of available tickets, kick off more **implementer subagents** to work on the new tickets. This allows for maximum concurrency.

7. Once all tickets are complete, call the Skill tool with `code-review` on the integration branch. Fix all issues raised by the code review in a single **implementer subagent**.

8. Run the **end-to-end gate** before marking the PR ready:
   1. Start the real demo with the model files present: `uv run python -m embodiq demo --packaging`.
   2. Walk the spec's main user stories in a browser with the `run` skill.
   3. Record pass or fail for each story on the PR (`gh pr comment`).
   4. If the demo crashes or a main story is blocked, keep the PR in draft. Fix the cause, then run the gate again.

9. If a draft PR exists and the end-to-end gate passed, mark it ready for review. Otherwise, resolve each ticket the way the issue tracker closes work, and report the integration branch.

10. Clean up all **implementer subagent** worktrees.

## Scope during a run

- Build only the spec's tickets.
- New work found mid-run: file it as an issue labelled `needs-triage`, list it for the owner in the final report, and do not build it in this run.
- A change to the spec goes through `/to-spec` again, never a hand edit of the spec body. Run the provenance check again afterwards.

## Failing tests

- A failing test is never dismissed as flaky. Reproduce it, fix it at the cause, or open an issue.
- A test the owner accepts as flaky goes into `tests/KNOWN_FLAKY` as `<pytest node id> #<issue>`. A test fails on any entry without an issue number.

## Owner decisions

- Record every owner decision as a checkbox (`- [ ] decision`) in one comment on the spec issue. Post the comment with the first decision.
- Edit that same comment as decisions are added: `gh api --method PATCH repos/<owner>/<repo>/issues/comments/<comment-id> -F body=@<file>`. Do not post a new one.
- Tick a box once the code implements that decision. The code-review spec sub-agent checks every box.
