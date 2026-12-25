# QA cases: users reset password

Test data: tenant A has admins ada@a.test (id A1) and cy@a.test, active user bob@a.test (session_version 3, password "OldPass-1234"), inactive user ina@a.test (session_version 2). Tenant B has user eve@b.test (session_version 6). The create limit is 10 per 3600 seconds (USER_CREATE_MAX and USER_CREATE_WINDOW_SECONDS defaults); the reset throttle uses the same values.

### QA-001 Reset an active user
- Covers: Acceptance Rule 1, Success Metric 1
- Type: functional
- Given ada@a.test is logged in as admin and bob@a.test is active with session_version 3
- When ada resets bob's password to "NewPass-5678" and confirms
- Then the page shows "Password reset. The user must log in again with the new password." and exactly one reset_password audit row exists with actor ada and target bob

### QA-002 Old password fails and new password works
- Covers: Acceptance Rule 2, Success Metric 1
- Type: functional
- Given ada reset bob's password from "OldPass-1234" to "NewPass-5678"
- When bob logs in with "OldPass-1234", then with "NewPass-5678"
- Then the first login fails and the second login succeeds

### QA-003 Session version rises by exactly one
- Covers: Acceptance Rule 3, Success Metric 1
- Type: functional
- Given bob has session_version 3
- When ada resets bob's password once
- Then bob's session_version is 4

### QA-004 Old cookie stops working
- Covers: Acceptance Rule 3
- Type: security
- Given bob logged in and holds a signed cookie with session_version 3
- When ada resets bob's password and bob reloads a page with the old cookie
- Then bob sees the login form and no logged-in page

### QA-005 Password one character below the minimum
- Covers: Acceptance Rule 4
- Type: edge
- Given the minimum is MIN_PASSWORD_CHARS and ada opens the reset form for bob
- When ada confirms a password with MIN_PASSWORD_CHARS minus 1 characters
- Then the page shows the fixed password rule text, bob's hash is unchanged, and no audit row is added

### QA-006 Password exactly at the minimum
- Covers: Acceptance Rule 4
- Type: edge
- Given ada opens the reset form for bob
- When ada confirms a password with exactly MIN_PASSWORD_CHARS characters
- Then the reset succeeds and one audit row is added

### QA-007 Password at the byte maximum and one byte over
- Covers: Acceptance Rule 4
- Type: edge
- Given ada opens the reset form for bob
- When ada confirms a password of exactly MAX_PASSWORD_BYTES bytes, then one of MAX_PASSWORD_BYTES + 1 bytes made with a two-byte character at the end
- Then the first reset succeeds and the second shows the password rule text with no change

### QA-008 Create and reset use one password rule
- Covers: Acceptance Rule 4
- Type: functional
- Given a password of MIN_PASSWORD_CHARS minus 1 characters is refused on the create form
- When ada submits the same password on the reset form
- Then the reset refuses it with the same rule reasons

### QA-009 Reset an inactive user
- Covers: Acceptance Rule 5, Edge Case (inactive target)
- Type: functional
- Given ina@a.test is inactive with session_version 2
- When ada resets ina's password to "NewPass-5678"
- Then one reset_password audit row exists, ina stays inactive, and session_version is 3

### QA-010 Inactive user cannot log in until activated
- Covers: Security (inactive target)
- Type: security
- Given ada reset ina's password to "NewPass-5678"
- When ina logs in with "NewPass-5678", then ada activates ina and ina logs in again
- Then the first login fails and the second succeeds

### QA-011 Reset another admin
- Covers: Acceptance Rule 6
- Type: functional
- Given cy@a.test is an admin of tenant A
- When ada resets cy's password
- Then one reset_password audit row names ada as actor and cy as target, and cy is still admin

### QA-012 Own row has no reset button
- Covers: Acceptance Rule 7
- Type: functional
- Given ada is on the Users page
- When the user list renders
- Then ada's row shows the text "you" and no "Reset password" button, and every row of another user shows "Reset password"

### QA-013 Own id refused by the backend
- Covers: Acceptance Rule 7, Failure Mode (bypassed page)
- Type: security
- Given ada calls the reset with her own id A1 and password "NewPass-5678"
- When the call runs
- Then it is refused with "You cannot reset your own password here.", the hash and session_version of ada are unchanged, and no throttle count is added

### QA-014 Missing id
- Covers: Acceptance Rule 8
- Type: failure
- Given the id "00000000-0000-0000-0000-000000000000" does not exist
- When ada resets that id
- Then the call raises a user not found error and no row changes

### QA-015 Tenant leak
- Covers: Acceptance Rule 8, Success Metric 2
- Type: security
- Given eve@b.test (tenant B) has session_version 6 and a known hash
- When ada of tenant A sends the id of eve with password "NewPass-5678"
- Then the call raises a user not found error, eve's hash and session_version 6 are unchanged, and neither tenant gets a new audit row

### QA-016 No tenant
- Covers: Acceptance Rule 9
- Type: security
- Given a caller with no tenant in context
- When the caller resets bob's password
- Then the call raises a principal required error and bob's hash is unchanged

