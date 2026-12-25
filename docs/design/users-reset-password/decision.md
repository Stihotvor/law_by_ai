# Decision: reset password on the Users page

## Overview
Add `reset_password` to the admin Users page. It has a service method, a port method, a store method, one audit row and ended sessions. It needs no migration and no new setting. Revision `845ec83746a4` already allows the audit name `reset_password` and makes the session trigger watch `password_hash`. This is the last PR of the users-page-actions work, so the PR closes the issue.

Recommended option: A, the admin types the password (see the brief). The owner already chose it. The alternatives stay in the brief.

## Goals and Non-Goals
Goals:
- Every row of another user (active or inactive, admin or user) shows "Reset password". The own row shows "you".
- A click opens a confirm form with one "New password" field. Confirm calls the service. Cancel changes nothing.
- A reset writes one `reset_password` audit row with the actor id and ends the sessions of the target.
- The backend refuses: own row, broken password rule, over the limit, foreign or missing id, non-admin caller, no tenant.
- No password and no hash in a log, a message, the audit row or the session state.

Non-goals: a change-own-password flow, a generated password, a reset link, a forced change at next login, a repeat field, new settings, a migration, changes to create, deactivate, activate and set role.

## Technical Plan

```mermaid
flowchart LR
    P[users.py: Reset password, then confirm form] --> SV[UserService.reset_password]
    SV -->|1 actor 2 own row 3 rule 4 throttle| TH[(Redis user:reset:actor)]
    SV -->|5 hash| RP[(UserRepository.reset_password)]
    RP --> ST[user_store.py: one transaction]
    ST --> U[(users.password_hash)]
    ST --> AU[(admin_action_audit: reset_password)]
    U -->|trigger on password_hash| SVER[session_version + 1]
```

1. No migration. Verified in `migrations/versions/845ec83746a4_audit_actions_and_role_session_bump.py`: the CHECK lists six names with `reset_password`, and the trigger is `BEFORE UPDATE OF is_active, password_hash, role` with a `WHEN ... IS DISTINCT FROM` guard. The integration test `test_app_role_may_update_password_hash` proves that `lawbyai_app` may update `password_hash`. If that test fails with SQLSTATE 42501, STOP and ask the owner for a grant migration. Do not add a migration alone.
2. Rules (`src/core/users/rules.py`): add `password_problems(password: str) -> list[str]`. It returns `[PASSWORD_RULE]` or an empty list. `create_input_problems` calls it, so create and reset share one rule. The create output does not change. "Fixed reasons" in this record means the list that `password_problems` returns, which is `[PASSWORD_RULE]`.
3. Errors (`src/core/users/errors.py`): add `SelfPasswordResetError` ("Raised when an admin tries to reset their own password").
4. Ports (`src/core/users/ports.py`):
   - `UserRepository.reset_password(user_id: str, password_hash: str, *, actor_id: str) -> bool`. Docstring check order: `PrincipalRequiredError` with no tenant (before any SQL), `UserNotFoundError` for a missing or foreign id, `SelfPasswordResetError` when `user_id == actor_id`, `PrincipalRequiredError` when the actor is not an active admin. `True` when the hash changed. The target may be inactive or an admin. The audit row holds no secret.
   - `ResetRateLimiter`: a Protocol with the same `hit(actor_id: str) -> bool` shape as `CreateRateLimiter`, documented for reset attempts. `ActorThrottle` fits both.
5. Service (`src/core/users/service.py`):
   - The constructor becomes `UserService(repo: UserRepository, limiter: CreateRateLimiter, reset_limiter: ResetRateLimiter)`. All three are required, with no default, so a caller cannot forget the reset throttle.
   - `reset_password(user_id: str, password: str) -> None` inside `_RefusalLog("reset_password")`, in this order (intended):
     1. `_actor()`: tenant and active admin, else `PrincipalRequiredError`.
     2. Own row: `user_id == actor["id"]` raises `SelfPasswordResetError`.
     3. `password_problems(password)`: a problem raises `UserCreateRefusedError("; ".join(problems))`, so the message is the `PASSWORD_RULE` text. The throttle does not count it.
     4. `reset_limiter.hit(actor["id"])`: `False` raises `UserCreateThrottledError("too many password resets, try again later")`. A `RedisError` propagates (fail closed).
     5. `hash_password(password)`, then `repo.reset_password(user_id, password_hash, actor_id=actor["id"])`.
   - Add `SelfPasswordResetError` to `_REFUSALS`. After the block, `_audit(actor["id"], user_id, "reset_password", changed=changed)`. The audit log line has no role key and no secret.
