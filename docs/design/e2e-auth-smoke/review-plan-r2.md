# Review round 2: e2e-auth-smoke

## Reviewer status

| Reviewer | Status |
| --- | --- |
| egm-design (decision.md, tasks.json) | completed |
| egm-implementation-readiness (all targets) | completed |
| egm-codebase-details (specs T1-T3) | completed |

Counts: Blocker 0, Major 9, Nit 10.

## Major

### M1. Concurrent runs collide (decision.md Risks, step 4) [design]
The fixed project name `law-by-ai-e2e` lets two runs on one host share containers. One run's trap `down -v` deletes the other run's database.
PROPOSE FIX: Add a run suffix to the project name (`law-by-ai-e2e-$$`) and use it in the trap. Or take a host lock with `flock` and state that runs are serial. Rewrite the risk bullet.

### M2. Exit codes for failures outside pytest are undefined (decision.md step 4, T1.md step 4) [design, readiness]
If `build` or `up --wait` fails, `rc` is the Docker code. This contradicts "Exit code = pytest exit code". Docker codes overlap pytest codes 1 and 2, and code 2 already means "docker/.env is missing".
PROPOSE FIX: Reserve code 3 for a build failure and code 4 for an unhealthy stack. Print `docker compose logs app` before teardown. Put the codes in the T1 script and in the CONTRIBUTING.md text of T3.

### M3. Flows 1-4 share the admin user, and logout can revoke it (decision.md flows, step 7) [design]
If logout bumps `session_version`, flows 3 and 4 change the admin state. This contradicts "own user where state changes".
PROPOSE FIX: State whether logout bumps `session_version`. If it does, give flows 3 and 4 their own users. Otherwise state that the suite runs serially, with no xdist.

### M4. Chromium install order contradicts itself (T1.md step 2, decision.md lines 22 and 55) [readiness, codebase]
T1 says "Chromium first" and also "sync extras, then Chromium install". The venv `playwright` CLI exists only after the sync. The `test` stage ends with `USER appuser` (Dockerfile:64).
PROPOSE FIX: Write the literal lines: `USER root`, `ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright`, `RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --extra dev --extra e2e`, `RUN /app/.venv/bin/playwright install --with-deps chromium && chmod -R a+rX /ms-playwright`, `USER appuser`. Remove the claim "a lock change does not rebuild Chromium" from decision.md, or install a pinned playwright before the sync.

### M5. REDIS_PASSWORD decision is left open (T1.md step 3) [readiness, codebase]
`src/config/settings.py:346-348` reads it with `os.getenv("REDIS_PASSWORD", "")`, so settings does not need it at import. The e2e tests do not use Redis.
PROPOSE FIX: Remove `REDIS_PASSWORD` from the e2e `environment:` block and from the prose. Record the reason (settings.py:348 defaults to empty).

### M6. Users page locators are still deferred (T2.md Locators, flows 2 and 6) [readiness, codebase]
The spec still says "read the exact heading text from users.py". This leaves round 1 items B5 and M20 open. The page has three headings: `st.title("Users")`, "Create a user" and "Users of this tenant" (users.py:153-157). A non-exact `name="Users"` matches two headings, so strict mode fails.
PROPOSE FIX: Write `get_by_role("heading", name="Users", exact=True)` and `get_by_role("heading", name="Create a user", exact=True)`. Use `exact=True` on the "Users" and "Procedures" nav links. Remove the "read from users.py" instruction.

### M7. pyright cannot resolve playwright imports (tasks.json T2 done_when) [readiness]
Playwright is only in the `e2e` extra. The dev venv does not have it.
PROPOSE FIX: Choose one option and state it: exclude `tests/e2e` in the pyright config, install `--extra e2e` for pyright, or run pyright in the e2e image.

### M8. Cookie absence after logout has no wait (T2.md flow 3) [readiness]
The cookie write lands one render after login (`COOKIE_PENDING_KEY`). The delete can lag the same way, so the check can be flaky.
PROPOSE FIX: Poll `context.cookies()` for up to 5 s until the cookie is absent, with no sleeps. Or confirm from `auth.py:294-302` that the delete is synchronous.

## Nit

### N1. Ctrl-C exits 0 and runs teardown twice (T1.md step 4) [readiness, codebase]
PROPOSE FIX: Use `trap 'rc=130; exit' INT TERM` and `trap 'dc down -v --remove-orphans >/dev/null 2>&1; exit $rc' EXIT`.

### N2. Chromium sandbox decision is deferred (decision.md Risks) [design, readiness]
PROPOSE FIX: State "Use the Playwright default (sandbox off). The browser loads only the local `app:8501` on an isolated network. Add no extra flags."

### N3. A leaked E2E_BASE_URL breaks the unit gate (decision.md step 5) [design]
PROPOSE FIX: Also gate on `importlib.util.find_spec("playwright")` in `collect_ignore`, or document the variable as reserved.

### N4. `import os` is missing in tests/conftest.py (T1.md step 5) [codebase]
The file imports only `sys` and `pytest` (lines 9 and 11).
PROPOSE FIX: Add "add `import os`" to step 5.

### N5. The "stack not ready" check cannot run through the script (tasks.json T2 done_when) [design]
PROPOSE FIX: Give the manual steps (run the `e2e` service with `E2E_BASE_URL=http://nonexistent:8501`), or mark the check as manual in T2.md.

### N6. Flow 6 "Page not found" text is inferred, not observed (decision.md flow 6) [design]
PROPOSE FIX: Mark the text as informational and not asserted, or confirm it during T2.

### N7. Image size has no ceiling (decision.md Alternatives 1) [design]
PROPOSE FIX: Set a rough ceiling, or state that no ceiling applies.

### N8. Size hand-off from T1 to T3 is implicit (T1.md step 2) [readiness]
PROPOSE FIX: State that T3 copies the measured build time and image size from the T1 PR body into CONTRIBUTING.md.

### N9. tenant_context usage is not explicit (T2.md Fixtures) [codebase]
`tenant_context` (`src/core/security/tenant.py:70`) is a context manager and takes `str | None`.
PROPOSE FIX: Write `with tenant_context(str(admin["tenant_id"])):`.

### N10. Unclear wording "pip-less ... after a sync of the lock" (T1.md step 2) [codebase]
PROPOSE FIX: Replace it with the literal lines from M4.
