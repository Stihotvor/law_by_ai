# AFK log: users page actions (issue 315, PR 1 of 2)

Start: 2026-12-12 12:32 (+01:00). Branch: `feature/315-users-page-actions`. Approval covers issue 315 only.

Phase at start: plan. Done: requirements, brief, decision, Goldfish review, DBA review. Running: delivery-master (tasks.json).
Remaining: tasks.json check, specs, agent G1 review, build T1 to T4, gate, e2e, G2 agent review, PR, CI, CodeRabbit, merge, report.

| Time | Kind | Event |
|---|---|---|
| 12:32 | start | /sdlc-to-afk typed by the user. Keep-awake granted. |
| 12:32 | note | Issues 301, 302, 303 are other issues: the approval does not cover them. Stop after 315 and report. |
| 12:40 | decision | Specs T1-T4 written. G1 replacement reviews started (architect opus high, dba opus high, egm readiness, egm design). Readiness: 0 blockers. Design: 0 blockers. |
| 12:50 | fix | Readiness major: FakeService is in tests/unit/ui/test_users_page.py, not tests/fakes/users.py. Specs T2, T3 and decision.md corrected. T1 got the old trigger source and the head-pinning tests. |
| 12:50 | contest | Design major "old last-admin text pinned in tests": grep finds the text only in src, no test pins it. No change. |
| 13:00 | fix | DBA verdict BLOCK, 3 findings, all accepted: (1) T3 last-admin trigger integration scenario dropped, mapping covered by a unit test, deadlock risk with a stale read recorded as accepted; (2) T2 and T3 got store-level actor-check scenarios (inactive admin and user-role actor, both lock paths); (3) migration lock order is users first, then audit, in both directions. decision.md, T1, T2, T3 updated, artifact checks OK. |
| 13:10 | fix | Architect verdict BLOCK, 4 findings: #1 and #2 already fixed from the DBA and readiness reviews (T3 trigger scenario dropped, fake location); #3 T4 now lists the existing tests that break; #4 the self-contradicting T4 scenario is now a stale-drop case; T3 done_when in tasks.json fixed. |
| 13:45 | limit | The Docker integration suite cannot run here: the compose file reads the docker env file and the sandbox and a hook deny reads of it (permission denied). Not bypassed. Integration tests of T1 to T4 are verified by CI only. The PR must wait for the integration-test job. A CI failure gets at most 2 fix rounds, then a blocker. |
| 13:20 | fix | Round 2 architect verdict BLOCK, 3 stale-text findings, all applied as one-line edits (decision.md trigger-refusal phrase and downgrade order, tasks.json T2 done_when). Text only, verified by grep and the artifact checker. No round 3 (cap is 2). |
| 14:30 | progress | T1 (7d7a711) and T2 (edbf39e) done and committed locally. Review findings fixed: T1 head test, T2 real login test, lint, pyright. |
| 15:20 | review | G2 code-reviewer: WARN, no critical or high. It had no Bash, so the gate was run by me: ruff, format, pyright, bandit, 3363 unit tests pass. Low notes (accepted deadlock risk with a stale read, no confirm on Activate) are design decisions. |
| 15:25 | review | G2 review-security: PASS. Two LOW notes recorded, not fixed: no per-actor rate limit on activate and set_role (the create limit exists, impact is bounded by the audit row and the session bump), and the INFO log says set_role while the audit row says promote_user or demote_user. Both go to the report as follow-up candidates. |