6. Store (`src/plugins/relational_db/user_store.py`):
   - `UserStoreMixin.reset_password(self: _StoreHost, user_id: str, password_hash: str, *, actor_id: str) -> bool`, in one `with Session(self._engine) as session, session.begin():` block, in this order (intended):
     1. `tenant = _require_tenant()` before any SQL, then `self._ensure_initialized()`.
     2. `_read_target_role(session, user_id, tenant) -> str`: `UserNotFoundError` for a missing or foreign id. RLS hides the foreign row. The role value is not used.
     3. Own row: `user_id == actor_id` raises `SelfPasswordResetError` (repeated here for a caller that skips the service).
     4. `_lock_actor_and_target(session, user_id, actor_id, tenant) -> None` (existing): actor and target `FOR UPDATE` in one statement ordered by id. It raises `PrincipalRequiredError` when the actor is not an active admin. Reason: a reset does not change the admin set, so it needs no ordered admin pass. When the target is an admin, both locked rows are admins and the id order matches the admin pass of deactivate and set role.
     5. `changed = _set_password_hash(session, user_id, tenant, password_hash)`.
     6. When `changed`: `_record_action(session, tenant=tenant, actor_id=actor_id, action="reset_password", target_id=user_id) -> None` (existing).
     7. Return `changed`.
   - New helper `_set_password_hash(session: Session, user_id: str, tenant: str, password_hash: str) -> bool`, shaped like `_set_active`: `update(User).where(User.id == user_id, User.tenant_id == tenant, User.password_hash != password_hash).values(password_hash=password_hash).returning(User.id).execution_options(synchronize_session=False)`. It returns `True` when one row came back. `password_hash` is NOT NULL, so `!=` is enough. No `is_active` filter, so an inactive target is allowed.
   - No new error mapping. The last-admin trigger does not watch `password_hash`.
   - Accepted risk, the same as in PR 1: deactivate and set role on a plain target lock the actor `FOR SHARE` and then the target in two steps. A reset that runs at the same time on the same target by the same admin (two tabs) can meet them in the other order. PostgreSQL then aborts one with SQLSTATE 40P01. It is not mapped. The page shows the database error text and nothing is half written. Two resets on one target cannot deadlock, because each takes both rows in one ordered statement.
7. Page (`src/ui/views/users.py`), see the next section.
8. Exports (`src/core/users/__init__.py`): `SelfPasswordResetError`, `ResetRateLimiter`, `password_problems`.

## Page design
Constants:
- `RESET_KEY_PREFIX = "user:reset:"`. `_service()` builds a second `ActorThrottle(get_redis(), s.user_create_max, s.user_create_window_seconds, RESET_KEY_PREFIX)` and passes it as `reset_limiter`. The limit values are the create values (design gate decision).
- `RESET_CRED_KEY = "users_reset_cred"`: the session key of the "New password" field. One key is enough, because only one pending action exists at a time.
- `CLEAR_RESET_CRED_KEY = "users_clear_reset_cred"`: the clear flag.
- `PENDING_KEY` (existing, value `users_pending_action`) holds `("reset_password", user_id, "")`. It never holds the password.

Row layout (`_COLUMNS` and `_WIDTHS` get a 7th entry together, because `zip(strict=True)` raises otherwise):

| Row | 0 Email | 1 Name | 2 Role | 3 Status | 4 | 5 | 6 |
|---|---|---|---|---|---|---|---|
| Own row (always active) | email | name | role | active | text "you" | empty | empty |
| Active row of another user | email | name | role | active | Deactivate | Make admin or Make user | Reset password |
| Inactive row of another user | email | name | role | inactive | Activate | empty | Reset password |

