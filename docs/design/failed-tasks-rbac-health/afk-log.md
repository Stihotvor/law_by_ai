# AFK log: failed-tasks-rbac-health (issues 100, 115, 93, 120, one PR)

Start 2026-12-14 17:45 UTC. Branch `feature/failed-tasks-rbac-health`. Time box 2 h (ends 19:45 UTC).
Approval: user typed /sdlc-to-afk for these four issues. Merge answer: the user chose "open PR, do not merge" because Docker is missing.

| Time | Kind | Event |
|---|---|---|
| 17:45 | note | Skill came from fresh main (364d05f). Tools missing here: `~/.claude/scripts` (board.py, artifact-check.py), egm plugin, Plannotator. Board moves and egm reviews cannot run. |
| 18:05 | limit | No Docker daemon in this container: Docker suite and scripts/e2e.sh cannot run. Integration tests verified by CI only. Not worked around. |
| 18:05 | decision | Stuck sweep and ADR-0006 status cut from this PR (data/scope, own ADR PR). Follow-up issues. |
| 18:05 | review | G1 dba (opus, high): BLOCK, 5 findings, all accepted and written to decision.md (tenant reset in finally, atomic requeue, UNIQUE task_id and CHECKs, purge grants and owner order, downgrade role). Waiting for the architect. |
| 18:00 | review | G1 architect (opus, high): BLOCK round 1: retry set, header read, Qdrant rationale. All applied. g1-approved written (no round 2: text fixes only; egm reviewers could not run, plugin missing). |
| 18:15 | progress | T1 to T5 built and committed. Gate on the combined head: ruff, format, pyright, bandit clean, 3782 unit tests pass, cov 98.36%, one alembic head. Next: reviews, push, PR, CodeRabbit, CI. |
| 18:20 | pr | Draft PR 356 opened (not merged: no Docker for integration and e2e, owner chose open-only). CodeRabbit requested. G2 security and structure reviews running. |
| 18:30 | review | G2 py-reviewer (opus): WARN, 6 findings. To fix: #1 principal check in rerun, #2 shared worker store (no second engine), #5 shared state and reason constants, #6 index id DESC. Doc: #3 header-only precedence. Recorded, not fixed: #4 move _set_tenant_setting to rls.py (same pattern as answers.py, separate refactor). |
| 18:40 | review | G2 review-security (opus, high): PASS, 3 Low (header survives retry test added, PermissionError caught in view, purge EXECUTE by app role matches answers), 1 Info (broker trust). Round 1 fixes F1 applied: shared worker store, shared constants, index id DESC, principal check in rerun, header-only tenant doc. Integration test for header over retries is unrun (no Docker): first run in CI. |
| 18:55 | ci | integration-test round 1 failed on d6d655e, 5 tests: two older tests pinned the RLS table list and the lawbyai_auth function list (updated), and three new tests did not write rows because Celery eager apply() never sends task_failure (verified locally with a spy). Fix: the tests run the task through celery trace_task, the worker path; the retry-header check became a unit test on signature_from_request. Settings cache cleared in the fixture. |
| 18:58 | ci | a274e55: every check green (integration-test, smoke-test, mutation, unit, lint, types, security, CodeQL). CodeRabbit asked again for the current head. |
| 19:20 | verify | Docker set up in the container. Docker suite 4258 passed, 6 skipped. e2e run 1: 16 passed, 1 failed (users page reset password, not in this PR); run 2: 17 passed. |
