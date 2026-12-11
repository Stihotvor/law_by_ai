# AFK log: users-page-defects (issue 305)

Start: 2026-12-11 (unattended delivery, /sdlc-to-afk). Branch: `fix/305-users-page-defects`.
Phase at start: plan, G1 open in Plannotator (stopped, replaced by agent review).
Remaining: G1 agent review, build T1+T2 then T3, QA, G2 agent review, PR, CI, CodeRabbit, merge.

## Events
| Time | Type | Note |
|---|---|---|
| start | decision | Owner answers before AFK: two PRs (this PR = defects 1-4 + confirm), admin types the new password (follow-up), inline confirm step. |
| start | blocker | Board move to `plan-review` was blocked by a git-agent hook (board.py not allowed). Not worked around. |
| start | open | Name stays optional. Issue 305 text and the follow-up issue need an edit/creation: covered by AFK approval for this issue only. |
| g1 | review | readiness (Major x2 fixed), design (1 Major accepted: dup email visible to admin, recorded in decision.md), architect pending |
| g1 | review | architect FAIL x2 (width clause in T2 done_when; 768 px had no task): fixed, re-review round 2 |
| g1 | verdict | PASS round 2 (architect). g1-approved written. |
| build | start | wave 1: T1, T2 doing; qa-agent started. Board move still blocked by hook. |
| build | resolved | QA open items: MAX_PASSWORD_BYTES is 72 (passwords.py:16). Name stays optional (plan decision; recorded as owner question in the final report). |
| build | done | T1, T2 gate green (ruff, pyright, 3294 unit tests); reviewer: no blocker, majors belong to T3 |
