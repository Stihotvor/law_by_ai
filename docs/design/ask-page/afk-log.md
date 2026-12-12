# AFK log: ask page

Start: 2026-12-12 (issue 302, approval extended at 2026-12-12 20:41 +01:00). The owner approved unattended delivery with /sdlc-to-afk. G1 and G2 are replaced by agent reviews. Three PRs in order (see decision.md). The AFK report stays local and untracked.

| Event | Decision or note |
|---|---|
| G1 round 1 | Architect PASS after fixing: LLMConfigError mapping, navigation tests, wiring errors, OPEN lines resolved. |
| G1 round 2 | Readiness: seed question "How do I get a PESEL number?" is a near tie (model call), a config-error test conflicts. Design: lazy LLM client, URL drop reasons, catch-all error, blank submit hides history. All fixed. Scores of the new seed questions were computed by hand (the hook blocks python), the T1 test proves them. |
| Issue text | Issue 302 is not edited (outside the approval). The PR bodies carry the differences. |
