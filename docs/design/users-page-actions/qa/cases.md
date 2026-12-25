# QA cases: users page actions

### QA-001 Activate an inactive user
- Covers: Success Metric 1 (activate)
- Type: functional
- Given tenant A has admin "ada@a.test" and inactive user "bob@a.test" with session_version 4
- When ada activates bob
- Then bob is active, session_version is 5, and exactly one activate_user audit row exists

### QA-002 Activated user can log in
- Covers: Success Metric 1 (login)
- Type: functional
- Given bob@a.test was re-activated by ada@a.test and has a known password
- When bob logs in with that password
- Then the login succeeds

### QA-003 Activate an already active user
- Covers: Edge Case (activate active user)
- Type: edge
- Given bob@a.test is active with session_version 7
- When ada activates bob
- Then the call returns False, no audit row is added, session_version stays 7, and the page shows "User activated."

### QA-004 Promote a user
- Covers: Success Metric 2 (promote)
- Type: functional
- Given plain user bob@a.test with session_version 2 in tenant A
- When ada sets bob's role to admin
- Then bob's role is admin, session_version is 3, and one promote_user audit row exists

### QA-005 Demote an admin
- Covers: Success Metric 2 (demote)
- Type: functional
- Given tenant A has admins ada@a.test and cy@a.test, cy has session_version 1
- When ada sets cy's role to user
- Then cy's role is user, session_version is 2, and one demote_user audit row exists

### QA-006 New role seen at next login and old cookie fails
- Covers: Success Metric 2 (session end)
- Type: functional
- Given bob@a.test is logged in as user and ada promotes bob to admin
- When bob reloads with the old cookie, then logs in again
- Then the old cookie is rejected and the new login shows role admin

### QA-007 Promote an admin is a no-op
- Covers: Edge Case (same role), Success Metric 4
- Type: edge
- Given cy@a.test is an admin with session_version 3
- When ada sets cy's role to admin
- Then the call returns False, no audit row is added, and session_version stays 3

### QA-008 Demote a plain user is a no-op
- Covers: Edge Case (same role), Success Metric 4
- Type: edge
- Given bob@a.test is a plain user with session_version 3
- When ada sets bob's role to user
- Then the call returns False, no audit row is added, and session_version stays 3

### QA-009 Self role change refused
- Covers: Success Metric 3, Edge Case (own id)
- Type: failure
- Given ada@a.test is an admin
- When ada sets her own role to user
- Then the call is refused with "You cannot change your own role.", the role stays admin, no audit row is added

### QA-010 Self role change to the same role is still refused
- Covers: Edge Case (own id)
- Type: edge
- Given ada@a.test is an admin
- When ada sets her own role to admin
- Then the call is refused as a self role change, not returned as False

### QA-011 Page shows no role button on own row
- Covers: Success Metric 3, Intent (after)
- Type: functional
- Given ada@a.test is logged in on the Users page
- When the table is shown
- Then ada's row shows the text "you" and no Activate, Deactivate or role button

### QA-012 Demote one of two admins is allowed
- Covers: Edge Case (two admins)
- Type: edge
- Given tenant A has exactly two active admins ada and cy
- When ada demotes cy
- Then cy becomes a user and one demote_user audit row exists

### QA-013 Last admin cannot be demoted by a caller
- Covers: Success Metric 3 (last admin), Edge Case
- Type: failure
- Given tenant A has one active admin ada and active user bob
- When bob (bypassing the page, as a non-admin) tries to demote ada
- Then the call is refused with "Admin role required." and ada stays admin

### QA-014 Trigger refusal maps to last-admin message
- Covers: Failure Mode (last admin backstop)
- Type: failure
- Given the database refuses a role update with SQLSTATE 23514 and constraint trg_users_last_admin
- When the store runs the role update
- Then the caller sees "Cannot remove the last admin." and no raw error text

### QA-015 Other 23514 error is not mapped
- Covers: Technical Constraints (mapping)
- Type: negative
- Given the database refuses a role update with SQLSTATE 23514 and a different constraint name
- When the store runs the role update
- Then the error is not shown as the last-admin message and the page shows the "Database error" text

### QA-016 Two admins demote each other at once
- Covers: Edge Case (concurrent demote)
- Type: edge
- Given ada and cy are the only two admins and both start a demotion of the other at the same time
- When both calls run
- Then one succeeds, the other gets "Admin role required.", and one admin remains

### QA-017 Foreign tenant user is not changed
- Covers: Success Metric 5
- Type: security
- Given admin ada of tenant A and user zed@b.test of tenant B
- When ada activates, promotes and demotes zed's id
- Then each call is refused as user not found, zed is unchanged, and no audit row exists

