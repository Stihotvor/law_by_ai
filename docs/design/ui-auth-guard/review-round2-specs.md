# Spec review, round 2 (last)

Accepted; decision.md holds the fixes.
1. Blocker, T2/T3: after a logout on /users the URL stays /users, so the next anonymous run writes the target again. Fix: `logout_button` sets `RETURN_BLOCKED_KEY`; `remember_target` stores Home (`""`) while it is set, so `follow_target` leaves the stale URL; a good login in `login_form` clears it. Test in T3: admin logout on /users, then `user` login lands on Home.
2. Major, T2: `login_gate(cookie, cookie_name) -> NoReturn`; it calls `st.session_state.setdefault(LOGOUT_KEY, False)` first.
3. Major, T2/T3: `follow_target(pages, current)`; T3 step 5 passes the resolved page.
4. Major, T1: CLAUDE.md names the `pages` folder; T1 updates it.
5. Major, T2: `views/users.py` keeps "Admin role required." for `PrincipalRequiredError`; only `require_admin` assertions change in test_users_page.py.
