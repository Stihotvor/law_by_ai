# Brief: UI auth guard and navigation

## Overview
The Streamlit entry script `src/ui/app.py` runs `require_auth()` before it calls
`st.navigation`. For an anonymous visitor the script stops early, so Streamlit uses its
legacy multipage mode: it scans `src/ui/pages/`, lists every file in the sidebar, and
routes `/users` straight to `pages/users.py`. This one gap causes four of the five
defects (page names leak, role error instead of login, no return-to-page). The fifth
(dev toolbar) and the sidebar state are config and page-config settings.

## Analysis
- Fact: `app.py` calls `st.navigation(pages).run()` only for a signed-in user.
- Fact: `require_auth()` calls `_sign_out`, which shows the login form and `st.stop()`.
- Fact: `.streamlit/config.toml` sets only `server.maxUploadSize`.
- Fact: Streamlit 1.66.1 is installed in the main `.venv` (the worktree uses it). `st.navigation` takes `position="hidden"`, and
  `st.Page` takes `url_path`. When the entry script calls `st.navigation`, Streamlit
  ignores the `pages/` folder for that run.
- Guess (to verify in the build with AppTest): `st.rerun()` after login keeps the URL
  page, so `st.navigation` resolves the same page on the next run. The design does not
  depend on it: it stores the target and calls `st.switch_page`.

## Goals vs. Non-Goals
Goals: no page names or toolbar before login, login then return to the asked page,
role-based menu, clear no-access page, sidebar closed on narrow screens.
Non-Goals: change the cookie, session version or throttle logic; add new roles; restyle
pages; add per-tenant page rules.

## Alternatives Weighed
1. Config only. Add `client.showSidebarNavigation = false` and `client.toolbarMode =
   "viewer"`. Mechanism: hide the legacy sidebar. Trade-off: one-line change. Fails:
   `/users` still routes to the page file before login, so the visitor still sees the
   role error, and return-to-page is still missing. It hides the symptom only.
2. Rename `src/ui/pages/` to `src/ui/views/` and build `st.navigation` on every run,
   before auth. Mechanism: no folder for auto-discovery. The entry script registers all
   pages every run: anonymous gets them all with `position="hidden"`, so the URL resolves
   to a known page id, then the login form shows and the id is stored. A `user` gets
   admin pages registered with a no-access wrapper and hidden from the menu. Trade-off:
   touches paths in `app.py`, tests and docs. Fails: only if a later page is added under
   the old folder name (a unit test guards the folder).
3. Keep `pages/`, build navigation before auth, and add the config flags. Mechanism as in
   2 but the folder stays. Trade-off: smaller diff. Fails: any run that stops before
   `st.navigation` (an exception in settings, an early `st.stop`) falls back to the
   legacy routing and leaks the pages again.

## Key Decisions
- Choose alternative 2 plus `client.toolbarMode = "viewer"`. It removes the root cause
  (the auto-discovered folder) instead of hiding it.
- The stored target is a page id from the app's own list, not a URL (no open redirect).
- The no-access page is one shared render function, used for every admin page that a
  non-admin opens. Each page keeps its `require_admin` as a second guard, with the new
  message and a Home link.
- Run order, one `st.navigation` call per run: (1) settings read, (2) `current_user()`, a
  new helper in `auth.py` that returns the user or None and never stops the run,
  (3) build the page list for that user, (4) `st.navigation(pages)`, (5) anonymous: store
  the target, show the login form, stop; signed in: health status, logout button,
  return-to-page switch, `.run()`. `require_auth()` stays as a thin wrapper for callers.
- Stored target: one session key. Write it only when it is empty and the resolved page is
  not Home. Pop it on first use after login. Clear it in `logout_button` and `_sign_out`.
  Resolve it only against the app's own page ids, else Home. A failed login does not
  change it. First check with AppTest whether the URL already keeps the page after the
  login rerun; if it does, the key is still kept as the reliable path.
- No-access: for a `user`, admin pages are registered with `position="hidden"` and a
  callable that renders "You do not have access to this page." plus a Home link
  (`st.page_link`). The callable never imports or runs the page module. `require_admin`
  in `fetch.py` and `users.py` stays as the second guard with the same message.
- `procedures.py` reads `get_current_user()` instead of calling `require_auth()` again
  (one DB lookup per run, one logout button).
- The folder rename lists every path: Move `src/ui/pages/*` to `src/ui/views/`; Modify
  `src/ui/app.py`, `src/ui/README.md`, `docs/architecture.md`,
  `tests/unit/test_skeleton.py`, `tests/unit/ui/test_users_page.py`,
  `tests/unit/ui/test_auth_app.py`. A unit test asserts `src/ui/pages/` does not exist.
- `.streamlit/config.toml` gets `[client] toolbarMode = "viewer"`,
  `showSidebarNavigation = false` (backstop) and `showErrorDetails = "none"`.
- No `set_page_config` change (the default is already "auto"). `scripts/e2e.sh` gets a
  375 px check that the sidebar is closed.
