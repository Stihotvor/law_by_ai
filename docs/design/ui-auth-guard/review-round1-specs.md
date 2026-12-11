# Spec review, round 1

All findings below are accepted. decision.md and tasks.json already hold the fixes.

1. Blocker, T2: cookie ownership. `app.py` builds the CookieModel once. Signatures:
   `current_user(cookie) -> dict | None`, `login_gate(cookie) -> NoReturn`,
   `enter_session(user, cookie) -> None` (tenant, principal, pending "set" cookie op,
   logout button).
2. Blocker, T2: `_sign_out` clears the return key only in its `op == "delete"` branch.
3. Blocker, T1/T3: drop `showSidebarNavigation`. Config gets only `toolbarMode` and
   `showErrorDetails`.
4. Major, T3: `st.navigation(position="hidden")` for anonymous, `"sidebar"` when signed in.
   Per-page hiding is `st.Page(..., url_path=..., visibility="hidden")` (checked in 1.66.1).
5. Major, T2: store `page.url_path` (string); `""` is Home; pop before `st.switch_page`.
6. Major, T2: modify tests that assert "Admin role required.": test_auth_role_guard.py,
   test_auth_escalation.py, test_users_page.py, test_procedures_page.py.
7. Major, T3: tests that patch `require_auth` patch `current_user`; test_auth_app.py
   expects the no-access message for Fetch as `user`; procedures.py uses
   `get_current_user()` and its docstring changes.
8. Major, all: each spec's Definition of Done quotes the exact command from tasks.json.
9. Major, T1/T3: T1 adds tests/unit/ui/test_ui_layout.py. Menu assertions use a spy on
   the page list given to `st.navigation` and the `page_link` count. Toolbar and 375 px
   sidebar are e2e only.
10. Minor, T1: test_skeleton.py expects "ui/views"; docs/architecture.md tree updated in
    T1. The 375 px check is Playwright `aria-expanded="false"`.
