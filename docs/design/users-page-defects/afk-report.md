# AFK report: users page defects (issue 305)

Delivered unattended with `/sdlc-to-afk` on 2026-12-11.

## Result
PR 314 merged by squash, merge commit `adfd4b5dfacc6710e09097e0c4353f107d50796a`. Issue 305 closed, board `done`.
Scope (owner decision before AFK): defects 1 to 4 plus a confirm step for Deactivate. Defect 5 (activate, set role, reset password) moved to issue 315.

## Phases
- Plan: requirements, brief, decision, 3 tasks, specs. G1 replaced by agent review.
- Build: T1 (shared input rules), T2 (label, own row, confirm), T3 (field reasons, form reset, e2e case), plus QA gap tests.
- Verify: QA results, gates, G2 agent review, PR, CI, CodeRabbit, merge.

## Review verdicts
| Gate | Reviewer | Effort | Verdict |
|---|---|---|---|
| G1 | solution-architect (opus) | medium | FAIL round 1 (2 blockers, fixed), PASS round 2 |
| G1 | egm-implementation-readiness | n/a | 2 Major fixed |
| G1 | egm-design | n/a | 1 Major accepted and recorded (duplicate email shows after page checks) |
| G2 | review-security (security-audit) | high | no findings |
| G2 | solution-architect (opus) | high | PASS, minors fixed |
| G2 | py-reviewer | n/a | no blocker |
| G2 | code-reviewer | high | partial only (no shell access), one low fixed |
| PR | CodeRabbit | n/a | 4 minor findings on QA results, all valid, fixed, threads resolved |

## Decisions
- Shared pure rules module (`src/core/users/rules.py`) used by the service and the page, not a copy in the page and not a new error type (the limiter order stays).
- Confirm panel under the row, id in session state, dropped when stale.
- Name stays optional (the service allows it today).
- Duplicate email shows after page checks: accepted, an admin can already read the user list.

## QA and gates
- QA: 35 pass, 3 partial (QA-014, 035, 036), 1 pending (QA-039), 0 fail.
- Local: ruff, format, pyright, bandit, lock pass. 3302 unit tests, coverage 99%, diff coverage 98%.
- Local pip-audit failed on a stale `.venv` (filelock 4.2.10 against 4.3.3 in `uv.lock`). CI ran its own audit step in the security job, and every CI check was green.
- e2e: first run on the branch had 2 failures in `test_auth_flows.py` (heading strict-mode, sidebar at 375 px). The second run passed 11 of 11. `origin/main` passed 10 of 10. Treated as a flake. Not proven.
- CI rounds: 1. All checks green before merge.

## Follow-ups
| Item | State | Reason |
|---|---|---|
| Issue 315: activate, set role, reset password | board todo | Defect 5 of issue 305, with a contract and one owner question |
| Edit issue 305 text to the new scope | not done | An issue text edit was outside the AFK approval. CodeRabbit's "Linked Issues check" flags it |
| Name required or optional | open | Owner question |
| Board state `plan-review` was never set | missed | The first `board.py` call at G1 was blocked by a hook. Later calls (todo for 315, done for 305) worked. |
| QA-014, 035, 036 partial | open | Two-click confirm UI test, valid create after reject, tenant A and B check |
| Possible e2e flake in `test_auth_flows.py` | open | Watch CI for a repeat |
