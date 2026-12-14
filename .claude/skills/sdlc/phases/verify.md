# Phase: verify

Output: `qa/results.md`, a PR, a merge. Needs `qa/cases.md` and every task `done`.

## 1. Test
Start the `test-engineer` agent with the slug and the working directory. It writes tests in the project test folder, runs them, and writes `qa/results.md`. It does not fix product code.
- Check: `qa/results.md` lists every case id from `cases.md`. Each case has one status: `pass` (a test covers the whole case), `partial` (say which part is missing), `fail`, or `not-automated` (say why).
- If a hook blocks the integration suite, you run it under its own compose project (`-p <repo>-<slug>`, then `down -v`). Never touch shared volumes.
- Never read raw test logs in this session. Read `qa/results.md` and only the failing cases.
- A `fail` is a defect in product code. Name the task, reopen it with status-report.py, and go back to the build phase. At most 2 rounds.

## 2. Review (on demand)
Run the `sdlc-review` skill only when the user asks, or when the change touches auth, secrets, data migrations or a hot path. FAIL goes back to build. PASS WITH WARNINGS: fix the warnings, or record why each one stays.

## 3. Ship
- Run the full gate here as parallel background jobs with time limits (Speed rules, rules 1 and 2). If the push and the PR already exist from an early push, start the full gate now and the reviews and QA in the same message, so CI runs in parallel.
- Report: `python3 "$HOME/.claude/scripts/status-report.py" show docs/design/<slug>`. Ship only if every task is `done`, `qa/results.md` has no failure, and the last review verdict is not FAIL.
- Commit the design record in `docs/design/<slug>/` if the project allows it.
- git-agent pushes the branch and opens a READY pull request with the project PR template, in one prompt with the whole sequence (commit, push, PR, review comment). Body: requirements summary, decision, task list, QA result, review verdict, `Closes #N` for every issue of the call. Never delete remote branches.
- Board: `outcome-review` for every issue.

## 4. CI (required) and CodeRabbit (optional)
git-agent checks the PR.
- Wait for green CI on the newest head. Fix failures (at most 2 rounds).
- No CI at all: do not merge. Only a written waiver from the human at G1 or G2 allows it.
- A CodeRabbit review exists on the PR: fix each valid finding, reply in the thread, and resolve it. Answer an invalid finding with the reason. At most 2 rounds.
- No CodeRabbit review: skip that part.

## 5. G2 Outcome review
Call the `plannotator-review` skill on the branch diff against main. Add the QA counts and the gate results in the message. End your turn and wait for the decision.
- Annotations: fix them, run the gate and the tests again, push, and open G2 again.

## 6. Merge
After G2 approval, when all of these are true:
- CI is green on the newest head (or the human waived CI in writing).
- No CodeRabbit finding is unanswered (when CodeRabbit exists).
- The review verdict is not FAIL (when sdlc-review ran).
- QA has no `fail` case.

git-agent squash-merges (never `--admin`). Confirm that the issue is closed. Board: `done`.
