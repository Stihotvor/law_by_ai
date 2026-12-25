# QA cases: browser smoke tests for auth (on demand)

### QA-001 Login sets the cookie
- Covers: Flow 1 (login), T2
- Type: functional
- Given a healthy stack, a fresh browser context and the generated admin account
- When the admin opens `/`, fills Email and Password and clicks "Log in"
- Then the heading "Law by AI" shows and the context holds a cookie named `law_by_ai_auth`

### QA-002 Reload keeps the session
- Covers: Flow 2 (reload), T2
- Type: functional
- Given the admin is logged in and the Home heading shows
- When the page reloads
- Then Home shows again and no login form is visible

### QA-003 Deep link to Users as admin
- Covers: Flow 2 (deep link), T2
- Type: functional
- Given the admin is logged in in one context
- When the browser opens `/users` in the same context
- Then the heading "Users" shows and no login form is visible

### QA-004 Logout deletes the cookie
- Covers: Flow 3 (logout), T2
- Type: functional
- Given a new unique `user` account is logged in
- When the user clicks "Log out"
- Then the login form shows and `law_by_ai_auth` is gone from the context within 5 seconds

### QA-005 Re-login in one context
- Covers: Flow 4 (re-login), T2
- Type: functional
- Given a unique `user` account logged in and out in one context
- When the same user logs in again with the same password
- Then Home shows and `law_by_ai_auth` exists

### QA-006 Revocation by session_version bump
- Covers: Flow 5 (revocation), T2
- Type: security
- Given a unique `user` account is logged in and its `session_version` is raised by exactly 1 in the database
- When the page reloads
- Then the login form shows and the heading "Law by AI" is not visible

### QA-007 RBAC hides admin links from the user role
- Covers: Flow 6 (RBAC), T2
- Type: security
- Given a unique `user` account is logged in and Home shows
- When the sidebar is inspected
- Then no link named "Users", "Procedures" or "Fetch a document" exists

### QA-008 User role opening /users
- Covers: Flow 6 (RBAC), T2
- Type: security
- Given a unique `user` account is logged in
- When the browser opens `/users`
- Then the headings "Users" and "Create a user" are absent and Home shows

### QA-009 Wrong password gives an error and no cookie
- Covers: Flow 1 failure signal, negative case
- Type: failure
- Given a fresh context and the admin email with the password "wrong-pass-123"
- When the form is submitted
- Then the text "Invalid email or password." shows and no `law_by_ai_auth` cookie exists
- OPEN: the suite plans no wrong-password flow (the throttle counts failures). This case is by hand only and the lockout limit is not stated.

### QA-010 Empty fields on login
- Covers: Flow 1, negative case
- Type: edge
- Given a fresh context on the login form
- When "Log in" is clicked with Email and Password empty
- Then the login form stays, Home does not show and no cookie exists

### QA-011 Anonymous deep link to /users
- Covers: Flow 2, negative case
- Type: security
- Given a fresh context with no cookie
- When the browser opens `/users`
- Then the login form shows and the heading "Users" is not visible

### QA-012 Cookie read right after login (timing)
- Covers: Edge Case: cookie write one render after login
- Type: edge
- Given the admin submitted the login form
- When the test waits for the Home heading and then reads cookies
- Then `law_by_ai_auth` is present, with no false fail

### QA-013 Cookie component iframe not used by locators
- Covers: Edge Case: iframe
- Type: edge
- Given the six flows run
- When the test file is reviewed by its behavior in a run
- Then every flow passes with no step that targets content inside the cookie component frame

### QA-014 Login throttle stays under the limit
- Covers: Edge Case: login throttle
- Type: edge
- Given one run of six flows with 8 successful logins (flows 1 to 6, plus 1 re-login in flow 4 and 1 repeat) and 0 wrong passwords
- When the run ends
- Then no test shows a throttle message and all six pass

### QA-015 Revocation does not break later tests
- Covers: Edge Case: flow 5 bumps session_version
- Type: edge
- Given flow 5 raised the `session_version` of its own user
- When flows 1 and 2 run after it as the admin
- Then both pass, because they do not use the flow 5 account

### QA-016 Tests run in any order
- Covers: Edge Case: unique user per run, order independence
- Type: edge
- Given the six flows in reverse order
- When the suite runs
- Then 6 tests pass

