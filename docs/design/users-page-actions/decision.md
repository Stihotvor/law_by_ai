# Decision: users page actions (activate and set role)

## Overview
Add `activate_user` and `set_role` to the admin Users page. Each has a service method, a port method, a store method, one audit row and an ended session. One migration widens the audit CHECK and makes the session trigger watch `role`. Reset password is PR 2 of the same issue.

Recommended option: A, one focused method per action (see the brief). It gives up some code volume and port surface. The alternatives stay below so the owner can override at G1.

## Goals and Non-Goals
Goals:
- An inactive row shows Activate. An active row of another user shows Deactivate and a role button ("Make admin" or "Make user") with a Confirm step.
- A role change writes `promote_user` or `demote_user`. Activate writes `activate_user`. A no-op writes nothing and does not bump the session version.
- A role change and an activation end old sessions of the target.
- The backend refuses: own role change, last-admin demotion, foreign or missing id, invalid role, non-admin caller.

Non-goals: reset password, `ck_users_role`, own password flow, new audit columns, changes to create and deactivate.

## Technical Plan

```mermaid
flowchart LR
    P[users.py page] --> SV[UserService.activate_user / set_role]
    SV -->|actor check, role rule| RP[(UserRepository port)]
    RP --> ST[user_store.py: one transaction]
    ST --> U[(users)]
    ST --> AU[(admin_action_audit)]
    U -->|trigger on is_active, password_hash, role| SVER[session_version + 1]
    U -->|trigger| LA[last admin check, SQLSTATE 23514]
```

1. Migration (new revision after `a8d3f6b21c09`, one file, frozen literals): `SET LOCAL lock_timeout = '5s'`. Drop `ck_admin_action_audit_action` and add it again with the six names (`create_user`, `deactivate_user`, `activate_user`, `promote_user`, `demote_user`, `reset_password`). The new set is a superset, so old rows pass, and a plain add is enough (the table is small). Drop `trg_users_session_version` and create it again as `BEFORE UPDATE OF is_active, password_hash, role ... WHEN (OLD.is_active IS DISTINCT FROM NEW.is_active OR OLD.password_hash IS DISTINCT FROM NEW.password_hash OR OLD.role IS DISTINCT FROM NEW.role)`. The function `users_bump_session_version` does not change. Lock order in both directions: `users` first (trigger), then `admin_action_audit` (CHECK), as the app does. Downgrade: `lock_timeout`, drop the new trigger and restore the old one (users first), then `NO FORCE` on the audit table, count rows where `action NOT IN ('create_user','deactivate_user')`, raise if any (DDL is transactional, so the `NO FORCE` rolls back), restore the two-name CHECK, then `FORCE` again.
2. `src/core/users/errors.py`: add `SelfRoleChangeError`.
3. `src/core/users/ports.py`: add `activate_user(user_id, *, actor_id) -> bool` and `set_role(user_id, role, *, actor_id) -> bool`, each with its check order in the docstring.
4. `src/core/users/service.py`: `activate_user(user_id) -> bool` and `set_role(user_id, role) -> bool` follow `deactivate_user`. Order in `set_role`: `_actor()` (tenant and admin), then `valid_role` (else `UserCreateRefusedError`, same class as create), then the store call. The store owns the target, self and last-admin checks. Add `SelfRoleChangeError` to `_REFUSALS`. The INFO audit log keeps `changed` and adds `role=<new role>` for `set_role`, so a promotion and a demotion can be told apart.
5. `src/plugins/relational_db/user_store.py`:
   - `activate_user`: tenant, read target (not found), lock the actor and the target rows together in ONE statement (`SELECT id, role, is_active ... WHERE tenant_id AND id IN (actor, target) ORDER BY id FOR UPDATE`; reason: two admins activating each other deadlocked with two separate locks; id order matches the ordered admin pass), refuse unless the actor row is an active admin, set `is_active` true where false (generalise `_set_inactive` to `_set_active(session, user_id, tenant, active)`), audit `activate_user` only when a row changed.
   - `set_role`: tenant, read target role (not found), self (`SelfRoleChangeError`). Lock path by the role read: target role `admin` takes `_lock_admins_or_refuse` (ordered admin pass, includes the actor); any other target takes `_lock_actor` then `_lock_target`. Since a plain-path target is never an admin (for a fresh role read), no lock cycle with a concurrent admin pass exists. Then `UPDATE users SET role = :new WHERE id AND tenant_id AND is_active AND role <> :new RETURNING id`. Audit `promote_user` when `:new` is `admin`, else `demote_user`, only when a row changed. An inactive target or an equal role returns `False`.
   - New error mapping: wrap only the role `UPDATE`. An `IntegrityError` with SQLSTATE 23514 and constraint name `trg_users_last_admin` raises `LastAdminError`. Any other error is re-raised unmapped. This is defence in depth: the actor lock keeps one admin in the set, so the trigger should never refuse. Accepted risk: with a stale role read the trigger's own lock pass can deadlock (SQLSTATE 40P01), which is not mapped.
   - The helper text "The last active admin cannot be deactivated." becomes action neutral ("cannot be changed"). No message parameter.