### QA-017 Non-admin caller
- Covers: Acceptance Rule 9
- Type: security
- Given bob@a.test is an active user with the role user
- When bob calls the reset on ina's id
- Then the call raises a principal required error and nothing changes

### QA-018 Actor loses admin role before Confirm
- Covers: Acceptance Rule 9, Edge Case (actor loses admin role)
- Type: failure
- Given ada rendered the page and then cy demoted ada before ada clicked Confirm
- When ada confirms the reset for bob
- Then the call raises a principal required error and bob's hash is unchanged

### QA-019 Own row check runs before rule and throttle
- Covers: Acceptance Rule 10
- Type: edge
- Given ada used 0 of 10 reset attempts
- When ada resets her own id with a 3-character password
- Then the own row refusal shows, the reset counter stays 0, and no hash is made

### QA-020 Rule check runs before throttle
- Covers: Acceptance Rule 10, Acceptance Rule 12
- Type: edge
- Given ada used 0 of 10 reset attempts
- When ada submits a 3-character password for bob in the service
- Then the rule refusal shows and the reset counter stays 0

### QA-021 Throttle key and separate counters
- Covers: Acceptance Rule 11
- Type: functional
- Given ada used 2 create attempts and 0 reset attempts
- When ada resets bob's password once
- Then the key "user:reset:A1" has count 1 and the key "user:create:A1" still has count 2

### QA-022 Create does not move the reset counter
- Covers: Acceptance Rule 11
- Type: edge
- Given ada used 3 reset attempts and 0 create attempts
- When ada creates one user
- Then "user:create:A1" is 1 and "user:reset:A1" stays 3

### QA-023 Eleventh reset in the window is throttled
- Covers: Acceptance Rule 11, Acceptance Rule 13
- Type: edge
- Given the limit is 10 per 3600 seconds and ada made 10 successful resets
- When ada makes an 11th reset within 3600 seconds
- Then the page shows "Too many password resets in a short time. Try again later." and bob's hash is unchanged from the 10th reset

### QA-024 Throttle window ends
- Covers: Acceptance Rule 11
- Type: edge
- Given ada is throttled after 10 resets
- When 3601 seconds pass and ada resets bob again
- Then the reset succeeds

### QA-025 Rule failures do not use quota
- Covers: Acceptance Rule 12
- Type: edge
- Given the limit is 10 and ada submits 20 passwords of 3 characters
- When ada then submits a valid password
- Then the reset succeeds and the reset counter is 1

### QA-026 Redis down fails closed
- Covers: Acceptance Rule 13, Failure Mode
- Type: failure
- Given Redis is unreachable
- When ada confirms a valid reset for bob
- Then the page shows "Password reset unavailable. Try again later.", bob's hash is unchanged, and the log line names the reset action

### QA-027 Redis down on create keeps the create text
- Covers: Acceptance Rule 17
- Type: failure
- Given Redis is unreachable
- When ada creates user "dan@a.test"
- Then the page shows the create throttle-unavailable text, not the reset text

### QA-028 No secret in logs
- Covers: Acceptance Rule 14, Success Metric 3
- Type: security
- Given log capture at DEBUG level for all loggers
- When ada runs a success, an own-row refusal, a rule refusal, a throttle refusal, a Redis failure and a not-found reset with password "NewPass-5678"
- Then no log record holds "NewPass-5678" or the bcrypt hash

### QA-029 No secret in messages or audit row
- Covers: Acceptance Rule 14, Security (Display, Audit)
- Type: security
- Given ada resets bob's password to "NewPass-5678"
- When the page text and the audit row are read
- Then neither holds "NewPass-5678" or the hash, and the audit row holds tenant, actor, action and target only

### QA-030 Session state cleared after success
- Covers: Acceptance Rule 15, Success Metric 4
- Type: security
- Given ada submits "NewPass-5678" for bob
- When the next run starts
- Then the "New password" field value is "" and no session-state value equals "NewPass-5678"

### QA-031 Session state cleared after rule refusal
- Covers: Acceptance Rule 15, Success Metric 4
- Type: security
- Given ada submits "abc" for bob
- When the next run starts
- Then the form is still open, the field is "" and no session-state value equals "abc"

### QA-032 Session state cleared after throttle refusal
- Covers: Acceptance Rule 15, Success Metric 4
- Type: security
- Given ada is over the limit
- When ada submits "NewPass-5678" and the next run starts
- Then the field is "" and no session-state value equals "NewPass-5678"

### QA-033 Session state cleared after not-found refusal
- Covers: Acceptance Rule 15, Success Metric 4
- Type: security
- Given bob was removed from tenant A's reach after the click
- When ada submits "NewPass-5678" and the next run starts
- Then the field is "" and no session-state value equals "NewPass-5678"

### QA-034 Click opens the form and calls nothing
- Covers: Acceptance Rule 16
- Type: functional
- Given ada is on the Users page
- When ada clicks "Reset password" on bob's row
- Then the form with "New password", "Confirm" and "Cancel" shows under bob's row and bob's hash is unchanged