- `_row` is restructured. Today it returns right after the Activate button, before the pending panel. The new order: own row check first ("you", then return). Then the buttons of the row state (Activate for an inactive row, Deactivate and the role button for an active row), then "Reset password" in column 6 for both states, then the pending panel for both states. So the panel renders under inactive rows too.
- Button key: `reset_password_<id>`. A click calls the existing `_ask(action: str, user_id: str, new_role: str) -> None` as `_ask("reset_password", user_id, "")`.
- Column widths start at `(3, 2, 1, 1, 2, 2, 2)`. They are tuned in the e2e step. The verification is the existing 768 px label check, extended to the "Reset password" button. Do not shorten a label without the owner.

Reset panel:
- `_confirm_panel` sends a `reset_password` action to a new `_reset_panel(user: Mapping[str, Any], user_id: str) -> None`. `user` is the same row mapping that `_row` gets. Deactivate and set role keep the two-button panel.
- Text "Set a new password for <email>." with `st.text`.
- `with st.form(f"reset_password_form_{user_id}", clear_on_submit=True):` holds `password = st.text_input("New password", type="password", key=RESET_CRED_KEY, help=_PASSWORD_HELP)` and two submit buttons: `st.form_submit_button("Confirm", key=f"confirm_reset_password_{user_id}")` and `st.form_submit_button("Cancel", key=f"cancel_reset_password_{user_id}")`. Confirm reads the typed value from the return value `password` of `st.text_input` in the same run.
- The label "New password" keeps the exact-match label "Password" of the create form unique for the browser tests.
- On Confirm or Cancel, the panel first sets `st.session_state[CLEAR_RESET_CRED_KEY] = True`.
- Cancel: pop `PENDING_KEY`, then `st.rerun()`.
- Confirm: run `password_problems(password)` first. On a problem, call `_reject(problems, "reset")`. The pending action stays, so the form opens again with an empty field. No service call and no throttle count. Else pop `PENDING_KEY`. When the pop finds nothing (another rerun dropped it), call `st.rerun()` and call no service. Else call `_run(lambda: _service().reset_password(user_id, password), _RESET_DONE, label="reset", messages=_RESET_MESSAGES)`.

Clear flag:
- `_reset_form_state()` runs at the top of `_create_form`, before any widget of the page. It gets one more step: when `st.session_state.pop(CLEAR_RESET_CRED_KEY, False)` is true, set `st.session_state[RESET_CRED_KEY] = ""`. This is the same pattern as `CLEAR_CRED_KEY`. Streamlit does not allow a change of a widget key after the widget renders in the same run, so the flag acts on the next run.
- `clear_on_submit=True` clears the browser field. The clear flag clears the server-side session state. Both are needed.

Helpers that change:
- `_run(action: Callable[[], object], success: str, *, clears_form: bool = False, label: str = "create", messages: Mapping[type[Exception], str] | None = None) -> None`. It passes `label` and `messages` to `_message`. Existing callers do not change (create, deactivate, activate, set role use the defaults).
- `_message(exc: Exception, label: str = "create", messages: Mapping[type[Exception], str] | None = None) -> str`. Order:
  1. `RedisError` first (with `isinstance`, so subclasses match): log at ERROR "user <label> throttle unavailable: <class name>" ("user reset throttle unavailable: ..." for a reset, unchanged "user create throttle unavailable: ..." for create). Then return `messages.get(RedisError, _LIMIT_DOWN)` (`_LIMIT_DOWN` when `messages` is `None`).
  2. The per-action map `messages`, with `isinstance`.
  3. `_MESSAGES`, with `isinstance`.
  4. The database error text, with the existing ERROR log of the class name.
- `_reject(problems: list[str], label: str) -> None`. Its INFO line becomes "user <label> refused by page check: N problems". The only existing caller is `_create_form`, which passes "create", so its line does not change.
- `_drop_stale_pending`: keep a `reset_password` action when the target exists and is not the own row, active or inactive. The rules for deactivate and set role do not change. A stale action is popped with no rerun and no message, as today. The table then renders without the panel.

