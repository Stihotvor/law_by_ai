# QA cases: UI auth guard and navigation

### QA-001 Anonymous visitor sees only the login form
- Covers: Business Goals 1, Success Metric 1, T3
- Type: functional
- Given no session cookie, the app is open at `/`
- When the page loads
- Then the login form shows, and the count of page links in the sidebar is 0 and no page name (Procedures, Fetch, Users) shows

### QA-002 No dev toolbar for anonymous visitor
- Covers: Business Goals 1, T3 e2e
- Type: security
- Given no session cookie, the app is open at `/` in a browser
- When the page loads
- Then the text "Deploy" does not show anywhere

### QA-003 Protected URL /fetch leads to login
- Covers: Business Goals 2
- Type: functional
- Given no session cookie, the browser opens `/fetch`
- When the page loads
- Then the login form shows and the Fetch page content does not show

### QA-004 Anonymous visit to /users shows login, not the role error
- Covers: Business Goals 2, root cause
- Type: functional
- Given no session cookie, the browser opens `/users`
- When the page loads
- Then the login form shows and the text "Admin role required." does not show

### QA-005 Return to asked page after admin login
- Covers: Business Goals 2, Success Metric 3
- Type: functional
- Given no session cookie, the browser opens `/users`, and admin account "admin1" exists
- When the visitor logs in as "admin1" with the right password
- Then the Users page shows

### QA-006 Failed then good login still lands on /users
- Covers: Edge Case 4
- Type: edge
- Given no session cookie, the browser opens `/users`, and the visitor enters a wrong password for "admin1" once and sees the login error
- When the visitor enters the right password for "admin1"
- Then the Users page shows

### QA-007 Anonymous visit to Home
- Covers: Edge Case 1
- Type: edge
- Given no session cookie, the browser opens `/`
- When the visitor logs in as "user1" (role user)
- Then the Home page shows

### QA-008 Anonymous visit to unknown path
- Covers: Edge Case 2
- Type: edge
- Given no session cookie, the browser opens `/nope`
- When the visitor logs in as "user1"
- Then the Home page shows with no exception text

### QA-009 User menu lists Home and Procedures only
- Covers: Business Goals 3, Success Metric 2
- Type: functional
- Given "user1" (role user) is signed in
- When the Home page loads
- Then the sidebar menu has exactly 2 entries, Home and Procedures

### QA-010 Admin menu lists four pages
- Covers: Success Metric 2
- Type: functional
- Given "admin1" (role admin) is signed in
- When the Home page loads
- Then the sidebar menu has exactly 4 entries: Home, Procedures, Fetch, Users

### QA-011 User on admin URL sees no-access message
- Covers: Business Goals 4, Success Metric 4
- Type: functional
- Given "user1" (role user) is signed in
- When "user1" opens `/users`
- Then the text "You do not have access to this page." shows with a link to Home, and the Users page content does not show

### QA-012 User on /fetch sees no-access message
- Covers: Business Goals 4
- Type: functional
- Given "user1" (role user) is signed in
- When "user1" opens `/fetch`
- Then the text "You do not have access to this page." and a Home link show, and no Fetch form shows

### QA-013 Anonymous visit to /users then user login
- Covers: Edge Case 3
- Type: edge
- Given no session cookie, the browser opens `/users`
- When the visitor logs in as "user1" (role user)
- Then the no-access message shows and the Users page content does not show

### QA-014 Home link on no-access message works
- Covers: Business Goals 4
- Type: functional
- Given "user1" sees the no-access message on `/users`
- When "user1" clicks the Home link
- Then the Home page shows

### QA-015 Logout from /users, login as another account
- Covers: Edge Case 5
- Type: edge
- Given "admin1" is signed in on `/users`, then logs out and the browser URL is still `/users`
- When the visitor logs in as "user1"
- Then the Home page shows, not the no-access message for the old target

### QA-016 Logout then login as admin does not reuse old target
- Covers: Edge Case 5
- Type: edge
- Given "admin1" logged out from `/users`, the URL still shows `/users`
- When the visitor logs in as "admin1" again
- Then the Home page shows

### QA-017 Demoted admin signs out
- Covers: Edge Case 6
- Type: edge
- Given "admin1" is signed in and an owner changes the role of "admin1" to user and raises the session version
- When "admin1" reloads the page
- Then the login form shows, and after login as "admin1" the menu lists Home and Procedures only

### QA-018 Session user with no role fails closed
- Covers: Edge Case 7
- Type: failure
- Given a signed-in session whose user record has no role
- When the Home page loads, then `/users` opens
- Then the menu lists Home only and `/users` shows the no-access message

### QA-019 User with unknown role "guest"
- Covers: Edge Case 7, T3
- Type: negative
- Given a signed-in session whose user record has role "guest"
- When the Home page loads
- Then the menu lists Home only

### QA-020 Database down during login
- Covers: Failure Mode 1
- Type: failure
- Given the database is stopped and the visitor opened `/users`
- When the visitor submits a login for "admin1"
- Then the existing generic error shows, and no page name and no page content shows

### QA-021 Redis down during login
- Covers: Failure Mode 1
- Type: failure
- Given Redis is stopped and the visitor opened `/fetch`
- When the visitor submits a login for "admin1"
- Then the existing generic error shows, and no page name and no page content shows

### QA-022 Stored target no longer allowed
- Covers: Failure Mode 2
- Type: failure
- Given a visitor opened `/users`, then an owner removed the admin role of "admin1" before login
- When "admin1" logs in
- Then the Home page or the no-access message shows and no exception text shows

### QA-023 Error text hides traceback
- Covers: Failure Mode 4
- Type: security
- Given the app has an error during an anonymous run
- When the visitor loads the page
- Then no traceback and no file path shows

### QA-024 Sidebar closed at 375 px
- Covers: Business Goals 5, T3 e2e
- Type: functional
- Given "user1" is signed in and the browser width is 375 px
- When the Home page loads
- Then the sidebar is closed (aria-expanded is "false")

### QA-025 Return target is not a free URL
- Covers: Technical Constraints (no open redirect)
- Type: security
- Given no session cookie, the browser opens `/users?next=https://evil.example.com`
- When the visitor logs in as "admin1"
- Then the app stays on its own domain and shows the Users page or Home, never `evil.example.com`

### QA-026 Repeated reload while anonymous keeps target
- Covers: Edge Case 4, repeated action
- Type: edge
- Given no session cookie, the browser opens `/users` and reloads the login form 3 times
- When the visitor logs in as "admin1"
- Then the Users page shows

### QA-027 Users page body never runs for user
- Covers: Risks (no page module runs)
- Type: security
- Given "user1" is signed in
- When "user1" opens `/users`
- Then the user list (for example account "admin1") does not show

### QA-028 Old pages folder absent
- Covers: Technical Plan, T1
- Type: functional
- Given the built app image
- When the app starts and the sidebar is inspected before login
- Then no menu entry shows, and the folder `src/ui/pages/` does not exist

### QA-029 Config options set
- Covers: Failure Mode 3, T1
- Type: functional
- Given the app config file
- When the app starts through `scripts/e2e.sh`
- Then the start succeeds, the toolbar mode is "viewer" and error details are "none"

### QA-030 Empty username and password at login
- Covers: negative input
- Type: failure
- Given the login form shows on `/users`
- When the visitor submits with empty username and empty password
- Then the login fails with the existing error and the Users page does not show

### QA-031 Logout while on Procedures, login as user
- Covers: Edge Case 5
- Type: edge
- Given "user1" logged out from `/procedures`
- When "user1" logs in again
- Then Home shows and the logout button appears once
