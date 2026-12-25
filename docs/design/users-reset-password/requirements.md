# Requirements: reset password on the Users page

A user who forgets the password cannot log in. Today an admin cannot help on the Users page. The only fix is a database edit. This task adds a reset: the admin types a new password for another user of the same tenant. It is the second and last PR of the users-page-actions work. The first PR added activate, set role, the audit name `reset_password` and the session trigger on `password_hash`.

Terms used in this record:
- Actor: the admin who is logged in and acts on the page.
- Target: the user whose password the actor resets.
- Own row: the row of the actor in the user list.
- Session version: the `users.session_version` column. A cookie signed with an old value stops working. The trigger `trg_users_session_version` adds one when `is_active`, `password_hash` or `role` changes.
- Throttle: the per-actor attempt counter in Redis (`ActorThrottle`). One key per actor: `<prefix><actor id>`.
- Reset field key: the session-state key of the "New password" field on the page.

## Business Goals
- Who gains: an admin of one tenant, and the user who is locked out. The admin sets a new password from the page. The audit table records the reset. The old sessions of the target end.
- Decided by the owner (issue comment, 2026-12-11): the admin types the new password. The rules are the same as for create (`src/core/users/rules.py`). The reset has its own throttle key prefix. An admin does not reset the own password on this page.
- Decided at the design gate (2026-12-12): the reset throttle uses the create limit settings (`USER_CREATE_MAX`, `USER_CREATE_WINDOW_SECONDS`) with its own prefix. No new settings.

## Scope
- Service method `UserService.reset_password(user_id, password) -> None`.
- Store method `reset_password(user_id, password_hash, *, actor_id) -> bool`: one password update and one `reset_password` audit row in one transaction.
- A second `ActorThrottle` for resets, with the prefix `user:reset:` and the create limit values.
- A "Reset password" button on each row of another user (active or inactive), and a confirm form that holds the new password field.
- Unit, integration (tenant leak and login included) and browser tests.

## Non-goals
- A change-own-password flow, and a reset of the own password.
- A password the system makes, a reset link by email, or a "must change at next login" flag.
- A second "repeat password" field (create has none).
- New settings for the reset limit.
- A new migration, a new audit column, or a change to the audit CHECK or the session trigger. Revision `845ec83746a4` already covers both.
- Any change to create, deactivate, activate or set role, except the shared page helpers named in the decision.

## Intent (before)

```mermaid
flowchart LR
    U[User forgot password] --> L[Login fails]
    L --> A[Admin opens the Users page]
    A --> N[No reset action. Fix in the database]
```

## Intent (after)

```mermaid
flowchart LR
    R[Row of another user, active or inactive] --> B[Reset password]
    B --> F[Confirm form: New password, Confirm, Cancel]
    F -->|Confirm| S[(Service: actor, own row, rule, throttle, hash)]
    S --> ST[(Store: tenant, not found, own row, lock actor, update hash, audit row)]
    ST --> T[Trigger: session version + 1]
    O[Own row] --> Y[Text: you. No reset]
```

## Acceptance Rules
1. An admin resets the password of another user of the same tenant. The method returns no value. Exactly one `reset_password` audit row exists, with the actor id and the target id.
2. After a reset, a login with the old password fails and a login with the new password works.
3. After a reset, the session version of the target rises by exactly one. A cookie signed before the reset no longer opens a page.
4. The new password follows the create rule: at least `MIN_PASSWORD_CHARS` characters and at most `MAX_PASSWORD_BYTES` bytes. One rule function serves create and reset.
5. A reset on an inactive target is allowed and audited. The target stays inactive.
6. A reset on another admin of the same tenant is allowed and audited with the actor id. The target keeps the admin role.
7. A reset on the own id is refused in the service and in the store. The page shows no reset button on the own row.
8. A reset on a missing id or on the id of another tenant raises `UserNotFoundError`. Nothing changes in either tenant.
9. A caller with no tenant, or a caller who is not an active admin, gets `PrincipalRequiredError`. Nothing changes.
10. The service checks in this order: actor, own row, password rule, throttle, then the hash and the store call. The store checks in this order: tenant, target not found, own row, actor lock. A refusal at one step runs none of the later steps. This order is intended.
11. The throttle key is `user:reset:<actor id>`. Its limit and window are the values of `USER_CREATE_MAX` and `USER_CREATE_WINDOW_SECONDS`. The create counter (`user:create:<actor id>`) does not change on a reset, and the reset counter does not change on a create.
12. A password that breaks the rule does not count on the throttle, on the page or in the service.
13. Over the limit, the service raises `UserCreateThrottledError` and calls no store method. When Redis is down, no password changes (fail closed).
14. The new password and its hash never appear in a log line, an error message, a flash message or the audit row.
15. The "New password" field has a fixed session key and sits in `st.form(clear_on_submit=True)`. A clear flag sets the key to "" on the next run, before any widget renders. Unit tests check that the key equals "" and that no session-state value equals the password after a successful submit, and after each refusal: a rule refusal, a throttle refusal and a not-found refusal.
16. The confirm step: a click on "Reset password" opens the form. Only "Confirm" in that form calls the service. "Cancel" changes nothing.
17. Each known error shows a fixed text. A reset-specific text replaces the create text for the throttle, the rule refusal and a Redis failure. The Redis log line names the action.
18. Gates pass with no relaxed threshold: ruff check, ruff format --check, pyright, `.venv/bin/pytest -m "not integration"`, the Docker integration suite (at each commit), the coverage and mutation gates of CONTRIBUTING.md, and `scripts/e2e.sh`.

