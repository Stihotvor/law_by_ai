# AFK log: ask page

Start: 2026-12-12 (issue 302, approval extended at 2026-12-12 20:41 +01:00). The owner approved unattended delivery with /sdlc-to-afk. G1 and G2 are replaced by agent reviews. Three PRs in order (see decision.md). The AFK report stays local and untracked.

| Event | Decision or note |
|---|---|
| G1 round 1 | Architect PASS after fixing: LLMConfigError mapping, navigation tests, wiring errors, OPEN lines resolved. |
| G1 round 2 | Readiness: seed question "How do I get a PESEL number?" is a near tie (model call), a config-error test conflicts. Design: lazy LLM client, URL drop reasons, catch-all error, blank submit hides history. All fixed. Scores of the new seed questions were computed by hand (the hook blocks python), the T1 test proves them. |
| Issue text | Issue 302 is not edited (outside the approval). The PR bodies carry the differences. |
| PR1 build | T1 and T2 built. Unit suite 3512 passed, ruff, format, pyright clean, agents coverage 100%, changed lines 100%. Mutation baseline run locally (result below). |
| PR1 G2 code review | PASS, no critical or high. Low 1: a weak assert in test_agent_llm.py (kept: the exact message and the no-question check carry the test). Low 2: a revision stored before the caps can exceed them and `save` would reject it. Recorded: the Ask page already shows the checklist with "History not saved." on a save error (PR 3, T6). No code change in PR 1. |
| Mutation baseline | 3317 of 3395 killed (97.70%, minimum 97%). PR1 commits 4e599a4, 4c0d45b, e8f8a2a. git-agent hit its turn limit before the push; resumed. |
| CI round / CodeRabbit PR1 | One minor finding: seed preflight did not check the caps, so a bad second file could be refused after the first was committed. Fixed: one public check_caps used by import_procedure and the seed preflight, 3 tests that fail on the old seed. |
| Resume state | 2026-12-12 evening. Issue 302: PR 1 merged (5c453f0). PR 2 on branch feature/302-ask-store-citations: T3 and T4 built and not committed; unit 3524 passed, e2e 14 of 14, Docker whole suite running; G2 code review PASS with 3 lows (fix: test_notice_text_is_unchanged must compare the whole notice string). Next: commit T3 and T4 as two commits, push, open the PR with Refs, post @coderabbitai review, wait for the Auto-fix events, merge when all checks are green. Then PR 3 (T5 to T8, Closes the issue), then issue 303. Resume with /sdlc ask-page (the Resume rule reads status.json and the log). |
| PR2 build | T3 and T4 built. Unit 3524 passed, e2e 14 of 14, ruff, format, pyright clean. Docker whole suite: 3934 passed, 2 failed (test_migration_round_trip, test_existing_rows_survive_upgrade): the local test database holds 19 audit rows with new actions from earlier local runs, so the downgrade refuses. Local volume state, not this change; CI uses a clean database. The volume is not wiped (it may hold dev data). The new accessor integration test passed. |
| PR2 G2 code review | PASS, no critical or high. Lows: whole-notice assert (fixed), alias for quote import (fixed), accessor unit tests do not check the returned type (kept: the integration test covers it). |
