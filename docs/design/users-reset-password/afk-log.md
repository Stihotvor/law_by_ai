# AFK log: users reset password

Start of this part: 2026-12-12 (after part 1 merged). Approval: the owner approved unattended delivery with /sdlc-to-afk at 2026-12-12 15:40 +01:00, for issue 315. The owner said "go ahead" for part 2 in chat.

| Event | Decision or note |
|---|---|
| Plan | Architect drafted requirements, brief, decision. dba PASS: no migration, app role may update the hash. |
| Settings | Architect advice: no new settings. The reset throttle uses its own prefix with the create limits. |
| Admin resets admin | Allowed in the same tenant, audited with the actor id. |
| Own row | Refused with `SelfPasswordResetError` (owner default: own password only through a separate flow). Not in the issue contract rows: the issue text is not edited here (outside the approval). The PR body names it. |
| Password field | Keyed field with a clear flag. `clear_on_submit` alone does not clear server state. |
| G1 review | Round 1 and round 2 found text gaps only. Fixed and checked by grep. No round 3. |
| Build | T1 store, T2 service, T3 page, one commit each. Review findings (low and one medium in the e2e login helper) fixed. |
| e2e | The lead ran the browser suite with the sandbox off at the owner's request. 13 passed on the last run. Two unrelated auth tests failed once each in earlier runs and passed on rerun (flaky). |
| QA | 53 cases. Four gaps closed with tests (QA-010, 039, 048, 049). QA-044 and QA-045 (concurrency) go to the follow-up. The cases assumed create limits of 5 per 60 seconds. The real values are 10 per 3600, and the cases were fixed. test-engineer was blocked by a hook, so a coder mapped the cases by reading. |
| G2 code review | PASS. One defensive `return` after `st.rerun()` in the cancel branch. |
| G2 security review | No critical or high. Medium: no step-up when an admin resets another admin. A hard decision (contract and scope), not applied. Follow-up issue. Two lows kept as designed. |
| G2 contract review | BLOCK on process only: commit the working tree, CI integration-test must be green, parent issue text lacks the new contract rows (the AFK approval does not cover an issue edit, so the follow-up issue and the PR body carry it). Low deviation: the new integration test file has its own `_OpenLimiter`. Recorded here. |
