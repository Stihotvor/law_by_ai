# Requirements: auth cookie survives a reload

## Business Goals
- A signed-in user stays signed in after a page reload or a typed URL, until the cookie expires or the user logs out. Today every reload shows the login form, so every user and every UI test is blocked.
- Why now: all UI testing of the MVP pages depends on a working login session.

## Technical Constraints
- Stack: Streamlit 1.66.1, streamlit-authenticator 0.4.2 (`CookieModel`), extra-streamlit-components 0.1.81 (`CookieManager`). No library upgrade or fork in this task.
- `CookieManager.set` renders a frontend component (key `"set"`). The browser writes the cookie only when it renders that component. A `st.rerun()` in the same run drops the component first. This is the confirmed root cause in `login_form`.
- Keep the ADR-0013 rules: the cookie holds only `<email>|<session_version>`, role and tenant come from the database row, logout bumps `session_version`.
- Keep the logout rule in `_sign_out`: the cookie delete runs once and never in the same run as `set_cookie`.
- The cookie stays readable by the component (not `HttpOnly`), `SameSite=strict`, path `/`, and the expiry is `AUTH_COOKIE_EXPIRY_DAYS`.

## Edge Cases
- The user submits the login form, and the next run happens before the browser stored the cookie: the session claim in `st.session_state` keeps the user signed in for that session.
- The user logs out and logs in again in the same session: the new `set_cookie` must not run in the same run as the delete from logout.
- The browser sends an old cookie with a stale `session_version`: `require_auth` rejects it and shows the login form.
- The user opens a second tab after login: the cookie signs in the new session.
- `AUTH_COOKIE_EXPIRY_DAYS` is 0: the settings reject it at startup, before any page renders (existing rule, unchanged). No cookieless login mode exists.

## Failure Modes
- The browser blocks the cookie: the user stays signed in for the current session only, and a reload shows the login form. No error is shown, and no auth rule is relaxed.
- The database is down at reload: the current "Login unavailable" path applies. It is unchanged.
- A failed login never writes a cookie.

## Success Metrics
- In 1 of 1 manual browser checks on the local Docker stack (Chromium), the auth cookie exists after login, and F5 shows the Home page.
- 0 runs in the unit tests call `set_cookie` and `st.rerun()` in the same run.
- 3 of 3 acceptance criteria pass: reload keeps the user signed in, logout plus reload shows the login form, and a changed `session_version` plus reload shows the login form.
- 100% of the existing auth unit tests pass. ruff, pyright and pytest pass, and the coverage and mutation gates from CONTRIBUTING.md pass.