### QA-018 Missing id
- Covers: Edge Case (foreign or missing id)
- Type: failure
- Given no user has id 999999
- When ada sets the role of id 999999 to admin
- Then the call is refused as user not found

### QA-019 Invalid role refused
- Covers: Technical Constraints (valid_role), Failure Mode (bypassed page)
- Type: failure
- Given bob@a.test is a plain user
- When ada sets bob's role to "superuser"
- Then the call is refused as a create refusal, bob's role stays user, no audit row is added

### QA-020 Empty role refused
- Covers: Technical Constraints (valid_role)
- Type: failure
- Given bob@a.test is a plain user
- When ada sets bob's role to an empty string
- Then the call is refused and nothing changes

### QA-021 Non-admin caller refused
- Covers: Goals (backend refuses non-admin)
- Type: security
- Given bob@a.test is a plain user in tenant A and carol@a.test is inactive
- When bob activates carol and sets another user's role
- Then both calls are refused with "Admin role required." and nothing changes

### QA-022 Role change on inactive user
- Covers: Edge Case (inactive target)
- Type: edge
- Given dan@a.test is inactive with session_version 6
- When ada sets dan's role to admin
- Then the call returns False, no audit row is added, role and session_version are unchanged

### QA-023 Inactive admin target
- Covers: Edge Case (inactive admin)
- Type: edge
- Given eve@a.test is an inactive admin
- When ada sets eve's role to user
- Then the call returns False, no audit row, and eve's role stays admin

### QA-024 Audit insert failure rolls back
- Covers: Edge Case (audit insert fails)
- Type: failure
- Given the audit insert is forced to fail
- When ada promotes bob@a.test
- Then bob's role stays user, session_version is unchanged, and the page shows the "Database error" text

### QA-025 Audit action names accepted
- Covers: Success Metric 6 (six CHECK names)
- Type: functional
- Given the migration is applied
- When a row is inserted for each of create_user, deactivate_user, activate_user, promote_user, demote_user, reset_password
- Then all six inserts succeed

### QA-026 Seventh audit name rejected
- Covers: Success Metric 6 (exactly six)
- Type: negative
- Given the migration is applied
- When a row with action "delete_user" is inserted
- Then the insert fails on the audit CHECK

### QA-027 Longest action name fits
- Covers: Technical Constraints (32 characters)
- Type: edge
- Given the migration is applied
- When the audit rows with the six names are read back
- Then every name is 32 characters or fewer

### QA-028 Session trigger fires on role change
- Covers: Success Metric 6, Technical Constraints (trigger)
- Type: functional
- Given user bob has session_version 10
- When bob's role changes from user to admin directly in the database
- Then session_version is 11

### QA-029 Session trigger bumps once on is_active change
- Covers: Technical Constraints (trigger)
- Type: edge
- Given user bob has session_version 10 and role user
- When bob's is_active changes to false
- Then session_version is 11 exactly

### QA-030 Update that changes nothing does not bump
- Covers: Success Metric 4
- Type: edge
- Given user bob has session_version 10 and role user
- When bob's role is updated to user
- Then session_version stays 10

### QA-031 Migration upgrade and downgrade
- Covers: Success Metric 6 (upgrade, downgrade)
- Type: functional
- Given a database at the previous head with only create_user and deactivate_user audit rows
- When the migration upgrades, then downgrades
- Then the CHECK holds six names after upgrade and two after downgrade, and the old trigger returns without role

### QA-032 Downgrade stops with new action rows
- Covers: Failure Mode (downgrade), Success Metric 6
- Type: failure
- Given one promote_user audit row exists
- When the migration downgrade runs
- Then it stops with an error and the CHECK, trigger and audit rows stay as before

### QA-033 Forced RLS stays after refused downgrade
- Covers: Technical Constraints (NO FORCE window)
- Type: security
- Given one demote_user audit row exists
- When the downgrade is refused
- Then forced row security on the audit table is still on

### QA-034 Forced RLS on after successful downgrade
- Covers: Technical Constraints (NO FORCE window)
- Type: security
- Given only create_user audit rows exist
- When the downgrade succeeds
- Then forced row security on the audit table is on

### QA-035 Page buttons per row state
- Covers: Intent (after), Goals
- Type: functional
- Given ada is logged in, bob is active, dan is inactive
- When the Users page is shown
- Then bob's row has Deactivate and "Make admin", dan's row has Activate only, and ada's row has "you"

