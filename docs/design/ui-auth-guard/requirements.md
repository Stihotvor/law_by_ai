# Requirements: UI auth guard and navigation

Source: UI testing on 2026-12-10 found five navigation defects. They share one root cause.
`src/ui/app.py` builds `st.navigation` only after `require_auth()` returns. An anonymous
run stops before `st.navigation`. Streamlit then falls back to the auto-discovered
`src/ui/pages/` folder: it lists every page file in the sidebar and routes a direct URL
(for example `/users`) to the page script. The page script runs its own guard
(`require_admin`), so the visitor sees "Admin role required." instead of the login form.

## Business Goals
- An anonymous visitor sees the login form only: no page names, no dev toolbar ("Deploy").
- A visitor who opens a protected URL (for example `/fetch` or `/users`) gets the login
  form. After a good login, the app shows the page that the visitor asked for.
- A signed-in `user` sees only the pages that the role allows (Home, Procedures).
- A signed-in `user` who opens an admin URL sees "You do not have access to this page."
  and a link to Home. The page content does not run.
- On a narrow screen (375 px) the sidebar starts closed. `initial_sidebar_state="auto"`
  is already the Streamlit default, so the likely cause is the legacy sidebar; an e2e
  check at 375 px confirms it.

## Technical Constraints
- Streamlit 1.66.1 (installed in `.venv`). Use `st.navigation`, `st.Page` and
  `st.switch_page`. Do not depend on the legacy `pages/` auto-discovery.
- `require_auth` and `require_admin` (`src/ui/components/auth.py`) stay the auth source.
  The signed cookie, session version check and login throttle do not change.
- Each page keeps its own `require_admin` call as a second guard (defence in depth).
- Page actions stay in the script body, never in widget callbacks (see `users.py`).
- The runtime stage of `docker/Dockerfile` (lines 37-45) copies `src/`, `.streamlit/`,
  `alembic.ini`, `migrations/` and `data/procedures/`, and runs `src/ui/app.py`. A path
  change under `src/ui/` must keep working in the image (`src/` is copied whole).
- Return-to-page stores only a page id from the app's own page list, never a free URL
  from the request (no open redirect).
- UI unit tests use Streamlit `AppTest` and the pattern in `tests/unit/ui/auth_page_driver.py`.
- A change under `src/ui/` needs `scripts/e2e.sh` before the task is done.

## Edge Cases
- Anonymous visit to `/` (Home): login form, then Home.
- Anonymous visit to an unknown path (for example `/nope`): login form, then Home.
- Anonymous visit to `/users`, login as `user`: the no-access message, not the Users page.
- Anonymous visit to `/users`, login fails, then succeeds: still lands on `/users`.
- Logout from `/users`, then login as another account: the stored target from the old
  session must not leak into a new role check (the role check runs again).
- Admin demoted to `user` while signed in (session version bump): next run signs out
  (existing behaviour), and admin pages are not listed after the next login.
- Malformed session user (no role): treated as no access, fail closed.

## Failure Modes
- The database or Redis is down during login: the existing generic errors show. No page
  name and no page content shows.
- The stored target page is no longer in the role's page list: the app shows Home or the
  no-access message, never an exception.
- A config option (`client.toolbarMode`) is wrong: the e2e run catches it at app start.
- An exception during an anonymous run: `client.showErrorDetails = "none"` keeps the
  traceback away from the visitor.

## Success Metrics
- AppTest: an anonymous run shows the login form and zero page links.
- AppTest: a `user` run lists Home and Procedures only. An admin run lists all four pages.
- AppTest: an anonymous run on `/users` then a good admin login renders the Users page.
- AppTest: a `user` run on `/users` shows the no-access text and a Home link.
- `scripts/e2e.sh` passes. Manual check of the four "How to test" steps in the issue.
- Quality gate passes: ruff check, ruff format --check, pyright, pytest, coverage and
  mutation gates.