### QA-017 Unique user per call
- Covers: Edge Case: flow 6 needs a unique user
- Type: edge
- Given flows 3, 4, 5 and 6 each create a `user` account in one run
- When the four emails are compared
- Then the 4 emails differ, each matches `e2e-user-` plus 8 hex characters at `@example.com`, and no creation fails

### QA-018 Logout then old cookie value cannot reopen the session
- Covers: Flow 3, session_version bump on logout
- Type: security
- Given a `user` logged in and the cookie value saved, then logout done
- When the saved cookie is set again in a new context and `/` opens
- Then the login form shows and Home does not
- OPEN: the decision states logout raises `session_version`, but gives no expected result for a replayed cookie. Case assumes it is refused.

### QA-019 Success metric: six flows pass
- Covers: Success Metric: six flows pass in headless Chromium
- Type: functional
- Given `docker/.env` exists and Docker runs
- When `scripts/e2e.sh` runs once
- Then the output shows 6 passed, 0 failed, 0 errors and the exit code is 0

### QA-020 Success metric: planted regression
- Covers: Success Metric: planted cookie-write regression; Failure Mode: dropped cookie write
- Type: failure
- Given a call to rerun the page is added right after the cookie write in the login code
- When `scripts/e2e.sh` runs
- Then flow 1 or flow 2 fails (at least 1 failed) and the exit code is 1

### QA-021 Success metric: unit run skips e2e
- Covers: Success Metric: unit gate runs no e2e test
- Type: functional
- Given `E2E_BASE_URL` is not set in a dev venv
- When `.venv/bin/pytest -m "not integration"` and `.venv/bin/pytest -q tests/ --collect-only` run
- Then 0 tests under `tests/e2e` are listed and the exit code is 0

### QA-022 Leaked variable without Playwright
- Covers: Success Metric: unit gate; T1 scenario
- Type: edge
- Given `E2E_BASE_URL=http://app:8501` is set and Playwright is not installed in the venv
- When `.venv/bin/pytest -q tests/ --collect-only` runs
- Then 0 e2e tests are listed, there is no import error and the exit code is 0

### QA-023 Docker test service skips e2e
- Covers: Success Metric: Docker `test` service runs no e2e test
- Type: functional
- Given `E2E_BASE_URL` is not set in the `test` service
- When `docker compose --profile test -f docker/docker-compose.yml run --rm test pytest --collect-only -q` runs
- Then 0 tests under `tests/e2e` are listed

### QA-024 e2e service collects e2e tests
- Covers: T1 scenario; Technical Constraints: marker e2e
- Type: functional
- Given `E2E_BASE_URL=http://app:8501` in the e2e image
- When `pytest -m e2e tests/e2e --collect-only` runs
- Then at least 1 test is collected and the exit code is not 5

### QA-025 Success metric: quality gate
- Covers: Success Metric: quality gate
- Type: functional
- Given the finished change in the repo
- When ruff check, ruff format --check, pyright and `.venv/bin/pytest -m "not integration"` run
- Then all 4 commands exit 0

### QA-026 Lock and compose are valid
- Covers: Technical Constraints: optional extra, overlay
- Type: functional
- Given the repository root
- When `uv lock --check` and `E2E_UID=$(id -u) E2E_GID=$(id -g) INIT_ADMIN_PASSWORD=x REDIS_PASSWORD=x LAWBYAI_APP_PASSWORD=x docker compose -f docker/docker-compose.yml -f docker/docker-compose.e2e.yml config` (the overlay requires these variables, which `scripts/e2e.sh` exports only inside its own process) run
- Then both exit 0 and the dev extra does not list `playwright`

### QA-027 Stack not ready
- Covers: Failure Mode: stack not healthy before timeout
- Type: failure
- Given the e2e service runs with `E2E_BASE_URL=http://nonexistent:8501`
- When the tests start
- Then setup fails after up to 120 seconds with a message holding "stack not ready" and 0 tests are reported as failed

### QA-028 Unhealthy app exits 4 with logs
- Covers: Failure Mode: stack unhealthy; script exit codes
- Type: failure
- Given the app container cannot become healthy for a reason that the generated secrets do not replace (for example a temporary extra overlay that sets the `app` command to `["false"]`)
- When `scripts/e2e.sh` runs
- Then the app logs print, the exit code is 4 and no `law-by-ai-e2e` container or volume remains