## Security
- Logging: the service logs the actor id, the target id, the action and the `changed` flag. A refusal logs the class name only. No log line holds the password, the hash or the error text.
- Display: the page never shows the password or the hash. The success text does not repeat the password.
- Session state: the reset field key is set to "" on the run after every submit, by a clear flag, before the widget renders. The form also clears in the browser on submit. The pending action holds the action name and the user id only.
- Throttle: per actor, own prefix, counted after the rule and before the hash, so a flood of resets cannot burn bcrypt time. Fail closed on a Redis error.
- Own row: refused, so an admin cannot change the own password without the old password through this page.
- Other admin: an admin may reset another admin of the same tenant. The audit row names the actor, so the action is traceable. The target loses the old sessions, as any target does.
- Inactive target: allowed. The account stays inactive, so the new password works only after an activation.
- Tenant isolation: the tenant comes from the login context, never from the form. RLS on `users` and the `tenant_id` filter in each query both scope the update. A foreign id behaves as a missing id.
- Session end: the trigger bumps the session version in the same transaction as the update. No second code path does it.
- Audit: the row holds the tenant, the actor, the action and the target only. The table has no column for a secret.

## Success Metrics
- Rules 1 to 3 pass in a Docker integration test and in one browser test.
- The tenant leak test passes: an admin of tenant A who sends the id of a tenant B user gets `UserNotFoundError`. The hash, the session version and the audit rows of tenant B do not change.
- A log capture test over every service path finds no password and no hash.
- The session-state tests of rule 15 pass for success and for the three refusals.

## Technical Constraints
- Stack: page `src/ui/views/users.py`, core `src/core/users/`, store `src/plugins/relational_db/user_store.py`.
- The service follows the existing method shape: `_RefusalLog`, `_actor()`, checks, one store call with `actor_id`, `_audit`.
- The hash is made in the service with `hash_password` (bcrypt), as for create. The store gets the hash only.
- The store reuses the PR 1 helpers `_require_tenant`, `_read_target_role`, `_lock_actor_and_target` and `_record_action`.
- The audit CHECK `ck_admin_action_audit_action` already allows `reset_password`. The session trigger already watches `password_hash`. Both are in revision `845ec83746a4`.
- The action runs in the script body after `require_admin()`, never in a widget callback.
- No new dependency, no new table, no new setting.

## Edge Cases
- The new password equals the old one: bcrypt makes a new salt, so the hash differs. The reset counts as a change, writes an audit row and ends the sessions.
- The store gets the same hash string that the row already holds (only possible outside the service): it returns `False`, writes no audit row and does not bump the session version.
- The target is deactivated or activated by another admin between the click and Confirm: the reset still runs on the current row.
- The target is gone from the list between the click and Confirm: the stale pending action is dropped and nothing runs.
- The password breaks a rule: the page shows the fixed reasons, keeps the form open with an empty field, and calls no service method. The throttle does not count it.
- Two admins reset each other at the same time: the store locks both rows in one statement in id order, so the second waits for the first. Two resets on one target cannot deadlock.
- A reset runs at the same time as a deactivate or a role change on the same target by the same admin (two browser tabs): deactivate and set role lock the actor `FOR SHARE` and then the target in two steps, so PostgreSQL can abort one with a deadlock error (SQLSTATE 40P01). The page shows the database error text. Nothing is half written. This is an accepted risk, the same as in PR 1.
- The audit insert fails: the whole transaction rolls back. The password does not change.
- The actor loses the admin role between the page render and Confirm: the store lock refuses with `PrincipalRequiredError`.

## Failure Modes
- A known refusal shows its fixed text. An unknown error shows the existing "Database error. The action may have succeeded..." text.
- A bypassed page: the backend rules (admin principal, tenant scope, own row, password rule, throttle) hold in the service. The store repeats the tenant, own row and actor checks.
- The user never sees a stack trace, SQL, raw error text, the password or a hash.

## Open for the owner
- The own-row refusal uses a new error class, `SelfPasswordResetError`. It applies the owner default (refuse the own row). The contract rows of the issue do not list the class, so the issue text gets one line for it.