### QA-036 Make user label for an admin row
- Covers: Technical Plan 6
- Type: functional
- Given cy@a.test is an active admin and not the logged-in user
- When the Users page is shown
- Then cy's row shows "Make user"

### QA-037 Activate needs no confirm
- Covers: Alternatives (no confirm for Activate)
- Type: functional
- Given dan@a.test is inactive
- When ada clicks Activate on dan's row
- Then dan is active at once, "User activated." shows, and no confirm panel appears

### QA-038 Role confirm flow
- Covers: Technical Plan 6 (confirm)
- Type: functional
- Given bob@a.test is an active plain user
- When ada clicks "Make admin", then Confirm
- Then the panel "Make bob@a.test an admin?" shows first, and after Confirm bob is an admin

### QA-039 Cancel leaves the role unchanged
- Covers: Failure Mode (page abandoned)
- Type: functional
- Given the panel "Make bob@a.test an admin?" is shown
- When ada clicks Cancel
- Then bob's role stays user and no audit row is added

### QA-040 Another click abandons the pending state
- Covers: Failure Mode (page abandoned)
- Type: edge
- Given the panel "Deactivate bob@a.test?" is shown
- When ada clicks "Make admin" on cy's row
- Then only the panel for cy shows and bob stays active

### QA-041 Deactivate confirm still works
- Covers: Non-goals (deactivate unchanged)
- Type: functional
- Given bob@a.test is active
- When ada clicks Deactivate, then Confirm
- Then bob is inactive and one deactivate_user audit row exists

### QA-042 Confirm uses stored role
- Covers: Technical Plan 6 (stored role)
- Type: edge
- Given ada opened "Make bob@a.test an admin?" and cy then promoted bob
- When ada clicks Confirm
- Then no second audit row is written and the page drops the pending state

### QA-043 Stale pending: target now inactive
- Covers: Edge Case (stale pending state)
- Type: edge
- Given the panel "Make bob@a.test an admin?" is shown and cy deactivates bob
- When the page reruns
- Then the panel disappears and Confirm does nothing

### QA-044 Stale pending: target gone
- Covers: Edge Case (stale pending state)
- Type: edge
- Given a pending role change for bob's id and bob's row is no longer listed
- When the page reruns
- Then the pending state is dropped and no change happens

### QA-045 Stale pending: target is own row
- Covers: Edge Case (stale pending state)
- Type: edge
- Given a pending state holds ada's own id
- When the page reruns
- Then the pending state is dropped and ada's role stays admin

### QA-046 Message for not found
- Covers: Failure Mode (fixed message)
- Type: failure
- Given bob was deleted after the page loaded
- When ada confirms a role change for bob
- Then the page shows the fixed not-found text and no stack trace

### QA-047 Message for unknown error
- Covers: Failure Mode (unknown error)
- Type: failure
- Given the database is unreachable
- When ada clicks Activate on dan
- Then the page shows "Database error. The action may have succeeded..." and no SQL or raw text

### QA-048 Last admin message text
- Covers: Technical Plan 6 (messages)
- Type: functional
- Given the service raises the last-admin refusal on a deactivate
- When the page shows the result
- Then the text is "Cannot remove the last admin."

### QA-049 No secret in refusal logs
- Covers: Technical Constraints (no secret in logs)
- Type: security
- Given a refused role change for bob@a.test
- When the logs are read
- Then they hold no password hash and no raw error text

### QA-050 Role in the info log
- Covers: Technical Plan 4 (log)
- Type: functional
- Given ada promotes bob and then demotes cy
- When the info logs are read
- Then the two entries show role=admin and role=user

### QA-051 Role update is concurrent-safe with deactivate
- Covers: Edge Case (concurrency)
- Type: performance
- Given two admins act on the same target at the same time, 20 runs
- When both calls finish
- Then no call hangs more than 5 seconds and the tenant always has at least one active admin

### QA-052 Repeated activate click
- Covers: Edge Case (double click)
- Type: edge
- Given dan@a.test is inactive
- When ada clicks Activate twice in a row
- Then one activate_user audit row exists and session_version rose by 1

### QA-053 Repeated role confirm
- Covers: Edge Case (repeat)
- Type: edge
- Given ada confirmed "Make bob an admin" once
- When ada confirms the same action again
- Then no second promote_user audit row exists

### QA-054 Actions not run in widget callbacks
- Covers: Technical Constraints (script body)
- Type: functional
- Given ada clicks Confirm on a role change
- When the page reruns once
- Then the change is applied in that rerun and the table shows the new role
