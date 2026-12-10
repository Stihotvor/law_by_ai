# Brief: auth cookie survives a reload

Size: S (one module, `src/ui/components/auth.py`, and its unit tests).

## Overview
After login, a reload shows the login form again, because the browser never stores the auth cookie. The fix makes every cookie write and every cookie delete run in a script run that the browser fully renders.

## Analysis
- `CookieModel.set_cookie()` calls `CookieManager.set()`, which renders the component `cookie_manager(method="set", key="set")`. The browser runs the JavaScript `document.cookie` write only when it mounts that component.
- `login_form` calls `set_cookie()` and then `st.rerun()` at once. `st.rerun()` raises `RerunException`. The run ends before Streamlit sends the component to the browser, or the new run replaces the element tree before the browser mounts it. The write is lost. This matches the evidence: `document.cookie` holds only `_streamlit_xsrf`, and the log shows no error.
- The cookie options are not the cause. The `CookieManager.set` default is `path="/"`, `SameSite=strict`, and no `secure` flag. These work on plain `http://localhost`.
- The same design gap exists in `logout_button`: it calls `cookie.delete_cookie()` and then `st.rerun()`. That delete is lost too. Today the next reload hides the gap, because `_sign_out` deletes a sent cookie in a fresh session. But when `_revoke` fails (database down), the cookie stays in the browser with a valid `session_version`. A reload then signs the user in again, after the user clicked "Log out". The root cause is the same: a component call followed by `st.rerun()` in one run.

## Goals vs. Non-Goals
Goals:
- The cookie write after login reaches the browser.
- The cookie delete after logout reaches the browser.
- No run calls a cookie component and then `st.rerun()`.
- All ADR-0013 rules stay: the cookie holds only `<email>|<session_version>`, role and tenant come from the database, and logout bumps `session_version`.

Non-Goals:
- No library upgrade, fork or replacement of streamlit-authenticator.
- No server-side `Set-Cookie` header and no `HttpOnly` cookie. Streamlit gives the script no access to response headers.
- No change to the throttle, the RBAC checks or the session expiry.

## Alternatives Weighed
1. **Deferred cookie operation (pending flag).** `login_form` stores the session claim, sets a session flag `auth_cookie_pending = "set"`, and reruns. On the next run, `require_auth` signs the user in from the session claim, then runs `set_cookie()` once and clears the flag. That run does not rerun, so the browser mounts the component. `logout_button` sets the flag to `"delete"` and reruns. `_sign_out` then runs `delete_cookie()` once, driven by the flag alone. The old guard (`not LOGOUT_KEY and _cookie_sent`) stays only for a stale cookie in a fresh session. The flag also covers a login and a logout in one session, where `st.context.cookies` (fixed at page load) does not show the cookie.
   - Trade-off: one extra session key and one more branch in `require_auth`. The login keeps its rerun, so the signed-in page renders at once.
   - Fails when: a page calls `st.rerun()` in the first run after login, before the user acts. No current page does this on a plain page load. The write is fire-and-forget: the browser sends no acknowledgement, so the run clears the flag when it renders the component, and nothing retries. `st.stop()` keeps the elements already sent, so `require_admin` and `_sign_out` are safe. `st.rerun()` and `st.switch_page()` in that same run drop the component.
2. **No rerun after the cookie call.** `login_form` returns the user. `_sign_out` and `require_auth` continue in the same run and render the signed-in page. `logout_button` renders the login form in the same run instead of a rerun.
   - Trade-off: no new key, but `_sign_out` stops being `NoReturn`, the control flow of `require_auth` turns into two paths, and the login form widgets stay on the page under the signed-in page in that run.
   - Fails when: any later code in the same run calls `st.rerun()` or `st.stop()` before the browser mounts the component, for example a page that reruns after a widget event. The fix depends on the behaviour of every page.
3. **Delay before the rerun.** Call `time.sleep()` between `set_cookie()` and `st.rerun()`.
   - Trade-off: two lines, but a race against network and browser speed.
   - Fails when: the browser is slow, or the run replaces the element tree before the mount. Not deterministic. Rejected.

## Key Decisions
- Choose alternative 1. It fixes the shared root cause (a component call followed by a rerun) for both set and delete. It keeps `_sign_out` as `NoReturn` and keeps the current page flow.
- The flag holds one operation only. A logout after a pending set replaces it with `"delete"`, so the delete and the set never run in the same run. This keeps the `_sign_out` rule.
- Tests assert the order of calls on the fake `st`: in a run that calls `set_cookie` or `delete_cookie`, `st.rerun` is not called after it.

## Review notes (Goldfish pass)
- Fixed: the delete runs from the flag, not from the `LOGOUT_KEY` guard. A login and a logout in one session now delete the cookie.
- Fixed: no retry. The operation is fire-and-forget. The `st.stop()` and `st.switch_page()` behaviour is stated.
- Fixed: cookie defaults belong to `CookieManager.set`.
- Residual risk, accepted: when `_revoke` fails and the tab closes before the next run, the cookie stays valid until expiry. The current logout warning already says so. A revoke retry is out of scope.
- Open for QA: a second `set` with the same component key `"set"` after a logout and a login in one session. The manual browser check covers it. Unit tests cannot prove that the browser mounted a component.
- Contested: "one guarded `set_cookie()` in `require_auth`" is alternative 1 for the set side. The delete side still needs the flag, so one flag with two values is the smaller design.
- Added: one debug log event `auth_cookie_op` with the operation name only (no email), for the browser check.