Texts:
- `_RESET_DONE`: "Password reset. The user must log in again with the new password."
- `_RESET_MESSAGES`:
  - `UserCreateRefusedError`: "The new password does not meet the rules."
  - `UserCreateThrottledError`: "Too many password resets in a short time. Try again later."
  - `RedisError`: "Password reset unavailable. Try again later."
- Add to `_MESSAGES`: `SelfPasswordResetError`: "You cannot reset your own password here." `UserNotFoundError`, `PrincipalRequiredError` and the database error keep their shared texts.

## Alternatives Considered
- B. A password made by the system and shown once. It shows a secret on the page and the owner chose a typed password. Not chosen.
- C. A reset link by email. It needs mail delivery, a token table and a migration. Not chosen.
- D. A temporary password with a forced change. It needs a migration and the change-own-password flow. Not chosen.
- Throttle on the create prefix. The owner asked for an own prefix. Not chosen.
- New settings `USER_RESET_MAX` and `USER_RESET_WINDOW_SECONDS`. More scope and more code. The design gate chose the create values. Not chosen.
- Throttle before the password rule, as in create. A typo would use quota for no work. Not chosen.
- Own row only in the store. The service would count the throttle and run bcrypt before the refusal. Not chosen.
- Separate locks (`_lock_actor` then `_lock_target`). Two admins who reset each other could deadlock. Not chosen.
- A bare password field with `clear_on_submit` only. The server-side session state keeps the value. Not chosen.
- Subclasses of the create errors for the reset texts. The page would then depend on the dict order for a subclass. Not chosen: the per-action text map is simpler.

## Detailed Implementation
Source files:
- `src/core/users/rules.py`: `password_problems`, used by `create_input_problems`. Reason: one password rule for create and reset.
- `src/core/users/errors.py`: `SelfPasswordResetError`. Reason: a fixed refusal for the own row, as for deactivate and set role.
- `src/core/users/ports.py`: `UserRepository.reset_password` and `ResetRateLimiter`. Reason: the service depends on ports only.
- `src/core/users/service.py`: the required `reset_limiter`, `reset_password` and the refusal entry. Reason: the check order, the hash and the audit log belong in the service.
- `src/core/users/__init__.py`: three exports. Reason: the page and the tests import from the package.
- `src/plugins/relational_db/user_store.py`: `reset_password` and `_set_password_hash`. Reason: one transaction for the update and the audit row.
- `src/ui/views/users.py`: the page design above. Reason: the button, the confirm form, the clear flag, the texts and the stale-action rule.
- Not changed: `src/config/settings.py` and `docker/.env.example` (no new setting).

Callers of `UserService(` (from a grep of `src/` and `tests/`, 8 calls in 6 files). The service commit (commit 2) updates every one, so each commit passes the Docker suite:

| File | Calls | Line | Reset limiter |
|---|---|---|---|
| `src/ui/views/users.py` | 1 | 77 (`_service()`) | second `ActorThrottle` with `RESET_KEY_PREFIX` |
| `tests/unit/core/users/conftest.py` | 1 | 32 | separate `FakeLimiter()`, also exposed as its own fixture, so the reset tests read its `hits` and set `allow` |
| `tests/unit/core/users/test_service.py` | 1 | 92 | separate `FakeLimiter()`; for the order check, `FakeLimiter(log=repo.calls)` |
| `tests/integration/test_user_role_login.py` | 1 | 50 | `FakeLimiter()` |
| `tests/integration/test_user_service.py` | 3 | 94, 101, 342 | `FakeLimiter()` at each |
| `tests/integration/test_user_store_activate.py` | 1 | 144 | `FakeLimiter()` |