### QA-029 Artefacts on failure
- Covers: Failure Mode: a flow fails, trace and screenshot
- Type: failure
- Given one test is forced to fail
- When `scripts/e2e.sh` ends
- Then `test-results/` holds a trace zip and a screenshot for that test, and `git status` does not list `test-results/`

### QA-030 Stale image rebuilt
- Covers: Failure Mode: stale e2e image
- Type: failure
- Given a one-line text change in the login page after the last image build
- When `scripts/e2e.sh` runs
- Then the script rebuilds the image first and the run uses the changed text

### QA-031 Missing docker/.env
- Covers: Technical Constraints: secrets; exit code 2
- Type: failure
- Given `docker/.env` is moved aside
- When `scripts/e2e.sh` runs
- Then it prints "docker/.env not found", exits 2 and starts 0 containers

### QA-032 Second concurrent run refused
- Covers: Risk: concurrent runs; exit code 6
- Type: failure
- Given one `scripts/e2e.sh` run is active
- When a second run starts in another terminal
- Then the second run exits 6 with a message that another run is active, and the first run still ends with 6 passed

### QA-033 Build failure exits 3
- Covers: Failure Modes; exit code 3
- Type: failure
- Given one line of the e2e image stage is broken
- When `scripts/e2e.sh` runs
- Then the exit code is 3 and no `law-by-ai-e2e` container or volume remains

### QA-034 Ctrl-C cleanup
- Covers: Risk: failures outside pytest; exit code 130
- Type: failure
- Given a run is in progress
- When Ctrl-C is pressed once
- Then the exit code is 130 and no `law-by-ai-e2e` container, volume or network remains

### QA-035 Dev stack untouched
- Covers: Technical Constraints: isolation
- Type: security
- Given the dev stack runs and holds data, with host port 8501 published
- When `scripts/e2e.sh` runs to the end
- Then the dev containers, volumes and port 8501 are unchanged, and the e2e run publishes 0 host ports

### QA-036 No secret on disk
- Covers: Technical Constraints: secrets
- Type: security
- Given a finished run
- When `git status --porcelain` runs and the repo is searched for the generated admin password
- Then only intended files changed and 0 files hold a generated secret, and the script output does not print one

### QA-037 Generated secrets meet the rules
- Covers: Technical Constraints: `change-me` refused; the seven secrets
- Type: edge
- Given a run with `docker/.env` that holds `change-me` values
- When `scripts/e2e.sh` runs
- Then the stack starts, because the 7 secrets are 48-character hex values that override the file, and each of the 7 differs from the others

### QA-038 Memory limit
- Covers: Technical Constraints: RAM budget
- Type: performance
- Given the e2e service has a 1536 MB limit
- When the six flows run
- Then the service is not killed (no exit 137) and 6 tests pass

### QA-039 Browser only in image
- Covers: Technical Constraints: browser in a Docker image
- Type: security
- Given a host that never ran `playwright install`
- When `scripts/e2e.sh` runs
- Then the run passes and no Chromium files appear in the host user cache

### QA-040 No fixed sleeps in waits
- Covers: Technical Constraints: waits
- Type: edge
- Given the e2e test files
- When they are searched for fixed sleeps or fixed timeouts used as a wait
- Then 0 matches exist

### QA-041 Build time and image size recorded
- Covers: Alternatives Considered (image size); T3
- Type: performance
- Given the e2e image is built once after T1
- When `CONTRIBUTING.md` is read
- Then it states the build time and the extra image size as numbers
- OPEN: no ceiling is set for image size or build time, so no pass limit exists.

### QA-042 Docs name the command and exit codes
- Covers: T3 and Business Goals: one command documented
- Type: functional
- Given the finished docs
- When `grep -n 'scripts/e2e.sh' CONTRIBUTING.md CLAUDE.md` runs
- Then both files match, the exit codes 0 to 6 and 130 are listed, and CLAUDE.md names `src/ui/` and `src/core/security/` as trigger paths

### QA-043 Placeholder removed
- Covers: T2 done_when
- Type: functional
- Given T2 is done
- When the `tests/e2e` folder is listed
- Then the placeholder test is absent and `tests/e2e/test_auth_flows.py` exists
