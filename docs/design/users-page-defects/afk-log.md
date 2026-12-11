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
