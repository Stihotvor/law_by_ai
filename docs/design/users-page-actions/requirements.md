# Requirements: users page actions (activate and set role)

An admin cannot re-activate a user or change a role on the Users page. The only fix is a database edit. This task adds both actions. Reset password is the second PR of the same issue.

## Business Goals
- Who gains: an admin who manages users of one tenant. The admin can re-activate an inactive user and promote or demote an active user from the page, with an audit row and with old sessions ended.
- Decided by the owner (issue comment, 2026-12-11): two PRs. PR 1 (this task) holds the migration, activate, set role, the page and the tests. PR 2 holds reset password, with its own throttle key prefix. An admin cannot change the own role. The migration extends the session trigger for `role`. No `ck_users_role` in this task.
- Non-goals: reset password (PR 2), `ck_users_role`, a change-own-password flow, bulk actions, delete user, any change to create and deactivate behaviour (except the shared pending-action key and the neutral last-admin text on the page, with their test updates), changes to the last-admin trigger.

## Intent (before)

```mermaid
flowchart LR
    R[User row] --> A{Active?}
    A -- yes --> D[Deactivate, then Confirm]
    A -- no --> N[No action. Fix in the database]
```

## Intent (after)

```mermaid
flowchart LR
    R[User row] --> O{Own row?}
    O -- yes --> Y[Text: you. No action]
    O -- no --> A{Active?}
    A -- no --> AC[Activate]
    A -- yes --> D[Deactivate, then Confirm]
    A -- yes --> RL[Make admin or Make user, then Confirm]
    AC --> S[(Service, store, audit row, session version bump)]
    RL --> S
```

## Success Metrics
- An admin re-activates an inactive user. The user can log in again. One `activate_user` audit row exists.
- An admin promotes a user and demotes an admin. One `promote_user` or `demote_user` audit row exists. The target session ends (`session_version` rises by one) and the next login shows the new role.
- A demotion of the last active admin is refused with a fixed message. A role change on the own row is refused in the service and the page shows no button.
- A no-op (already active, same role) returns `False`, writes no audit row and does not bump the session version.
- A user of tenant B is never changed by an admin of tenant A. The id of a foreign user behaves as missing.
- The migration upgrades, downgrades (stops when rows use the new actions) and the new CHECK accepts exactly six action names.
- Gates pass with no relaxed threshold: ruff check, ruff format --check, pyright, `.venv/bin/pytest -m "not integration"`, Docker integration suite, coverage and mutation gates of CONTRIBUTING.md, and `scripts/e2e.sh`.

## Technical Constraints
- Stack: Streamlit page `src/ui/views/users.py`, core `src/core/users/`, store `src/plugins/relational_db/user_store.py`, Alembic revision after head `a8d3f6b21c09`.
- Each service method follows `deactivate_user`: tenant from the context, `_actor()` check, one store call with `actor_id`, one audit row in the same transaction, `_RefusalLog`, no secret in logs.
- Role values come from `VALID_ROLES` in `core.security.rbac` (`valid_role`). The page never sends a role that the select cannot produce, and the service still refuses an invalid one.
- Audit CHECK `ck_admin_action_audit_action` allows `create_user` and `deactivate_user` only. New names: `activate_user`, `promote_user`, `demote_user`, `reset_password` (all 32 characters or fewer). `reset_password` is added now so PR 2 needs no second CHECK change.
- Session version: trigger `trg_users_session_version` fires on `is_active` and `password_hash`. The migration recreates it so it also fires on `role`. The function does not change. No second code path bumps the version.
- Last admin: `trg_users_last_admin` stays the backstop. A change of an admin target takes the ordered admin lock first (`_lock_admins_or_refuse`) like deactivate. Because the actor must be in that locked set and differs from the target, the set holds two rows or more, so the helper itself cannot raise `LastAdminError` for a caller that passes the actor check. The class is the fallback for a trigger refusal: SQLSTATE 23514 with the constraint name `trg_users_last_admin` (and no other 23514) maps to it. The mapping is new in the store.
- Migration: `SET LOCAL lock_timeout = '5s'`. The CHECK is dropped and added again in one step (the table is small and the new set is a superset, so old rows pass). Forced RLS hides rows from the table owner, so the row count in the downgrade uses the `NO FORCE` window (as in `c4a91e7f2b58`), and `FORCE` is applied again on success.
- The actions run in the script body after `require_admin()`, never in widget callbacks.
- No new dependency, no new table.

## Edge Cases
- Activate an already active user: the service returns `False`, writes no audit row, and the page still shows "User activated." (same as a double click on Deactivate today).
- Promote an admin or demote a plain user (same role): `False`, no audit row, no bump.
- Demote one of two admins: allowed. A tenant with one active admin has no other admin to act, so the last admin cannot be demoted by a caller (the trigger is the backstop).
- Two admins demote each other at the same time: the admin lock queues them. The second one is no longer an admin, and gets `PrincipalRequiredError` ("Admin role required.").
- Role change on the own id: `SelfRoleChangeError`. One order in the service and the store: service: tenant and actor, then `valid_role`. Store: tenant, target not found, self, then locks and the actor check. The store does not repeat the role check.
- Foreign or missing id: `UserNotFoundError`.
- Activate is for inactive users. A role change on an inactive user returns `False` (the store updates active rows only): no audit row, no bump. The page offers the role button on active rows only.
- Target is an inactive admin: it is not in the locked active-admin set, so the change takes the plain path and is a no-op for `set_role`.
- Another admin changes the target between the click on a role button and Confirm: the confirm state holds the new role, and the page drops it when the row already has that role.
- Pending confirm state when the list changes (target gone, now inactive, or own row): the stale confirm state does nothing. The state holds the action name and the user id, not a row index.
- A role change of a user who is logged in: the next rerun of that user reads the role from the database (`_session_user`), and the version bump forces a new login.
- Audit insert fails: the whole transaction rolls back, the role does not change.

## Failure Modes
- Service refuses: fixed message per error class (not found, self, last admin, admin required). Unknown error: the existing "Database error. The action may have succeeded..." text.
- Page abandoned (Cancel or another click): nothing changes.
- Must survive a bypassed page: the backend rules (admin principal, tenant scope, self, last admin, valid role) hold in the service and the store.
- The user never sees a stack trace, SQL, raw error text or a hash.
- Downgrade with rows of the new actions: the migration stops and changes nothing.

## Open for the owner
- PR 2 (reset password) stays on issue 315. This PR uses `Refs #315`, not `Closes #315`.
- A role button is offered on active rows only, and the store ignores inactive rows. Say at G1 if inactive rows need it too.
