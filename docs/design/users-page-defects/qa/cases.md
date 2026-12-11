# QA cases: users page defects

### QA-001 Full button label
- Covers: Success Metrics; defect 1
- Type: functional
- Given admin admin@x.pl is logged in and user bob@x.pl (active) is listed, desktop width
- When the admin opens the Users page
- Then the button on the bob@x.pl row reads "Deactivate" in full and its text is not clipped

### QA-002 Label at 768 px
- Covers: Edge Case: narrow width
- Type: edge
- Given the same list, browser width 768 px
- When the admin opens the Users page
- Then the button text "Deactivate" is fully readable, with no clipping

### QA-003 Own row has no button
- Covers: Success Metrics; defect 2
- Type: functional
- Given admin admin@x.pl is logged in and is the only admin
- When the admin opens the Users page
- Then the own row shows the text "you" and no Deactivate button

### QA-004 Second admin row keeps button
- Covers: Edge Case: second admin row
- Type: edge
- Given admins admin@x.pl and eve@x.pl are both active and admin@x.pl is logged in
- When the admin opens the Users page
- Then the eve@x.pl row has a Deactivate button and the own row has none

### QA-005 Last-admin refusal still holds
- Covers: Edge Case: second admin row; Failure Mode: backend rules hold
- Type: security
- Given admin admin@x.pl is logged in and the store treats eve@x.pl as the last active admin
- When the admin confirms Deactivate on the eve@x.pl row
- Then the page shows the fixed last-admin message and no stack trace

### QA-006 Inactive user shows no button
- Covers: Edge Case: inactive users
- Type: edge
- Given user old@x.pl is inactive
- When the admin opens the Users page
- Then the old@x.pl row has no Deactivate button

### QA-007 Deactivate needs Confirm
- Covers: Goals: confirm step
- Type: functional
- Given active user bob@x.pl is listed
- When the admin clicks Deactivate on the bob@x.pl row
- Then a panel shows "Deactivate bob@x.pl?" with Confirm and Cancel, and bob@x.pl is still active

### QA-008 Confirm deactivates
- Covers: Goals: confirm step
- Type: functional
- Given the confirm panel is open for bob@x.pl
- When the admin clicks Confirm
- Then bob@x.pl becomes inactive and a success message shows

### QA-009 Cancel keeps user active
- Covers: Failure Mode: confirm abandoned
- Type: functional
- Given the confirm panel is open for bob@x.pl
- When the admin clicks Cancel
- Then the panel closes and bob@x.pl is still active

### QA-010 Other action drops confirm
- Covers: Failure Mode: confirm abandoned
- Type: edge
- Given the confirm panel is open for bob@x.pl
- When the admin submits the create form with new@x.pl and a 12 character password
- Then the panel for bob@x.pl is gone and bob@x.pl is still active

### QA-011 Deactivate on another row replaces pending
- Covers: Edge Case: pending confirm state
- Type: edge
- Given the confirm panel is open for bob@x.pl and ann@x.pl is active
- When the admin clicks Deactivate on the ann@x.pl row
- Then only the ann@x.pl panel shows and Confirm deactivates ann@x.pl, not bob@x.pl

### QA-012 Stale confirm after target deactivated elsewhere
- Covers: Edge Case: stale confirm state
- Type: edge
- Given the confirm panel is open for bob@x.pl and another admin then deactivates bob@x.pl
- When the first admin page reruns
- Then the panel is gone and no user is changed by the old state

### QA-013 Stale confirm after target removed
- Covers: Edge Case: stale confirm state
- Type: edge
- Given the confirm panel is open for bob@x.pl and bob@x.pl is then removed from the list
- When the page reruns
- Then the panel is gone and no other row is affected

### QA-014 Double click on Confirm
- Covers: Edge Case: double click on Confirm
- Type: edge
- Given bob@x.pl is active, the confirm panel is open, and the second run finds bob@x.pl already inactive
- When the admin double clicks Confirm
- Then the page shows success and no error message

### QA-015 Successful create clears form
- Covers: Success Metrics; defect 3; Failure Mode: create succeeds
- Type: functional
- Given the form has email new@x.pl, name Nina Nowak, role admin, password Str0ngPass!12
- When the admin submits and the service accepts
- Then a success message shows, email, name and password are empty, and role is back to the default

### QA-016 Duplicate email message unchanged
- Covers: Success Metrics; Failure Mode: service refuses
- Type: failure
- Given user bob@x.pl exists and the form has bob@x.pl, name Bob, and a 12 character password
- When the admin submits the form
- Then the page shows exactly "Cannot create this user.", email, name and role stay, and the password is empty

### QA-017 Email without at sign
- Covers: Edge Case: email abc; Failure Mode: page check fails
- Type: failure
- Given the form has email abc, name Ann, and a 12 character password
- When the admin submits
- Then the page shows an email format reason, the create counter does not move, email and name stay, and the password is cleared

### QA-018 Email with two at signs
- Covers: Edge Case: two @
- Type: failure
- Given the form has email a@b@x.pl and a 12 character password
- When the admin submits
- Then the page shows an email format reason and the create counter does not move

