# QA cases: Users page layout

### QA-001 Headers at 1280 px
- Covers: R1, Success Metric 1, T1
- Type: functional
- Given an admin is logged in, the viewport is 1280 px wide, and the list holds user "anna@example.com" (active, role user), "bob@example.com" (inactive, role user) and "root@example.com" (active, role admin)
- When the Users page opens
- Then the 4 headers (Email, Role, Status, Actions) show in full, with 0 clipped and 0 wrapped inside a word

### QA-002 Buttons of an active user at 1280 px
- Covers: R1, Success Metric 1
- Type: functional
- Given the same list at 1280 px, row "anna@example.com" (active, role user)
- When the Users page opens
- Then the buttons "Make admin", "Reset password" and "Deactivate" show in full, with 0 clipped

### QA-003 Buttons of an inactive user at 1280 px
- Covers: R1, Edge Case (status "inactive")
- Type: edge
- Given the same list at 1280 px, row "bob@example.com" (inactive)
- When the Users page opens
- Then the text "inactive" and the visible buttons of that row (such as "Activate") show in full, with 0 clipped

### QA-004 Admin row at 1280 px
- Covers: R1, Edge Case (role "admin")
- Type: edge
- Given the same list at 1280 px, row "root@example.com" (role admin, another admin than the viewer)
- When the Users page opens
- Then "admin" shows on one line with no split such as "admi n", and its buttons show in full

### QA-005 Labels at 768 px
- Covers: R2
- Type: functional
- Given the same list and a viewport 768 px wide
- When the Users page opens
- Then the 4 headers and every button label show with 0 clipped, or the gap is written in qa/results.md

### QA-006 Long email address
- Covers: Edge Case (long email)
- Type: edge
- Given a user with email "very.long.firstname.lastname.organisation@subdomain.example-company.eu" (70 characters) and a 1280 px viewport
- When the Users page opens
- Then the email shows in full or ends in a clean cut, and the Role, Status and button columns stay unclipped

### QA-007 Own row
- Covers: R3, Edge Case (own row)
- Type: functional
- Given admin "root@example.com" is logged in and sees own row
- When the Users page opens
- Then the row shows the text "you" and no button, and "you" is not clipped

### QA-008 Viewport below 640 px
- Covers: Edge Case (narrow viewport)
- Type: edge
- Given the same list and a viewport 600 px wide
- When the Users page opens
- Then the columns stack and every label shows in full with no loss of a button

### QA-009 Create user
- Covers: R3
- Type: functional
- Given an admin on the Users page
- When the admin creates user "carol@example.com" with a 12-character password
- Then "carol@example.com" shows in the list as active with role user

### QA-010 Create user with a bad email
- Covers: R3, negative
- Type: failure
- Given an admin on the Users page
- When the admin creates a user with email "not-an-email"
- Then an error shows and the list keeps its row count

### QA-011 Create duplicate user
- Covers: R3, negative
- Type: failure
- Given "anna@example.com" exists
- When the admin creates "anna@example.com" a second time
- Then an error shows and the list holds 1 row for that email

### QA-012 Deactivate user
- Covers: R3
- Type: functional
- Given active user "anna@example.com"
- When the admin clicks "Deactivate" on that row
- Then the row shows status "inactive" and offers "Activate"

### QA-013 Repeated deactivate click
- Covers: R3, negative
- Type: edge
- Given "anna@example.com" was just deactivated
- When the admin reloads the page and views that row
- Then the row shows "inactive" and has no "Deactivate" button

### QA-014 Activate user
- Covers: R3
- Type: functional
- Given inactive user "bob@example.com"
- When the admin clicks "Activate"
- Then the row shows status "active"

### QA-015 Role change
- Covers: R3
- Type: functional
- Given active user "anna@example.com" with role user
- When the admin clicks "Make admin"
- Then the row shows role "admin"

### QA-016 Reset password
- Covers: R3
- Type: functional
- Given user "anna@example.com"
- When the admin clicks "Reset password"
- Then the page shows the reset result, as before the change, and the user stays in the list

### QA-017 Unit tests unchanged
- Covers: R3, T1 scenario "behavior kept"
- Type: functional
- Given the page after the change and no edit to the Users unit tests
- When `.venv/bin/pytest -m "not integration"` runs
- Then 0 tests fail

### QA-018 E2E checks every label
- Covers: R4
- Type: functional
- Given the e2e Users test after the change
- When the test runs at 1280 px and at 768 px
- Then it checks 4 headers and every button of the active, inactive and admin rows, and it does not check Deactivate only

### QA-019 E2E detects a clip
- Covers: R4, Failure Mode (wide layout hides a clip at 768 px)
- Type: failure
- Given a test build where the Status column weight is 1 and "inactive" wraps at 768 px
- When the e2e Users test runs at 768 px
- Then the test fails and names the clipped label

### QA-020 Zero clips metric
- Covers: Success Metric 1
- Type: performance
- Given the e2e run at 1280 px with 3 rows
- When the clip count is summed over 4 headers and all buttons
- Then the count is 0

### QA-021 Quality gate
- Covers: Success Metric 2
- Type: functional
- Given the change is committed with the test
- When ruff check, ruff format --check, pyright and pytest run
- Then all 4 exit with code 0

### QA-022 Weights fail to fix the clip
- Covers: Failure Mode (weights alone do not fix it)
- Type: failure
- Given weights tuned and "Reset password" still clips at 1280 px
- When the e2e test runs
- Then the test fails, and no label is shortened. The gap is reported at G2.

### QA-023 Other pages keep centered layout
- Covers: decision (Users page only), T1
- Type: edge
- Given an admin on the Users page in wide layout
- When the admin opens the login page or another page
- Then that page shows in the centered layout and the Users page does not change it
- Checked by the e2e navigation test: sidebar Users to Home returns to the centered layout (app.py sets layout="centered" on every run).

### QA-024 Non-admin access
- Covers: R3 (RBAC unchanged), security
- Type: security
- Given a logged-in user with role "user"
- When the user opens the Users page
- Then access is refused as before and no user list shows
