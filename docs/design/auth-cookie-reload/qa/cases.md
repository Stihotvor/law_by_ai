# QA cases: auth cookie survives a reload

### QA-001 Cookie exists after login and F5 shows Home
- Covers: Success Metric 1, T2
- Type: functional
- Given Chromium on the local Docker stack, active user anna@example.com with password "Correct-Horse-9" and no auth cookie
- When the user submits the login form with those credentials and then presses F5 once
- Then the auth cookie exists in the browser and the Home page shows without the login form (1 of 1 checks)

### QA-002 Cookie content holds only email and session version
- Covers: Technical Constraints (ADR-0013 cookie rule)
- Type: security
- Given anna@example.com with session_version 3 is signed in on Chromium
- When the tester reads the auth cookie value in the browser developer tools
- Then the value holds only the signed pair of email and the number 3, with no role and no tenant

### QA-003 Cookie attributes
- Covers: Technical Constraints (cookie attributes)
- Type: functional
- Given AUTH_COOKIE_EXPIRY_DAYS is 7 and anna@example.com is signed in on Chromium
- When the tester views the cookie attributes
- Then SameSite is Strict, path is "/", HttpOnly is not set and the expiry is about 7 days ahead

### QA-004 Login run does not call the cookie write
- Covers: Success Metric 2, T1
- Type: functional
- Given the unit test run with a fake cookie that logs each call and valid credentials for anna@example.com
- When the login form is submitted in one run
- Then the fake cookie log has 0 calls and a pending "set" is stored for the next run

### QA-005 Next run writes the cookie once and does not rerun
- Covers: Success Metric 2, T1
- Type: functional
- Given a signed-in session claim for anna@example.com and a pending "set"
- When the next run loads a plain page
- Then the fake cookie log shows exactly 1 write and 0 reruns after it

### QA-006 No run does both a cookie write and a rerun
- Covers: Success Metric 2
- Type: functional
- Given the full unit suite for login, logout and session
- When the suite runs
- Then 0 runs call a cookie write and a rerun in the same run

### QA-007 Logout then F5 shows the login form
- Covers: Success Metric 3 (criterion 2), T2
- Type: functional
- Given anna@example.com is signed in on Chromium
- When the user clicks logout and then presses F5
- Then the login form shows and the auth cookie is gone

### QA-008 Logout run does not call cookie delete
- Covers: T1, Technical Constraints (logout rule)
- Type: functional
- Given a signed-in session for anna@example.com and a fake cookie log
- When the user clicks logout in one run
- Then the log has 0 calls and a pending "delete" is stored

### QA-009 Next run after logout deletes the cookie exactly once
- Covers: T1, Technical Constraints
- Type: edge
- Given a pending "delete" after logout
- When the next run happens and then 2 further runs happen
- Then the log shows exactly 1 delete in total and the login form shows each time

### QA-010 Changed session_version then F5 shows the login form
- Covers: Success Metric 3 (criterion 3), Edge Case 3
- Type: failure
- Given anna@example.com is signed in with cookie version 3 and an admin changes her session_version to 4 in the database
- When the user presses F5 in a new session
- Then the login form shows and Home does not show

### QA-011 Stale cookie in a fresh session is deleted once
- Covers: Edge Case 3, T1
- Type: edge
- Given a fresh session that sends a cookie with version 2 while the database holds version 4
- When the page loads and then loads again
- Then the login form shows both times and the cookie delete is called exactly 1 time

### QA-012 Second tab signs in from the cookie
- Covers: Edge Case 4
- Type: functional
- Given anna@example.com signed in on tab 1 with the cookie stored
- When the user opens the app URL in tab 2
- Then tab 2 shows Home without the login form

### QA-013 Next run before the browser stored the cookie
- Covers: Edge Case 1
- Type: edge
- Given anna@example.com submitted the login form and the cookie is not yet stored
- When a second run happens in the same session
- Then the user stays signed in from the session claim and Home shows