### QA-019 Empty email
- Covers: Edge Case: empty email
- Type: failure
- Given the form has an empty email and a 12 character password
- When the admin submits
- Then the page shows an email reason and the create counter does not move

### QA-020 Email of 256 characters accepted
- Covers: Edge Case: email over 256
- Type: edge
- Given the form has an email of exactly 256 characters with one @ and a 12 character password
- When the admin submits
- Then the page shows no email length reason and the service is called once

### QA-021 Email of 257 characters refused
- Covers: Edge Case: email over 256
- Type: failure
- Given the form has an email of 257 characters with one @
- When the admin submits
- Then the page shows an email length reason and the create counter does not move

### QA-022 Email with spaces and capitals
- Covers: Edge Case: surrounding spaces and capitals
- Type: edge
- Given the form has email "  Bob@X.PL  " and a 12 character password, and no such user exists
- When the admin submits
- Then the page check accepts it and user bob@x.pl is created

### QA-023 Password of 11 characters
- Covers: Edge Case: password 11 characters
- Type: failure
- Given the form has email new@x.pl and password abcdefghijk (11 characters)
- When the admin submits
- Then the page shows a password length reason and the create counter does not move

### QA-024 Password of 12 characters
- Covers: Edge Case: password 12 characters
- Type: edge
- Given the form has email new@x.pl and password abcdefghijkl (12 characters)
- When the admin submits
- Then the page shows no password reason and the service is called once

### QA-025 Password over the byte limit
- Covers: Edge Case: password over MAX_PASSWORD_BYTES
- Type: failure
- Given the form has a password of 4-byte emoji characters whose byte size is over MAX_PASSWORD_BYTES and whose character count is under it. OPEN: the numeric byte limit is not in the design docs.
- When the admin submits
- Then the page shows a password length reason and the create counter does not move

### QA-026 Name of 256 characters accepted
- Covers: Edge Case: name over 256
- Type: edge
- Given the form has a name of 256 characters, email new@x.pl and a 12 character password
- When the admin submits
- Then the page shows no name reason and the service is called once

### QA-027 Name of 257 characters refused
- Covers: Edge Case: name over 256
- Type: failure
- Given the form has a name of 257 characters, email new@x.pl and a 12 character password
- When the admin submits
- Then the page shows a name length reason and the create counter does not move

### QA-028 Empty name allowed
- Covers: Edge Case: empty name; Open for the owner
- Type: edge
- Given the form has email new@x.pl, an empty name and a 12 character password. OPEN: the owner may require the name.
- When the admin submits
- Then the user is created and no name reason shows

### QA-029 Several errors at once
- Covers: Edge Case: several errors at once
- Type: failure
- Given the form has email abc, a 5 character password and a 257 character name
- When the admin submits
- Then one render shows the email, password and name reasons together

### QA-030 Role outside the select
- Covers: Edge Case: role value not in the select
- Type: security
- Given a crafted call asks the service to create new@x.pl with role superuser
- When the service receives the create
- Then the service refuses it and the page shows no stack trace

### QA-031 Reasons never repeat input
- Covers: Technical Constraints: security
- Type: security
- Given the form has email secret-typo and password Sh0rtPw!1
- When the admin submits
- Then no message contains secret-typo, the password or a hash

### QA-032 Throttle refusal keeps fields
- Covers: Failure Mode: service refuses
- Type: failure
- Given the admin has reached the per-admin create limit and the form has valid input
- When the admin submits
- Then the existing fixed throttle message shows, email, name and role stay, and the password is cleared

### QA-033 Redis down on create
- Covers: Failure Mode: service refuses
- Type: failure
- Given Redis is unreachable and the form has valid input
- When the admin submits
- Then the existing fixed message shows with no raw error text and the password is cleared

### QA-034 Database error on create
- Covers: Failure Mode: service refuses; no stack trace
- Type: failure
- Given the database fails the insert and the form has valid input
- When the admin submits
- Then a fixed message shows with no SQL or stack trace and the password is cleared

### QA-035 Page typos do not use the create limit
- Covers: Technical Constraints: limiter
- Type: performance
- Given the admin submitted 3 invalid emails (abc, a@@b, empty) and the limit counter is at 0
- When the admin then submits one valid create
- Then the limit counter is 1 and the create succeeds

### QA-036 Tenant scope on create
- Covers: Failure Mode: tenant scope holds
- Type: security
- Given an admin of tenant A is logged in and the form has no tenant field
- When the admin creates new@x.pl
- Then the user appears only in tenant A and never in tenant B

### QA-037 Demoted session cannot deactivate
- Covers: Failure Mode: admin principal holds
- Type: security
- Given a session whose role is now user and a confirm state for bob@x.pl
- When the session clicks Confirm
- Then bob@x.pl stays active and the page refuses the action

### QA-038 Browser smoke test
- Covers: Success Metrics: e2e
- Type: functional
- Given the e2e script runs the users page case at default width and at 768 px
- When the case checks the label, the own row, the form reset and a bad email
- Then all four checks pass

### QA-039 Quality gates
- Covers: Success Metrics: gates
- Type: performance
- Given the branch is complete
- When ruff check, ruff format --check, pyright, pytest -m "not integration", coverage and mutation gates run
- Then all pass with no threshold lowered
