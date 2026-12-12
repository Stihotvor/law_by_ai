# Brief: users page actions (activate and set role)

## Overview
Add two admin actions to the Users page: activate an inactive user and set the role of an active user. Each action goes through a new `UserService` method, a new store method, one audit row and an ended session. Size M: new port methods and one migration, no new service and no new table.

## Analysis
- `deactivate_user` is the model. Service: `_actor()`, `_RefusalLog`, one store call, an INFO audit log. Store: one transaction, locks, change, `_record_action`. The page: button, confirm, `_run`.
- The session trigger already bumps `session_version` for `is_active` and `password_hash`. Activate needs no code for the bump. A role change needs the trigger to watch `role`.
- The audit CHECK blocks any new action name. A migration is a must.
- `_session_user` reads the role from the database on every rerun, so a demotion takes effect on the next rerun of the target. The bump forces a new login and ends cookies that were signed before the change.
- The last-admin trigger refuses a demotion of the last active admin. The store needs the same early lock and clear error that deactivate has.

## Goals vs. Non-Goals
Goals: activate, promote, demote on the page; audit rows with distinct names; session end on a role change; the same tenant and principal rules as deactivate; tests at unit, integration and browser level.
Non-goals: reset password, `ck_users_role`, own-role change, own-password flow, delete user.

## Alternatives Weighed
- **A. Three focused methods (recommended).** `activate_user`, `set_role` now, `reset_password` in PR 2. Mechanism: one service method and one store method per action, each with its own error list and audit name. Trade-off: more code and port surface. Fails when a fourth field change appears and the methods multiply.
- **B. One `update_user(user_id, **changes)`.** Mechanism: one method that applies any field set. Trade-off: less code, but a wide input and one audit name per call, so a rule per field hides inside branches (self role change, last admin, password rules). Fails when a caller passes a combination that nobody tested, such as a role and a password in one call.
- **C. Bump `session_version` in the store after a role change.** Mechanism: a second UPDATE in the same transaction. Trade-off: no trigger change, but a second code path that a new writer can forget. Fails the first time someone changes `role` with plain SQL or seed code. The owner decided on the trigger.
- **D. Audit action `change_role` with the new role in a second column.** Trade-off: one CHECK name, but needs a new audit column and a larger migration. Fails the append-only rule: the audit shape changes for all actions. Not chosen. `promote_user` and `demote_user` put the direction in the name.

## Key Decisions
1. Option A, with two methods in this PR. `set_role` returns `bool` and writes one of two audit names.
2. The trigger carries the session bump for `role` (owner decision).
3. `SelfRoleChangeError` is a new error class next to `SelfDeactivationError`. The store refuses it after the not-found check, as for deactivate. The page hides the button on the own row.
4. One migration revision, six audit action names (`reset_password` included for PR 2).
5. The confirm step covers set role. Activate has no confirm step because it is reversible and gives access only to an account that an admin already knew.
6. The pending state holds (action, user id, new role), so the stale check works for every action and Confirm applies the role the admin saw.
