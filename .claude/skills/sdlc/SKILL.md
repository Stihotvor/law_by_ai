---
name: sdlc
description: Deliver one issue end to end with two human gates in Plannotator (plan review, outcome review), egm planning, TDD build, a quality gate, tests, CI, and GitHub Project board updates. Use for the full cycle. Input - issue number or idea, optional --from plan|build|verify.
disable-model-invocation: true
---
Input: one or more GitHub issue numbers, or an idea. Optional: `--from plan|build|verify` for a manual restart.

## Several issues in one call
- One session, one slug, one branch and ONE pull request for all issues. Name the branch after the first issue.
- Plan once: `tasks.json` tags each task with its issue number. One commit per task or per independent part, so the history shows each part and each part builds and passes alone.
- Run the full gate and the long tests (Docker suite, e2e) ONCE, on the final head, not once per issue.
- The PR body lists `Closes #a`, `Closes #b` for every issue. Move every issue on the board together. Confirm each issue is closed after the merge.
- Do not open one PR per issue unless the issues cannot ship together (a hard decision or a blocker in one of them goes to a follow-up issue).

You lead in the main session. Workers run as subagents. Use ONE session for each issue, and start no sub-sessions. A slash command in a session prompt does not run, and approvals that are relayed between sessions are blocked. Subagents cannot start agents, so you play each orchestrator role yourself and read its agent file (`~/.claude/agents/<name>.md`).

Artifacts live in `docs/design/<slug>/`. The slug names the topic and has no issue number.

## Phases
| Phase | File | Output | Ends at |
|---|---|---|---|
| plan | `phases/plan.md` | `requirements.md`, `brief.md`, `decision.md`, `tasks.json`, `specs/` | G1 |
| build | `phases/build.md` | code, tests, `status.json`, `qa/cases.md` | all tasks `done` |
| verify | `phases/verify.md` | `qa/results.md`, PR | G2, merge |

Read ONE phase file at a time, when the phase starts. Do not read the others.

## Resume
Find the first missing output in this order: `requirements.md`, `decision.md`, `tasks.json`, `specs/`, G1 approval (`g1-approved` file), `status.json` with all tasks `done`, `qa/results.md`, merged PR. Continue from that phase. Read the files. Do not rebuild the context from chat. `--from` overrides the result.

## Gates
Stop and wait for the human only at these points:
- **G1 Plan review.** The human reviews the plan and the specs in Plannotator.
- **G2 Outcome review.** The human reviews the final diff and the results in Plannotator. Merge only after approval.
- **Escalation.** Any trigger below.

Plannotator review is a must. Never skip G1 or G2, and never approve in place of the human.

## Escalation triggers
Stop, report in 3 lines or fewer, and wait for the user:
- A gate check cannot run, or would need to be skipped or relaxed.
- The design must change after G1, or the scope grows past the issue.
- A fix loop fails 2 rounds (gate, test, review or CI).
- An outward action that the gates do not cover: issue edits, new issues, comments outside the PR, or another repository.
- A hook, the sandbox or the classifier blocks a step. Never work around a block.

## Board
Move the issue with `python3 "$HOME/.claude/scripts/board.py" set <issue> <state>` and the sandbox disabled. You or git-agent can run it. The git-agent hook allows only this exact form with a valid state. An invalid state (for example `review`) is denied with the misleading message "only git and gh commands are allowed". The script skips with one line if the repo has no linked GitHub Project. Never fail a phase because of the board. Do not read its output beyond one line. States: `todo`, `planning`, `plan-review`, `building`, `outcome-review`, `done`.

## Token rules
- One session. No sub-sessions. No orchestrator agent as a subagent.
- A worker gets a file path, not pasted text. It reads its own context from `docs/design/<slug>/`.
- A worker does one narrow step and returns 5 lines or fewer. Never keep a worker alive to "continue" later. Start a new one with the file path.
- Files are the handoff. Chat is not. Write state to `status.json`, `qa/results.md` and the specs.
- Use a script before a subagent: `artifact-check.py`, `status-report.py`, `board.py`, the gate.
- Never read raw logs or full diffs in this session. Read summaries and failing lines only.

## Speed rules
These cut work time and tokens. They never relax a check. Every rule applies in AFK runs too.
1. **Gate in parallel.** Run lint, format, types, security scan, unit tests, and the Docker suite at the same time, as separate background jobs. Each job writes its own log file with a new name per run. Never delete logs in the same command chain that starts the jobs. Read only the last 3 lines of each log, then the failing lines.
2. **A time limit on every long command.** Wrap each command that can run over 30 seconds in `timeout <seconds>` (unit 900, Docker suite 900, build 300, single test file 150). Give every Docker run a `down -v` in the same script, also after a failure. Check a background job after 2 minutes: if a log did not change and no process works, stop it and find the cause. Never wait for a job that has a hang sign.
3. **Test fixtures must not hang.** A fixture that holds a lock or a transaction releases it BEFORE the cleanup fixtures run (declare the dependency so teardown order is right). A test that waits for a database state polls with a deadline. Prefer a per-test timeout.
4. **Fast loop, full gate once.** While you build, run only the tests that the change touches (the changed test files and their direct callers), on the host or in a source-mounted test container. Rebuild the test image only when dependencies or the Dockerfile change, or when the project runs tests from the image: then rebuild before EVERY Docker run, in the same command. Run the full gate once on the final local head, before the push, and again only after a code change.
5. **Push early.** After the first green fast loop, git-agent pushes the branch and opens the PR as READY (the hook blocks a draft to ready step). CI and CodeRabbit then run while you run the full local gate, the reviews and the QA. The merge rule stays: every check on the newest head is complete, no thread is open, and every gate passed.
6. **One prompt per git sequence.** Give git-agent the whole ordered sequence in ONE prompt (stage, commit, push, PR, comment), with "stop at the first failure". Do not start one git-agent per command. Run read-only checks (git status, git log, gh pr view through git-agent only when needed) yourself where the hook allows it.
7. **Run reviewers in parallel.** Start the architect, the DBA, the code reviewer and the security reviewer for one chunk in ONE message.
8. **No parallel issues.** Do not run a second session for another issue in parallel. It doubles the token cost. Use several issues in one PR instead (see above).
9. **Measure work time.** Write one timing line per phase (start, end) in the scratchpad. Report the work time without the CI and review waits in the final report.

## Verify, then trust
After every subagent, check the real state before the next step: git log, ls-remote, the artifact checker, test output, PR state. Never pass on a count, a push or a "none found" that you did not check yourself.

## Reporting
Report to the user only at G1, at G2, at an escalation and at the end. The final report holds:
- the PR link and the merge SHA,
- the gate results and the QA counts,
- each follow-up as a task card.
