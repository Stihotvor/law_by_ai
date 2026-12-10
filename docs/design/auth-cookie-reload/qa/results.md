# QA results: auth cookie survives a reload

## T2 manual browser check (2026-12-10)
Setup: local Docker stack built from commit 027e3a8, built-in Chromium browser pane, test admin created by the `init` service with generated test secrets exported in the shell. Cookie names read with `document.cookie`.

| # | Scenario | Result |
|---|---|---|
| 1 | Log in, then reload (`/`) and type `/users`: Home page, then Users page, cookie `law_by_ai_auth` present | pass |
| 2 | Log out, then reload: cookie gone right after logout, login form after reload | pass |
| 3 | Log in, log out and log in again in one session (no reload), then reload: cookie present again, Home page after reload | pass |
| 4 | `session_version` bumped in the database (`docker exec law-by-ai-postgres-1 psql ... update users set session_version = session_version + 1 ...`), then reload: login form, cookie deleted | pass |

Result: 4 of 4 pass.
Not checked: the cookie expiry date in DevTools (the page script cannot read it), Firefox.

## Unit and case mapping (2026-12-10)
Run: `.venv/bin/pytest tests/unit/ui -q` gave 140 passed. Integration and Docker tests were not run here.
Test files are in /home/yevhend/claude-projects/law_by_ai/tests/unit/ui/. One test added: `test_qa_022_repeated_submit_writes_the_cookie_once` in test_auth_login.py.

| Case | Status | Evidence or gap |
|---|---|---|
| QA-001 | pass | T2 scenario 1; unit test_admin_logs_in |
| QA-002 | partial | test_admin_logs_in checks the claim "email\|3" only; no assertion that role and tenant are absent from the token |
| QA-003 | partial | SameSite, path, HttpOnly and expiry not checked in T2 (page script cannot read them); no unit assertion |
| QA-004 | pass | test_login_run_defers_the_cookie_write |
| QA-005 | pass | test_next_run_writes_the_cookie_once_without_a_rerun |
| QA-006 | partial | covered per run by tests 004, 005, 008, 009, 015; no suite-wide invariant check |
| QA-007 | pass | T2 scenario 2; unit test_logout_clears_session_tenant_and_cookie |
| QA-008 | pass | test_logout_run_defers_the_cookie_delete |
| QA-009 | pass | test_next_run_after_logout_deletes_the_cookie_once, test_later_run_after_the_delete_does_not_delete_again |
| QA-010 | pass | T2 scenario 4; unit test_stale_cookie_is_rejected_and_deleted |
| QA-011 | pass | test_stale_sent_cookie_in_a_fresh_session_is_deleted_once |
| QA-012 | pass | unit test_cookie_logs_in_without_form (new session reads the cookie); no real second tab |
| QA-013 | partial | rerun with session claim is covered only indirectly (test_database_down_on_rerun_shows_login_unavailable runs after login); no direct test with cookie not stored |
| QA-014 | pass | T2 scenario 3; unit test_login_after_logout_does_not_delete_new_cookie |
| QA-015 | pass | test_login_after_logout_never_mixes_set_and_delete |
| QA-016 | pass | Corrected after the QA run: the requirement said expiry 0 writes no cookie, but the settings reject 0 at startup. test_bad_auth_setting_fails_before_navigation[AUTH_COOKIE_EXPIRY_DAYS-0] (tests/unit/ui/test_auth_app.py:42) covers it |
| QA-017 | not-automated | needs a browser that blocks cookies; not in T2 |
| QA-018 | pass | test_database_down_on_rerun_shows_login_unavailable |
| QA-019 | pass | test_failed_login_writes_no_cookie, test_wrong_password_or_unknown_email_shows_one_generic_error |
| QA-020 | pass | test_rejected_claim_drops_a_pending_set |
| QA-021 | pass | test_wrong_password_or_unknown_email_shows_one_generic_error[nobody@x.com] (jar empty) |
| QA-022 | pass | test_qa_022_repeated_submit_writes_the_cookie_once (new); real double click not tried in browser |
| QA-023 | pass | ruff check, ruff format --check, pyright, 3168 unit tests and diff-cover (100% of changed lines) pass; the mutation gate is scoped to `src/agents` and does not cover this change |
| QA-024 | pass | full Docker suite: 3528 passed, 5 skipped (see "Docker integration suite" below) |
| QA-025 | partial | T2 scenario 1 (Home then /users) showed no lost cookie; no unit audit of every page for a rerun on the first plain load |
| QA-026 | pass | test_logout_clears_locally_and_warns_when_bump_fails |
| QA-027 | pass | test_pending_cookie_op_log_holds_no_secret |

Counts: pass 21, partial 5, fail 0, not-automated 1 (total 27).

## Review (sdlc-review, 2026-12-10)
Verdict: PASS. Gate: ruff, format, pyright, 140 UI tests pass. Structure: clean. Security (OWASP pass on auth): none. Performance: none.

## Docker integration suite (2026-12-10)
Full suite in its own compose project (`-p law-by-ai-auth-cookie-reload`, then `down -v`): 3528 passed, 5 skipped.
