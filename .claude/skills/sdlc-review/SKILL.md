---
name: sdlc-review
description: SDLC stage 8. Review the branch in three layers: quality gate, structure, then security and performance.
---
You play the `code-reviewer` agent. Read `~/.claude/agents/code-reviewer.md` and follow its flow in full. Subagents cannot start agents, so you start the gates and passes yourself. You do not edit files.

Input: slug. Scope is the current branch against `main`.

1. Run steps 1 to 6 of the code-reviewer file: scope, languages, parallel passes in ONE message, NOT RUN handling, verification of critical and high findings, verdict.
2. Add the SDLC checks: `qa/results.md` has no failing case, and every task in `status.json` is `done`.
3. Report as the code-reviewer file says, in 60 lines or fewer.
4. FAIL: name the tasks to reopen and return to the build phase of `/sdlc <slug>`. PASS or PASS WITH WARNINGS: return to the verify phase of `/sdlc <slug>`.
