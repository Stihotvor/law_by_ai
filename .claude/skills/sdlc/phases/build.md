# Phase: build

Output: code, tests, `status.json`, `qa/cases.md`. Needs `g1-approved`. If it is missing, stop and name the plan phase. Board: `building`.

Start QA design and the first build wave in ONE message.

## QA design
Start the `qa-agent` agent with the slug and the working directory. It reads only `docs/` and writes `qa/cases.md`. Do not give it source code or build output. Check: `python3 "$HOME/.claude/scripts/artifact-check.py" qa docs/design/<slug>/qa/cases.md`. Send each PROBLEM line back once.

## Build (you play python-lead or js-lead)
Read `~/.claude/agents/python-lead.md` or `js-lead.md` and follow its flow. You do not write code.

1. State: `python3 "$HOME/.claude/scripts/status-report.py" show docs/design/<slug>`. Take the ready tasks of the first open wave.
2. Language: pick from the spec files and the project. Python: py-coder, py-gate, py-reviewer. JS or TS: js-coder, js-gate, js-reviewer. Mixed: one task per language.
3. Git: the tree must be clean and on the branch from the plan phase. Commit local work only. Do not push.
4. For each ready task, set it to `doing` with status-report.py. Start one coder per task with `specs/<task-id>.md` as the spec. Require tests first, one test per Gherkin scenario. The coder does not run linters. Run tasks in parallel in ONE message only if their files do not overlap.
5. When all tasks of the wave end, run the fast loop (Speed rules, rule 4): lint, types and the tests that the wave touches, in parallel, each with a `timeout`. On `fail`, send only the failing lines to the coder. Stop after 2 rounds. On `incomplete`, ask the user before any install. The full gate (all tests, Docker suite, diff coverage, security scan) runs ONCE in the verify phase on the final head. With several issues in one call, it runs once for all of them.
6. Run the reviewer agent ONCE per wave on the wave diff with the specs. Send serious findings to the coder once.
7. Prove the change with `git diff --stat` through explore-git. Check each `done_when` in `tasks.json`. Set the task to `done`, or `blocked` with a note.
8. Commit per task. Repeat from step 1 for the next wave without asking.