### QA-035 Cancel changes nothing
- Covers: Acceptance Rule 16
- Type: functional
- Given the reset form is open for bob and ada typed "NewPass-5678"
- When ada clicks "Cancel"
- Then the form closes, no audit row is added, bob's hash and session_version 3 are unchanged, and the field is ""

### QA-036 Form opens under an inactive row
- Covers: Acceptance Rule 5
- Type: functional
- Given ina@a.test is inactive
- When ada clicks "Reset password" on ina's row
- Then the form shows under ina's row

### QA-037 Fixed texts for each error
- Covers: Acceptance Rule 17, Failure Mode
- Type: functional
- Given each error happens in turn: own row, throttle, rule refusal, Redis down, not found, non-admin
- When the page shows the result
- Then the texts are "You cannot reset your own password here.", "Too many password resets in a short time. Try again later.", "The new password does not meet the rules.", "Password reset unavailable. Try again later.", the shared not-found text and the shared admin-required text

### QA-038 Unknown error shows database text only
- Covers: Failure Mode
- Type: failure
- Given the database raises an unexpected error during a reset
- When ada confirms
- Then the page shows the "Database error. The action may have succeeded..." text, with no stack trace, SQL, password or hash

### QA-039 Same password as before
- Covers: Edge Case (new equals old)
- Type: edge
- Given bob's password is "OldPass-1234" and session_version is 3
- When ada resets it to "OldPass-1234"
- Then the hash differs, one audit row is added, and session_version is 4

### QA-040 Same hash string at the store
- Covers: Edge Case (same hash)
- Type: edge
- Given the store call gets the exact hash string that bob's row already holds
- When the store call runs
- Then it returns False, adds no audit row, and session_version stays 3

### QA-041 Target changed state between click and Confirm
- Covers: Edge Case (target deactivated or activated)
- Type: edge
- Given the form is open for bob and cy deactivates bob
- When ada confirms "NewPass-5678"
- Then the reset runs on the current row, bob stays inactive, and one audit row is added

### QA-042 Target gone between click and Confirm
- Covers: Edge Case (target gone)
- Type: edge
- Given the form is open for bob and bob is no longer in the list
- When the page reruns
- Then the pending action is dropped, no form shows, and no reset runs

### QA-043 Rule failure keeps the form open
- Covers: Edge Case (password breaks a rule), Acceptance Rule 12
- Type: edge
- Given the form is open for bob
- When ada confirms "abc"
- Then the page shows the password rule text, the form stays open with an empty field, and the reset counter is unchanged

### QA-044 Two admins reset each other at once
- Covers: Edge Case (concurrent resets)
- Type: edge
- Given ada and cy start a reset of each other in the same moment
- When both requests run
- Then both finish with no deadlock error, one after the other, and two audit rows exist

### QA-045 Two resets on one target at once
- Covers: Edge Case (concurrent resets)
- Type: edge
- Given ada and cy reset bob in the same moment with different passwords
- When both requests run
- Then both finish with no deadlock error, two audit rows exist, and bob's session_version is 5

### QA-046 Reset and deactivate on one target in two tabs
- Covers: Edge Case (accepted deadlock risk)
- Type: failure
- Given ada runs a reset and a deactivate on bob from two tabs at the same moment
- When one request is aborted by a database deadlock
- Then the page shows the database error text and bob's row and the audit table hold no half-written change

### QA-047 Audit insert fails
- Covers: Edge Case (audit insert fails)
- Type: failure
- Given the audit insert is made to fail
- When ada resets bob
- Then the transaction rolls back, bob's hash and session_version 3 are unchanged, and no audit row exists

### QA-048 Rerun after success does not repeat the reset
- Covers: Acceptance Rule 16
- Type: edge
- Given ada confirmed a reset for bob and the success text shows
- When ada reruns the page without a new click
- Then no second reset runs and only one audit row exists

### QA-049 Empty password
- Covers: Acceptance Rule 4
- Type: edge
- Given the form is open for bob
- When ada confirms with an empty field
- Then the password rule text shows and no throttle count is added

### QA-050 Tenant taken from login, not form
- Covers: Security (tenant isolation)
- Type: security
- Given ada of tenant A sends a crafted request that names tenant B
- When the request runs with eve's id
- Then eve's row does not change and the result is user not found

### QA-051 Narrow screen label
- Covers: Page design (768 px label check)
- Type: functional
- Given the browser is 768 px wide
- When the Users page renders
- Then the "Reset password" button label shows in full on each row of another user

### QA-052 End to end in the browser
- Covers: Success Metric 1 (browser test)
- Type: functional
- Given a browser session of ada and user "dan@a.test" made by ada with password "OldPass-1234"
- When ada resets dan's password to "NewPass-5678", then dan logs in with the new and then the old password
- Then ada sees the success text with an empty field, the new login works and the old login fails

### QA-053 Quality gates pass without relaxed thresholds
- Covers: Acceptance Rule 18
- Type: performance
- Given the finished change
- When ruff, pyright, the fast tests, the Docker integration suite, the coverage and mutation gates and the browser smoke script run
- Then each finishes with exit code 0 and no threshold is lowered
