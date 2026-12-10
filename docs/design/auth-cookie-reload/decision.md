# Decision: auth cookie survives a reload

## Overview
The browser never stores the auth cookie, so a reload logs the user out. The cause is a cookie component call followed by `st.rerun()` in the same run. The decision: defer each cookie operation to the next run, which the browser renders fully.

## Goals and Non-Goals
Goals:
- The cookie write after login reaches the browser, so a reload keeps the user signed in.
- The cookie delete after logout reaches the browser, also for a login and a logout in one session.
- No run calls a cookie component and then `st.rerun()`.
- All ADR-0013 rules stay unchanged.

Non-Goals:
- No library upgrade or fork, and no server-side or `HttpOnly` cookie.
- No revoke retry when the database refuses the logout bump (residual risk, see the brief).

## Technical Plan
- New session key `auth_cookie_pending` with the values `"set"` or `"delete"`. One operation at a time. A later value replaces an earlier one.
- Helper `_run_pending_cookie_op(cookie, allowed) -> str | None`: it pops the key, runs the cookie call when the popped value equals `allowed`, logs `_log.debug("auth_cookie_op op=%s", op)` (the operation only, never the email or the token), and returns the popped value (or None).
- Login: `login_form` stores the session claim (as today), sets the key to `"set"`, and reruns. It no longer calls `set_cookie()`.
- Next run: `require_auth` signs the user in from the session claim, then calls `_run_pending_cookie_op(cookie, "set")`. That run does not rerun, so the browser mounts the component.
- Logout: `logout_button` revokes and clears the session (as today), sets the key to `"delete"`, and reruns. It no longer calls `delete_cookie()`.
- Next run: `_sign_out` uses the helper, then the login form shows and the run stops. `st.stop()` keeps the sent elements. Pseudo-code:
  ```
  op = _run_pending_cookie_op(cookie, "delete")   # a pending "set" is popped and dropped
  if op == "delete":
      LOGOUT_KEY = True
  elif op is None and not LOGOUT_KEY and _cookie_sent(cookie_name):
      cookie.delete_cookie()      # stale cookie in a fresh session, deleted once
      LOGOUT_KEY = True
  login_form(cookie); st.stop()
  ```
- A pending `"set"` found by `_sign_out` (the session claim was rejected) is dropped. No cookie is written for a rejected claim.

Recommended option: alternative 1 (deferred operation). It fixes the shared root cause for set and delete, keeps `_sign_out` as `NoReturn`, and keeps the page flow. It gives up: one more session key, and a fire-and-forget write. The browser sends no acknowledgement, so a run that ends in `st.rerun()` or `st.switch_page()` right after the operation loses it, and nothing retries.

## Alternatives Considered
1. Deferred cookie operation with a pending flag (chosen).
2. No rerun after the cookie call. It renders the signed-in page in the same run. Rejected: `_sign_out` stops being `NoReturn`, `require_auth` gets two paths, and any later rerun in that run still loses the write.
3. A sleep before the rerun. Rejected: a race against the browser and not deterministic.

## Detailed Implementation
- `src/ui/components/auth.py`: add the `COOKIE_PENDING_KEY` constant with a comment. Add `_run_pending_cookie_op(cookie, allowed) -> str | None`, which pops the key, runs the operation and writes the `auth_cookie_op` debug log (operation only). Change `login_form` (set the flag, keep the rerun), `require_auth` (call the helper with `"set"` after a valid user), `_sign_out` (use the helper with `"delete"`, drop a pending `"set"`, keep the stale-cookie guard as in the Technical Plan), and `logout_button` (set the flag, keep the rerun). Reason: all cookie logic stays in the one auth module.
- `tests/factories/auth.py`: `FakeCookie` gets a `calls` log, cleared by `reset()`. Reason: tests need the order and count of cookie calls.
- `tests/unit/ui/test_auth_login.py`: the login run sets the flag and calls no cookie method. The next run calls `set_cookie` once, and `st.rerun` is not called after it. Reason: covers the root cause.
- `tests/unit/ui/test_auth_logout.py`: the logout run calls no cookie method. The next run calls `delete_cookie` once, with `LOGOUT_KEY` true and with no sent cookie, and a later run does not delete again. Reason: covers the logout gap and the login-then-logout sequence.
- `tests/unit/ui/test_auth_session.py`: a rejected claim with a pending `"set"` writes no cookie. A stale sent cookie in a fresh session is still deleted once. Reason: keeps the current guard.
- `tests/integration/test_login_flow.py`, `tests/integration/test_user_service.py`: update the cookie timing checks to the deferred run, and run them in Docker. Reason: they assert when the cookie is set and deleted.
- `src/ui/app.py`, `src/ui/pages/*.py`: audit only, for `st.rerun()` or `st.switch_page()` on a plain load. Reason: the lost-set risk.
- `docs/design/auth-cookie-reload/`: this record, the tasks, the specs and the QA results.

## Risks and Mitigations
- Lost set: a page that calls `st.rerun()` or `st.switch_page()` in the first run after login drops the write. `auth.py` cannot enforce this. Mitigation: T1 audits `src/ui/app.py` and the pages (`src/ui/pages/users.py:96` included) for a rerun on a plain page load. Residual: the user stays signed in for the session, and the next login writes the cookie again.
- Unretried revoke: when `_revoke` fails and the tab closes before the next run, the cookie stays valid until expiry. Mitigation: the current logout warning. Residual, accepted.
- Expiry drift: `EXPIRES_KEY` is set at login, and the cookie expiry is set one run later. The gap is one run (seconds). Accepted.
- No `HttpOnly`: the component writes the cookie from JavaScript, so page scripts can read it. The cookie holds only the signed `<email>|<session_version>`, and the role and tenant come from the database. Unchanged from ADR-0013.