6. Page `src/ui/views/users.py`:
   - `_COLUMNS` and `_WIDTHS` get one more entry together (`zip(strict=True)` raises otherwise).
   - Inactive row: Activate button, key `activate_<id>`, no confirm. Active other row: Deactivate (`deactivate_<id>`) and the role button (`setrole_<id>_<new_role>`, label "Make admin" or "Make user"). Own row: the text "you".
   - The pending state key becomes `PENDING_KEY` (value `users_pending_action`). It holds `(action, user_id, new_role)` with `new_role` empty for deactivate. The confirm panel text: "Deactivate <email>?", "Make <email> an admin?" or "Make <email> a user?" (shown with `st.text`). Confirm sends the stored role, never one recomputed from the row. Confirm and Cancel keys are `confirm_<action>_<id>` and `cancel_<action>_<id>`.
   - The stale drop in `_user_table` also drops a pending role change whose target is gone, inactive, own, or already has `new_role`.
   - `_MESSAGES`: `SelfRoleChangeError` gives "You cannot change your own role." The last-admin text becomes "Cannot remove the last admin." Only the page tests that pin the old text, the old key name and the str value of the state change (see below).
7. No service or page change for create and deactivate except the shared pending key and the neutral text.

## Alternatives Considered
- B. One `update_user(**changes)`. Wide input and untested field combinations. Not chosen.
- C. Store bump instead of a trigger change. Second code path. The owner chose the trigger.
- D. One audit name `change_role` plus a column. Larger migration, changes the audit shape. Not chosen.
- Confirm step also for Activate: more clicks for a reversible action. Not chosen. Say so at G1 if you want it.

## Detailed Implementation
- `migrations/versions/<new>_audit_actions_and_role_session_bump.py` (new): plan item 1.
- `src/core/users/errors.py`, `ports.py`, `service.py`, `__init__.py`: new error, two port methods, two service methods, exports.
- `src/plugins/relational_db/user_store.py`: two store methods, `_set_active`, the 23514 mapping, neutral helper text.
- `src/ui/views/users.py`: plan item 6.
- `tests/fakes/users.py`: `FakeRepo` gets the two methods, with a switch to refuse a call. The page `FakeService` lives in `tests/unit/ui/test_users_page.py` and changes with the page task.
- `tests/unit/core/users/`: service tests (check order, refusal log, role in the audit log, invalid role, self role) and port conformance for the new methods.
- `tests/unit/plugins/`: store port conformance (as `test_postgres_deactivate_port.py`) and a unit test of the 23514 mapping with a fake `IntegrityError` (right constraint maps, other constraint re-raises).
- `tests/unit/ui/test_users_page.py`: updates to existing tests (the last-admin text, the pending key name, the str value of the state, the two-click helper) and new cases (buttons per row state, Activate, role confirm with the stored role, stale and role-already-equal drop, own row, messages).
- `tests/integration/`: migration test (upgrade: six CHECK names exactly, trigger definition lists `role`; downgrade: old trigger and two names restored, refused with new rows, `relforcerowsecurity` still true after a refused downgrade; `is_active` update with an unchanged role bumps exactly once), store tests (activate, promote, demote, no-op, inactive target, inactive admin target, self, foreign tenant leak, audit names, `session_version` +1 on a real role change and +0 on a no-op), service tests with the real store, and a login test (new role works, old cookie fails, activated user logs in).
- `tests/e2e/test_users_page.py`: one case for Activate and one for a role change with Confirm. `scripts/e2e.sh` is unchanged.
- Delivery: this PR uses `Refs #315`. PR 2 adds `reset_password`.

## Follow-up: race tests, one log name, limit and deadlock decisions

- **Race tests.** `tests/integration/test_user_action_races.py` runs two threads with their own connections, 20 runs per case. Two admins who demote each other give one success and one `PrincipalRequiredError` ("Admin role required."). A role change against a deactivation gives no error, and no call takes 5 seconds. The cases cover a target id before and after the ids of the acting admins.
- **One log action name.** The log of a role change uses `promote_user` or `demote_user`, as the audit row does. `core.users.rules.role_action` is the one place that maps a role to the name. A refusal uses the same name. Only an unknown role logs `set_role`, because no audit name exists for it.
- **Rate limit for activate and set role: no change.** Every admin action now needs the step-up password, and the step-up has its own attempt limit (design record `admin-step-up`). The audit trail covers the rest.
- **Deadlock message: no change.** The lock order fix in `admin-step-up` removed the known deadlock. A retry or a mapped message waits until a log shows a new one.
- Correction to plan item 5: `deactivate_user` and `set_role` on a user with role `user` no longer lock the actor and then the target. They lock both rows in id order.
