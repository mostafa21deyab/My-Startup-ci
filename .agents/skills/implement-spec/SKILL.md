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

1. Read the spec and tickets to understand the task graph.

2. (optional) Use an **exploration subagent** to conduct any exploration required by the tickets - relevant codebase files or external documentation. This lets **implementer subagents** focus on implementation rather than exploration.
   - Keep all notes in `.scratch/<spec-number>/` in the main checkout (gitignored): exploration notes, the implementer brief, handoff notes and the issues register.
   - Worktrees do not share that folder, so pass its absolute path to every subagent. If the Write tool is refused there, write with the shell (`cat > <abs path>` / `>>`).

3. Create the integration branch. If the issue tracker closes work through PRs, or the user asks for one, open a draft PR after the first merge in step 5 (a branch with no commits ahead of main can't open one), marked as closing the spec and tickets.

4. Use **implementer subagents** to implement each ticket, each in its own worktree on its own branch. Each implementer subagent:
   - confirms its worktree is based on the integration branch before starting; if not, creates its branch from it with `git checkout -b <branch> <integration-branch>` (`git reset --hard` is denied in `.claude/settings.json`);
   - calls the Skill tool with `tdd` to build the ticket;
   - takes its test seams from the spec's Seams section. Unattended, it skips the tdd skill's "confirm with the user" step;
   - merges the integration branch tip into its own branch before reporting done

5. Once an **implementer subagent** completes, merge its work to the integration branch with a **merger subagent**.
   - A merge is done only when the push's GitHub CI run is green: `gh run watch <run-id> --exit-status`. If it is red, fix, push and watch again.
   - After a fix, rerun only the failed tests (`pytest --lf`). Run the full suite once before pushing.
   - To reproduce CI before pushing (Python 3.12, fresh venv, no model files), run `scripts/ci-local.sh`.
   - If the run's jobs never start (check the job annotations, e.g. a billing block), the gate is `scripts/ci-local.sh` instead; say so in the PR body.
   - Run the full suite (local or GitHub) once per merged tip that will be pushed, not on tips about to be superseded; per ticket, run only the tests it touches.

6. If this changes the **frontier** of available tickets, kick off more **implementer subagents** to work on the new tickets. This allows for maximum concurrency.

7. Once all tickets are complete, call the Skill tool with `code-review` on the integration branch. Fix all issues raised by the code review in a single **implementer subagent**.

8. If a draft PR exists, mark it ready for review. Otherwise, resolve each ticket the way the issue tracker closes work, and report the integration branch.

9. Clean up all **implementer subagent** worktrees.

## Owner decisions

- Record every owner decision as a checkbox (`- [ ] decision`) in one comment on the spec issue. Post the comment with the first decision.
- Edit that same comment as decisions are added: `gh api --method PATCH repos/<owner>/<repo>/issues/comments/<comment-id> -F body=@<file>`. Do not post a new one.
- Tick a box once the code implements that decision. The code-review spec sub-agent checks every box.
