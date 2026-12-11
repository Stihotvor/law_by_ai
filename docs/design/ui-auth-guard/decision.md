# Decision: UI auth guard and navigation

## Overview
The app shows admin page names and a role error to anonymous visitors, forgets the asked
page at login, and shows the Streamlit dev toolbar. The root cause is that `src/ui/app.py`
calls `st.navigation` only after login, so Streamlit falls back to the legacy
auto-discovered `src/ui/pages/` folder. The fix builds the navigation on every run, before
the login form, and removes the auto-discovered folder.

## Goals and Non-Goals
Goals: login form only before login (no page names, no toolbar); a protected URL leads to
login and then back to that page; the menu follows the role; a `user` on an admin URL sees
a no-access page with a Home link; sidebar closed at 375 px.
Non-Goals: changes to the cookie, session version, throttle, roles or page content.

## Technical Plan
Recommended: alternative 2 of the brief. Rename `src/ui/pages/` to `src/ui/views/`, call
`st.navigation` exactly once per run before the login form, and set three client options.
Reason: it removes the root cause (the folder that Streamlit discovers) instead of hiding
its sidebar. It gives up a small diff: six files change paths.

Run order in `app.py`, one `st.navigation` call per run:
1. Read the auth settings (fails at startup on a bad value, as today).
2. `app.py` builds the `CookieModel` once from the settings. `user = current_user(cookie)`
   (new, `auth.py`, `-> dict[str, Any] | None`) runs the existing `_session_user` check
   and returns the user or None. It never stops the run and renders nothing.
3. Build the page list for that user:
   One helper, `_page_list(role: str | None) -> list[st.Page]`, builds it. Every `st.Page`
   has an explicit `title` and `url_path` (`""` for Home, `procedures`, `fetch`, `users`),
   so two pages that share one callable never collide on the URL. Checked in Streamlit
   1.66.1: `st.Page(..., url_path=, visibility="visible"|"hidden")` and
   `st.navigation(pages, position="sidebar"|"hidden"|"top")`.
   - anonymous (`role is None`): all four pages; `st.navigation(position="hidden")`, so
     the URL resolves to a known page and no menu renders;
   - `admin`: all four pages, `visibility="visible"`;
   - `user`: Home and Procedures visible; Fetch and Users with `visibility="hidden"`,
     each a separate `st.Page(render_no_access, title=..., url_path=...)`;
   - any other or missing role (fail closed): Home visible; Procedures, Fetch and Users
     hidden with the no-access callable.
4. `page = st.navigation(pages, position="hidden" if anonymous else "sidebar")`.
5. Anonymous: `remember_target(page)`, then `login_gate(cookie) -> NoReturn` (the existing
   `_sign_out` body: pending cookie op, login form, `st.stop()`). Signed in: set tenant and principal, pending cookie op,
   logout button, health status, `follow_target(pages)` (pop the key and `st.switch_page`
   if it names a page in the current list), then `page.run()`.

Stored target rules: one session key, `RETURN_PAGE_KEY = "auth_return_page"`, holding a
`url_path` string.
- Write: in `remember_target(page)`, only when the key is absent and `page.url_path` is
  not `""` (Home). Exception: while the logout block below is set, it writes Home (`""`).
  A failed login does not touch it.
- Clear: `logout_button` pops it together with the session user. `_sign_out` pops it
  only in its `op == "delete"` branch (the run that deletes the cookie after an explicit
  logout). `_sign_out` runs on every anonymous run, so an unconditional clear would erase
  the target before login. A sign-out for a
  stale `session_version` keeps it, so the same visitor returns after the next login.
- Logout block: after an explicit logout the browser URL keeps the old page (for example
  `/users`). `logout_button` sets `RETURN_BLOCKED_KEY`. While it is set,
  `remember_target` stores Home (`""`), so `follow_target` leaves the stale URL.
  A good login clears it in `login_form`. So a later
  login by another account never inherits the old page.
- Read: `follow_target(pages, current)` pops the key first, then looks it up among the
  `url_path` values of the current list. A match that is not the current page calls
  `st.switch_page(match)`. No match: nothing happens, the run continues on the resolved
  page (Home for an unknown path). A hidden no-access page is a valid match, so a `user`
  who asked for `/users` lands on the no-access message.

## Risks and Mitigations
- An exception before `st.navigation` (settings, cookie model): with the folder gone
  there is no legacy fallback, so no page name shows; `client.showErrorDetails = "none"`
  hides the traceback.
- Database or Redis outage inside `current_user()`: the existing lookup shows its generic
  error and stops before any page runs; the navigation is hidden for that run.
- Stale target (page removed, role changed): the lookup misses and the run shows Home.
- No page module runs for an anonymous visitor: `page.run()` is reached only after a
  user is resolved. A test asserts the Users module body never runs anonymously or for a
  `user`.

