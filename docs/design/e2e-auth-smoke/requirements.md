# Requirements: browser smoke tests for auth (on demand)

## Business Goals
- Catch auth regressions that Streamlit `AppTest` cannot see: the signed cookie is written and deleted by a frontend component (streamlit-authenticator `CookieModel` (its frontend cookie component)), so only a real browser proves it.
- Cover six flows: login, reload and deep link, logout, re-login in one session, `session_version` revocation, RBAC for the `user` role.
- Run on demand. The owner decided on 2026-12-10: no CI job, because the GitHub free tier has too few minutes. A `CLAUDE.md` rule tells the agent to run the suite for changes to `src/ui/` or `src/core/security/`.
- One command for humans, documented in `CONTRIBUTING.md`.

## Technical Constraints
- Playwright for Python with `pytest-playwright`, headless Chromium only, one worker.
- The browser binary lives in a Docker image, never in the OS. The dependency is an optional extra in `pyproject.toml`, not in `dev`, so the unit CI does not install it.
- The runner is a compose service on the `backend` network, in an overlay compose file, run as its own compose project (as the smoke stack), so it can reach `app:8501`, `postgres` and `redis`.
- New pytest marker `e2e`. The unit run (`-m "not integration"`) and the Docker `test` service (`pytest -q` on all of `tests/`) must not collect or run e2e tests. The e2e files stay out of the coverage and mutation gates.
- Secrets: `change-me` values are refused by `init_stack.py`, `settings.py` and `initdb/00-roles.sh`. The run uses generated test secrets exported in the shell. Nothing is written to a file in the repo.
- Isolation: the run never stops, changes or reads the dev stack or its volumes.
- Test data: the admin comes from `init`. The `user` account and the `session_version` bump go through `PostgreSQLStore` or SQL in fixtures, not through the UI.
- Waits use the Streamlit run state ("running" status widget) or element locators, never fixed sleeps.
- RAM budget 4-6 GB: the stack plus one headless Chromium with a memory limit on the e2e service.

## Edge Cases
- The cookie write happens one render after login (`COOKIE_PENDING_KEY`). A test that reads cookies too early gives a false fail: wait for the Home page first.
- The streamlit-authenticator `CookieModel` (its frontend cookie component) component lives in an iframe. Locators must not depend on it.
- Login throttle in Redis: repeated logins in one run (flows 1, 3, 4) must stay under the limit, or each test uses a fresh state.
- Flow 5 bumps `session_version` for the admin: later tests must not depend on an earlier session of that admin.
- Flow 6 needs a `user` account that exists before the test and is unique per run.
- Flake: Streamlit reruns after each widget event. Assertions wait for the final state.

## Failure Modes
- The stack is not healthy before the timeout: the session fixture fails with "stack not ready" (a setup error, not a test failure).
- A flow fails: Playwright keeps a trace and a screenshot in a gitignored folder on local disk.
- A regression that drops the cookie write (`st.rerun()` right after `set_cookie()`): flow 1 or 2 fails.
- The e2e image is stale after a code change: the doc command rebuilds before the run.

## Success Metrics
- `pytest -m e2e` in the e2e service: six flows pass in headless Chromium.
- A planted cookie-write regression makes flow 1 or 2 fail (checked once, by hand, during verify).
- The unit gate and the Docker `test` service run no e2e test.
- Quality gate passes: ruff check, ruff format --check, pyright, unit pytest.