### QA-014 Login after logout in one session keeps the user signed in
- Covers: Edge Case 2, T2
- Type: edge
- Given anna@example.com logged in, logged out, and is on the login form in the same session
- When she logs in again and presses F5
- Then Home shows and the auth cookie exists

### QA-015 Login after logout never writes and deletes in one run
- Covers: Edge Case 2, Technical Constraints
- Type: edge
- Given a unit session with a pending "delete" that was not yet run and a new login submitted
- When the following runs complete
- Then no single run holds both a write and a delete, and the final state has the cookie set

### QA-016 Expiry 0 writes no cookie
- Covers: Edge Case 5
- Type: edge
- Given AUTH_COOKIE_EXPIRY_DAYS is 0 and anna@example.com logs in on Chromium
- When the user presses F5
- Then no auth cookie exists and the login form shows

### QA-017 Browser blocks cookies
- Covers: Failure Mode 1
- Type: failure
- Given Chromium blocks cookies for the site and anna@example.com logs in
- When the user uses the app in the same session and then presses F5
- Then she stays signed in before F5, no error shows, and after F5 the login form shows

### QA-018 Database down at reload
- Covers: Failure Mode 2
- Type: failure
- Given anna@example.com has a valid cookie and the database is stopped
- When the user presses F5
- Then the page shows "Login unavailable" and no Home page

### QA-019 Failed login writes no cookie
- Covers: Failure Mode 3
- Type: failure
- Given a fresh browser with no cookie
- When the user submits anna@example.com with the wrong password "wrong-pass-1" and then presses F5
- Then an error shows, no auth cookie exists and the login form shows after F5

### QA-020 Rejected claim with a pending set writes no cookie
- Covers: Failure Mode 3, T1
- Type: failure
- Given a session whose claim is rejected (user deactivated) and a pending "set"
- When the next run happens
- Then the fake cookie log shows 0 writes and the login form shows

### QA-021 Unknown email login writes no cookie
- Covers: Failure Mode 3
- Type: failure
- Given no user ghost@example.com exists
- When the form is submitted with ghost@example.com and password "Any-pass-123"
- Then the login form shows an error and the fake cookie log has 0 calls

### QA-022 Repeated login submit
- Covers: Failure Mode 3, Edge Case 1
- Type: edge
- Given anna@example.com submitted the login form twice quickly
- When both runs finish
- Then at most 1 cookie write per run happens, the user is signed in, and F5 shows Home

### QA-023 Existing auth unit tests
- Covers: Success Metric 4
- Type: functional
- Given the existing auth unit tests (login, logout, session)
- When the unit suite runs with "not integration"
- Then 100% pass, and ruff, pyright, coverage and mutation gates pass

### QA-024 Integration tests for cookie timing
- Covers: Success Metric 4, T1
- Type: functional
- Given the Docker test run with the login flow and user service integration tests
- When the run finishes
- Then all those tests pass with the cookie set and deleted in the deferred run

### QA-025 Page audit for rerun on plain load
- Covers: Risks (lost set), T1
- Type: security
- Given the app shell and pages, including the users page, after login
- When the first plain page load after login runs
- Then no rerun or page switch happens in that run, or the hit is listed as a residual risk in the results

### QA-026 Logout when session revoke fails
- Covers: Risks (unretried revoke)
- Type: failure
- Given anna@example.com signed in and the database refuses the session_version bump
- When she clicks logout
- Then a logout warning shows and the login form shows
- Resolved: the old cookie stays valid until its own expiry (`AUTH_COOKIE_EXPIRY_DAYS`), never beyond it. No retry exists. This is the accepted residual risk in decision.md (Risks and Mitigations).

### QA-027 Log line holds no secrets
- Covers: Technical Plan (debug log)
- Type: security
- Given debug logging is on and anna@example.com logs in
- When the cookie write run completes
- Then the log shows the operation "set" only and holds no email and no token