Gates: every task runs ruff check, ruff format --check, pyright and the unit tests before
its commit. T3 runs the coverage and mutation gates and `scripts/e2e.sh` (the e2e adds
the `user` on `/users` case).

## Alternatives Considered
1. Config only (`showSidebarNavigation = false`, `toolbarMode = "viewer"`): hides the
   sidebar, but `/users` still runs the page file before login and return-to-page stays
   missing. Rejected: symptom only.
2. Rename the folder and navigate before auth. Chosen.
3. Keep `pages/`, navigate before auth, add the config flags: smaller diff, but any run
   that stops before `st.navigation` falls back to legacy routing and leaks pages again.

## Detailed Implementation
- `src/ui/components/auth.py` (Modify): add `current_user() -> dict | None` (no stop) and
  `login_gate(cookie, cookie_name) -> NoReturn` (it calls
  `st.session_state.setdefault(LOGOUT_KEY, False)` first, as `require_auth` does) and `enter_session(user, cookie) -> None`; keep
  `require_auth()` as a wrapper over the three, for callers outside `app.py`. Add `remember_target`,
  `follow_target` and the `RETURN_PAGE_KEY` constant; clear the key on logout. Change the
  `require_admin` message to "You do not have access to this page." with an
  `st.page_link` to Home. Reason: one place owns the auth state machine.
- `src/ui/components/no_access.py` (Create): `render_no_access()` shows the message and the
  Home link. Reason: shared by the hidden admin pages and `require_admin`.
- `src/ui/app.py` (Modify): the run order above; page paths `views/...`. Reason: the root
  cause sits here.
- `src/ui/pages/` to `src/ui/views/` (Move: `fetch.py`, `procedures.py`, `users.py`,
  `__init__.py`, `README.md`). Reason: no folder for legacy auto-discovery.
- `src/ui/views/procedures.py` (Modify): read `get_current_user()`, drop the second
  `require_auth()` (one DB lookup per run, one logout button).
- `.streamlit/config.toml` (Modify): `[client] toolbarMode = "viewer"`,
  `showErrorDetails = "none"`. No `showSidebarNavigation`: with the folder gone it has no
  job, and it may also hide the `st.navigation` menu.
- `src/ui/README.md`, `docs/architecture.md`, `CLAUDE.md` (Modify): the new folder name and run order.
- `tests/unit/test_skeleton.py`, `tests/unit/ui/test_users_page.py`,
  `tests/unit/ui/test_auth_app.py`, `tests/unit/ui/test_procedures_page.py` (Modify): new paths.
- `tests/unit/ui/test_navigation.py` (Create): AppTest cases: anonymous shows the login
  form and zero page links; `user` lists Home and Procedures; admin lists four; unknown or
  missing role lists Home only; anonymous `/users` then admin login lands on Users;
  anonymous `/users` then failed then good login lands on Users; logout from `/users`
  then login as `user` lands on Home, not on the old target; `user` on `/users` sees the
  no-access text and Home link and the Users module body never runs; unknown path then
  login lands on Home; `src/ui/pages/` does not exist.
- `src/ui/views/fetch.py`, `src/ui/views/users.py`: no edit beyond the move; their
  `require_admin` call picks up the new message from `auth.py`.
- Tests that assert the old text "Admin role required." (Modify: the new text and the Home
  link): `tests/unit/ui/test_auth_role_guard.py`, `tests/unit/ui/test_auth_escalation.py`,
  `tests/unit/ui/test_users_page.py`, `tests/unit/ui/test_procedures_page.py`.
- `views/users.py` keeps its own "Admin role required." text for `PrincipalRequiredError`
  (a service error, not the page guard). Its test assertions on that path keep the old
  text; only the `require_admin` assertions change.
- Tests that patch `require_auth` for the app run (Modify: patch `current_user`):
  `tests/unit/ui/test_users_page.py`, `tests/unit/ui/test_procedures_page.py`.
  `tests/unit/ui/test_auth_app.py` expects an error for Fetch as `user`; it now expects
  the no-access message.
- `tests/unit/ui/test_ui_layout.py` (Create, T1): `src/ui/pages/` does not exist and the
  config holds the two client options. `tests/unit/test_skeleton.py` expects `ui/views`.
- AppTest menu assertions read the page list passed to `st.navigation` (patched spy) and
  the rendered `page_link` count; the toolbar and the 375 px sidebar run in e2e only
  (Playwright: no "Deploy" text; sidebar `aria-expanded="false"`).
- `tests/e2e/test_auth_flows.py` (Modify, run by `scripts/e2e.sh`): anonymous run has no page names and no
  "Deploy"; `/users` then admin login lands on Users; 375 px sidebar closed.