- The `_OpenLimiter` helpers in the integration files stay as they are and keep the create argument. The reset argument uses the one shared fake, `FakeLimiter` in `tests/fakes/users.py` (`allow` is `True` by default), so no file adds a second open limiter class. The integration files import it as `from fakes.users import FakeLimiter`, the same way that the unit tests import it. If that import fails in the integration run, pass a second `_OpenLimiter()` instead. The reset-limit test in `tests/integration/test_user_service.py` is the only integration test that passes a real `ActorThrottle` with `user:reset:`.
- `tests/unit/ui/test_users_page.py` does not construct `UserService`. Its `FakeService.__call__(repo, limiter)` is patched in for the class. It gets a third parameter `reset_limiter: object`, appended to a new list field `reset_limiters`, in the same commit, because the page then calls the class with three arguments.

Classes that implement `UserRepository` (commit 2 adds the port method, so pyright checks every one):
- `PostgreSQLStore` gets `reset_password` in commit 1.
- `FakeRepo` in `tests/fakes/users.py` gets `reset_password` in commit 2.
- `_DeactivatesActorBeforeWrite` in `tests/integration/test_user_service.py` (lines 302 to 333) wraps the store and is passed to `UserService` at line 342. Commit 2 adds a pass-through `reset_password(self, user_id: str, password_hash: str, *, actor_id: str) -> bool` that returns `self._store.reset_password(user_id, password_hash, actor_id=actor_id)`.
- Run `grep -rn "def deactivate_user" tests src` in commit 2 and add the same pass-through or fake method to every other class that it finds.

Test files and cases:
- `tests/fakes/users.py`:
  - `FakeRepo.reset_password(user_id, password_hash, *, actor_id) -> bool` with a `reset_result: bool | Exception` switch, recorded in `calls` and, on success, in `writes`.
  - `FakeLimiter` is unchanged. Its API: `hits: list[str]`, `allow: bool | Exception`, and an optional `log: Calls` argument that appends `("hit", {"actor_id": ...})`. The service tests pass `FakeLimiter(log=repo.calls)`, so the hits and the repository calls land in one list in call order.
- `tests/unit/core/users/test_rules.py`: `password_problems` at the boundaries (`MIN_PASSWORD_CHARS - 1`, `MIN_PASSWORD_CHARS`, `MAX_PASSWORD_BYTES` bytes, one byte more with a multi-byte character). `create_input_problems` output stays the same.
- `tests/unit/core/users/test_service.py`:
  - Order: the own row runs no `hit`, no hash and no store call. A broken rule runs no `hit` and no store call. A refused `hit` runs no store call. A `RedisError` from `hit` propagates and runs no store call.
  - Only the reset limiter is hit on a reset. The create limiter is hit only on a create.
  - The store gets a bcrypt hash that `check_password` accepts for the password, never the plain password.
  - A reset of another admin calls the store with the actor id and returns no value.
  - No tenant and a non-admin principal give `PrincipalRequiredError`. Store errors (not found, own row) propagate.
  - `test_reset_logs_no_secret`: `caplog.set_level(logging.DEBUG)` for all loggers. Run every path (success, own row, rule, throttle, Redis error, not found). For each record, neither the password nor the hash that the fake store got appears in `record.getMessage()` or in any value of `record.__dict__` (the `extra` fields). A refusal logs the class name at WARNING. The audit line has `action=reset_password` and `changed`.
- `tests/unit/plugins/test_postgres_reset_password_port.py` (new, modeled on `test_postgres_deactivate_port.py` with its scripted fake session):
  - Check order, in the order the store checks: no tenant (no SQL), not found, own row, actor refused by the lock.
  - Lock shape: one `FOR UPDATE` statement over the actor and the target, ordered by id. The update has the `password_hash` distinct condition and no `is_active` condition.
  - An audit insert that fails rolls the transaction back and the error propagates. No commit runs.
  - A `False` update writes no audit row.
