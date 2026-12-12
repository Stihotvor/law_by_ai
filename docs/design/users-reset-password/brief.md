# Brief: reset password on the Users page

Size: M. One design is enough, so this record has no divergence paths.

## Overview
An admin sets a new password for another user of the same tenant on the Users page. The service checks the actor, refuses the own row, applies the create password rule, counts the attempt on a reset throttle and hashes the password. The store updates the hash and writes one `reset_password` audit row in one transaction. The existing trigger ends the old sessions of the target.

## Analysis
Facts from the code (2026-12-12):
- `UserService` (`src/core/users/service.py`) has `create_user`, `deactivate_user`, `activate_user`, `set_role` and `list_users`. Each method runs `_actor()` inside `_RefusalLog` and logs an audit line with `_audit`. `create_user` hashes with `hash_password` and counts the throttle before the input rules.
- The create throttle is `ActorThrottle` (`src/core/security/actor_throttle.py`): a fixed window counter in Redis, key `<prefix><actor id>`. The page builds it with the prefix `user:create:` and the settings `USER_CREATE_MAX` (10) and `USER_CREATE_WINDOW_SECONDS` (3600). It keys on the actor id only, never on an email or a hash.
- The password rule is inside `create_input_problems` (`src/core/users/rules.py`). No function checks the password alone.
- The store (`src/plugins/relational_db/user_store.py`) has the helpers `_require_tenant`, `_read_target_role`, `_lock_actor`, `_lock_target`, `_lock_admins_or_refuse`, `_lock_actor_and_target`, `_set_active` and `_record_action`. Deactivate and set role on a plain target lock the actor `FOR SHARE` and then the target, in two steps.
- Revision `845ec83746a4` allows `reset_password` in `ck_admin_action_audit_action`. The trigger `trg_users_session_version` fires `BEFORE UPDATE OF is_active, password_hash, role` when one of them is distinct. So no migration is needed.
- The RLS hardening revision gave `lawbyai_app` table DML on `users`. The integration test of the reset is the guard for the `password_hash` update grant.
- The page (`src/ui/views/users.py`) keeps one pending action `(action, user_id, new_role)` under `PENDING_KEY`. It drops a pending action when the target is inactive. A reset must survive on an inactive target.
- The create form blanks its password key with a clear flag (`CLEAR_CRED_KEY`, handled in `_reset_form_state` before the widgets render). `clear_on_submit=True` alone clears the browser field but not the server-side session state.
- The browser test fills the create form by the label "Password" with an exact match. The reset field needs another label.

## Goals vs Non-Goals
Goals:
- A reset for active and inactive users of the same tenant, other admins included, with one audit row and ended sessions.
- The same password rule as create, from one function.
- A reset throttle with its own key prefix and the create limit values.
- No password or hash in a log, a message, the audit row or the session state.

Non-goals:
- A change-own-password flow, a generated password, a reset link by email, a "must change at next login" flag, a repeat field, new settings, a migration.

## Alternatives

### A. Admin types the password (chosen by the owner)
- Mechanism: a confirm form with one password field. The service checks, throttles and hashes. The store updates the hash and audits in one transaction. The trigger bumps the session version.
- Trade-off: the admin knows the new password and must give it to the user by a safe channel. A typo needs a second reset.
- When it fails: the admin sends the password over an unsafe channel. The admin mistypes and the user cannot log in until a second reset.

### B. The system makes a one-time password
- Mechanism: the service makes a random password with `secrets.token_urlsafe`, hashes it and shows it once on the page.
- Trade-off: no typo and always strong. But the page shows a secret, which breaks the rule "never shown", and the value sits in the session state for one render.
- When it fails: screen sharing or a shoulder view. A rerun before the admin copies it loses the password.

### C. Reset link by email
- Mechanism: a token table with expiry. An email with a link lets the user set the password.
- Trade-off: the admin never knows the password. But it needs mail delivery, a token table, a migration and a public page.
- When it fails: a self-hosted install has no mail server. A leaked link gives the account to the reader until it expires.

### D. Temporary password with a forced change
- Mechanism: alternative A plus a `must_change_password` column. The login sends the user to a change form first.
- Trade-off: the admin knows the password for a short time only. But it needs a migration and the change-own-password flow, which is out of scope.
- When it fails: the change flow has a gap and the user keeps the temporary password.

## Key Decisions
1. Throttle: a second `ActorThrottle` with the prefix `user:reset:`, keyed on the actor id, with the create limit values (`USER_CREATE_MAX`, `USER_CREATE_WINDOW_SECONDS`). No new settings. A `ResetRateLimiter` port and a required third constructor argument keep the two counters apart in the code. Reason: the owner asked for an own prefix, and the design gate chose less scope over own limit values.
2. Check order, intended: service: actor, own row, password rule, throttle, hash, store. Store: tenant, target not found, own row, actor lock. Reason: a refused own row and a broken rule cost nothing, so they do not use the quota. The throttle comes before bcrypt, so it bounds the hash cost. Create counts before the rules. The reset differs because a reset with a bad password does no work and reveals nothing.
3. Own row: a new `SelfPasswordResetError`, raised in the service before the throttle and again in the store after the not-found check. Reason: the same pattern as `SelfDeactivationError` and `SelfRoleChangeError`, inside the owner default. The early service check skips the throttle and bcrypt.
4. Store: `_lock_actor_and_target` (one statement in id order), then an update of `password_hash` where it differs, then the audit row only when a row changed. Another admin is a valid target. No migration. Reason: a reset does not change the admin set, so no last-admin lock. One ordered lock statement avoids a deadlock between two resets.
5. Page: a 7th column with a "Reset password" button on every row of another user. The confirm panel is `st.form(clear_on_submit=True)` with a "New password" field on a fixed key, and a clear flag blanks that key on the next run before any widget renders. Reason: the password never stays in the server-side session state between reruns, and the pending state holds only the action and the id.
