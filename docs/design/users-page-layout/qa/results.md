# QA results: Users page layout

Mapped by reading tests, not by a new run. Lead-verified facts: e2e 17 passed, unit suite 3792 passed.
E2E = /home/yevhend/claude-projects/law_by_ai/.claude/worktrees/gallant-swartz-36f2b3/tests/e2e/test_users_page.py
UNIT = /home/yevhend/claude-projects/law_by_ai/.claude/worktrees/gallant-swartz-36f2b3/tests/unit/ui/test_users_page.py

| Case | Status | Evidence / gap |
|---|---|---|
| QA-001 | PARTIAL | E2E:48-59 checks 4 headers at 1280 px, but HEADERS (E2E:45) is Email, Name, Role, Status; the case lists Actions, not Name. Wrap inside a word is not checked, only scrollWidth clip. |
| QA-002 | PASS | E2E:62-78 checks every button of an active user at 1280 px. |
| QA-003 | PARTIAL | Buttons of the inactive row are checked (E2E:67-76). The text "inactive" is not checked. |
| QA-004 | PARTIAL | Buttons of the admin row are checked. The "admin" text is not checked for a split. |
| QA-005 | PASS | E2E:77-78 repeats the check at 768 px. |
| QA-006 | NOT AUTOMATED | No test uses a 70-character email. |
| QA-007 | PARTIAL | E2E:80-82 and UNIT:602 check "you" and no button. "you" clip is not checked. |
| QA-008 | NOT AUTOMATED | No test at 600 px. |
| QA-009 | PARTIAL | E2E:93-100 shows "User created."; UNIT:292 checks the service call. The new row (active, role user) is not checked in the list. |
| QA-010 | PARTIAL | E2E:84-88 and UNIT:355 show the error. Row count is not checked. |
| QA-011 | PARTIAL | UNIT:335 shows the fixed error. Row count of 1 is not checked (fake service). |
| QA-012 | PARTIAL | UNIT:537 checks the service call. The row showing "inactive" and "Activate" is not checked after the click. |
| QA-013 | PARTIAL | UNIT:244 shows an inactive row has no Deactivate button. No reload after a deactivate is run. |
| QA-014 | PARTIAL | E2E:114-115 checks the "User activated." message. The status "active" in the row is not checked. |
| QA-015 | PASS | UNIT:873 checks the row shows "admin" after the confirm. E2E:117-120 checks the real flow. |
| QA-016 | PASS | E2E:140-169 (reset flow, user stays, login with the new password); UNIT:973. |
| QA-017 | PASS | Lead ran the unit suite: 3792 passed, 0 failed. No edit to the unit tests was checked here. |
| QA-018 | PASS | E2E:62-78 and 140-154 cover 4 headers and every button of the active, inactive and admin rows at both widths. |
| QA-019 | NOT AUTOMATED | It needs a build with Status weight 1. No test or mutation harness exists. |
| QA-020 | PASS | E2E:54,59 assert 0 clips for each header and button at 1280 px. A summed count is not computed, but any clip fails the test. |
| QA-021 | NOT AUTOMATED | The gate (ruff, pyright, pytest) is a command run, not a test. Not re-run here. |
| QA-022 | NOT AUTOMATED | It is a failure-mode scenario that needs a deliberately clipped build. |
| QA-023 | NOT AUTOMATED | No test opens another page after the Users page. The case note says it was checked in the e2e run, but the test file has no such step. |
| QA-024 | PASS | UNIT:191 (role "user" and no session): warning shown, service not called, no buttons or inputs. |

Counts: PASS 8, PARTIAL 10, NOT AUTOMATED 6 (24 cases). FAIL 0.
Product bugs found: none.
Note: QA-001 and QA-018 list the header Actions. The page has no header text for the action columns, so the e2e test checks Email, Name, Role and Status.