- `tests/unit/ui/test_users_page.py`:
  - Commit 2: `FakeService.__call__` takes `reset_limiter`. `test_service_gets_two_throttles` checks the two prefixes (`user:create:` and `user:reset:`) and that both throttles get the create limit values. This test lives in commit 2 only.
  - Commit 3, row layout: the table above, for the own row, an active row and an inactive row.
  - Commit 3, confirm form: a click opens it. `test_reset_form_opens_on_inactive_row` checks the form under an inactive row. Cancel calls nothing and drops the pending action. Confirm with a valid password calls `reset_password` once with the id from the pending action.
  - Commit 3, session state: after a successful submit, a rule refusal, a throttle refusal and a not-found refusal, `RESET_CRED_KEY` equals "" and no value of `AppTest.session_state` equals the password.
  - Commit 3, `test_rule_refusal_keeps_form_open` (unit, AppTest): a broken rule shows the fixed reasons, calls nothing (so no throttle count), and the next run still shows the "New password" field with the value "".
  - Commit 3, messages: each error maps to its text (own row, throttle, rule refusal, Redis down, not found, admin required, unknown error). A `RedisError` subclass (`redis.exceptions.ConnectionError`) takes the `RedisError` branch first: the reset text on a reset, the create text on a create. The per-action map wins over `_MESSAGES` for the same class. The Redis log line names the action. No text holds the password or the hash.
  - Commit 3, stale pending: a reset on an inactive target stays. A reset on a gone target or the own row is dropped. The existing deactivate and set role cases stay unchanged and still pass.
  - Commit 3: existing tests that count columns or buttons per row change for the 7th column.
- `tests/integration/test_user_store_reset_password.py` (new, next to `tests/integration/test_user_store_activate.py`):
  - A reset on an active user, on an inactive user and on another admin returns `True`, writes one `reset_password` audit row with the actor id, and raises the session version by exactly one. The inactive target stays inactive. The admin target keeps the admin role.
  - The same hash string twice returns `False` on the second call, with no audit row and no bump.
  - Own row, missing id, actor not an active admin, no tenant.
  - Tenant leak: an admin of tenant A sends the id of a tenant B user. The result is `UserNotFoundError`. The hash, the session version and the audit rows of tenant B do not change, and tenant A has no new audit row.
  - Audit: the row holds tenant, actor, action and target only, and no column value equals the password or the hash.
  - `test_app_role_may_update_password_hash`: the update runs as `lawbyai_app`. A failure with SQLSTATE 42501 means STOP and ask the owner.
- `tests/integration/test_user_service.py` (service with the real store):
  - A real `ActorThrottle` on the test Redis refuses the call above the create limit with the key prefix `user:reset:`, and leaves the `user:create:` key unchanged.
  - `test_reset_then_login`: after a reset, `_login(email, old password)` fails and `_login(email, new password)` passes.
  - `test_reset_ends_old_cookie`: `_login(email, SEED_PLAIN)` mints the cookie with the old session version in `FakeCookie.jar`. After the reset, `_reload()` reruns the page with that cookie and shows no "hello" line (the login check refuses the old session version).
- `tests/e2e/test_users_page.py`: one case. The admin resets the password of a made user with Confirm, sees the success text, and the "New password" field is empty. Then the user logs in with the new password, and a login with the old password fails. The 768 px label check covers the "Reset password" button. `scripts/e2e.sh` does not change.

Delivery: the PR closes the issue. Size M. Each commit builds and passes the fast tests, pyright and the whole Docker integration suite alone (`docker compose --profile test -f docker/docker-compose.yml run --rm test`, after `build test`). If Docker cannot run in the session, the CI `integration-test` job is the check.
1. Store: `SelfPasswordResetError`, `password_problems` (with `tests/unit/core/users/test_rules.py`), `reset_password` and `_set_password_hash` in the store, the port conformance test and the store integration tests (tenant leak included). No port or service change yet, so no caller breaks.
2. Service: the port method, `ResetRateLimiter`, the required third constructor argument, `reset_password` in the service, the second throttle in `_service()`, the 8 callers in the table, the third parameter of the page `FakeService`, every `UserRepository` class, the fakes, the service unit tests, `test_service_gets_two_throttles` and the service integration tests (throttle and login). The port method and the store method exist together, so pyright passes.
3. Page: `_row` restructure, button, confirm form, clear flag, texts, stale-action rule, page unit tests and the browser test. Widths are tuned here.
