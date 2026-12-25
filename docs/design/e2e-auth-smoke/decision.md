# Decision: browser smoke tests for auth (on demand)

## Overview
A Playwright (Python, headless Chromium) suite covers six auth flows against an isolated Docker stack. One command runs it on demand. There is no CI job (owner decision, 2026-12-10, GitHub free tier minutes). A `CLAUDE.md` rule tells the agent to run it for changes to `src/ui/` or `src/core/security/`. No product code changes.

## Problem
Commit e7d7f30 fixed a cookie loss on reload. Unit tests did not catch it: `AppTest` cannot mount the cookie component of streamlit-authenticator, so the signed cookie write and delete never run. Only a real browser proves them.

## Goals and Non-Goals
Goals:
- Six flows pass in headless Chromium: login, reload and deep link, logout, re-login in one session, `session_version` revocation, RBAC for the `user` role.
- A planted cookie-write regression fails flow 1 or 2.
- One command (`scripts/e2e.sh`), documented in `CONTRIBUTING.md`.
- The unit gate and the Docker `test` service never collect e2e tests.
- Trace and screenshot on failure, on local disk.
- The browser lives only in an image. The run never touches the dev stack.

Non-goals: a CI job, other pages, Firefox and WebKit, visual regression, product code changes.

## Technical Plan
1. `pyproject.toml`: optional extra `e2e` (`playwright>=` and `pytest-playwright>=` lower bounds) and marker `e2e: browser tests against the whole stack`. The exact versions live in `uv.lock`, chosen at lock time as the newest release with Python 3.13 wheels that passes pip-audit (the repo rule for other deps). Playwright is not in the dev venv, so pyright excludes `tests/e2e` (add it to the pyright `exclude` list). The e2e files still pass ruff.
2. `docker/Dockerfile`: stage `e2e` FROM `test`. Literal lines: `USER root`, `ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright`, `RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --extra dev --extra e2e`, `RUN /app/.venv/bin/playwright install --with-deps chromium && chmod -R a+rX /ms-playwright`, `USER appuser`. The `playwright` CLI exists only after the sync, so Chromium installs after it. A lock change rebuilds the Chromium layer too. `runtime` is unchanged.
3. `docker/docker-compose.e2e.yml`: overlay with the `e2e` service (backend network, healthy `app`, `E2E_BASE_URL=http://app:8501`, app role DB settings, `REDIS_PASSWORD` by interpolation like the other secrets, artefact mount, host UID and GID, memory 1536m, shm 1 GB, one CPU). It also sets `ports: !reset []` on `app`: no host port, so the run never collides with the dev stack. The `e2e` service reaches `app:8501` on `backend`. Command: `pytest -m e2e tests/e2e --tracing retain-on-failure --screenshot only-on-failure --output test-results -p no:cacheprovider`. Details: `specs/T1.md`.
4. `scripts/e2e.sh`: checks `docker/.env` (exit 2 with a message if absent), takes a host lock with `flock` (a second run exits 6 with a clear message), generates the seven refused secrets, exports them and the UID and GID, creates `test-results/`, runs project `law-by-ai-e2e` (build, `up -d --wait app`, run `e2e`), and runs `down -v` in a `trap`. Exit codes: 0 pass, 1 to 5 pytest codes, 2 `docker/.env` missing, 3 build failed, 4 stack unhealthy (the script prints `docker compose logs app` before teardown), 6 another run holds the lock, 130 interrupted. Code 2 is shared with pytest "interrupted"; the message tells them apart. Literal body: `specs/T1.md`.
5. `tests/conftest.py`: `collect_ignore = [] if os.environ.get("E2E_BASE_URL") and importlib.util.find_spec("playwright") else ["e2e"]` at module top, with `import os` and `import importlib.util`. A leaked `E2E_BASE_URL` in a dev venv without Playwright still skips e2e.
6. `tests/e2e/__init__.py`, `tests/e2e/conftest.py`: readiness fixture ("stack not ready"), credentials from env, `PostgreSQLStore` fixtures, `wait_idle` and `login` helpers. Names and signatures: `specs/T2.md`.
7. `tests/e2e/test_auth_flows.py`: six tests, each with its own context. Logout bumps `session_version` (`src/ui/components/auth.py:294-313`), so flows 3, 4, 5 and 6 each use their own `make_user` account. Flows 1 and 2 only read the admin state and share it. The tests do not depend on order. The suite runs serially (no xdist). Flow table below.
8. `tests/e2e/test_placeholder.py`: created by T1 to prove the run, deleted by T2.
9. `.gitignore`: `test-results/`.
10. `CONTRIBUTING.md`: how to run, what it needs, the exit codes, the measured build time and image size. `CLAUDE.md`: the on-demand rule.

### The seven generated secrets
Each value is `openssl rand -hex 24` (48 characters, so `AUTH_COOKIE_KEY` meets its 32-character minimum): `POSTGRES_PASSWORD`, `LAWBYAI_OWNER_PASSWORD`, `LAWBYAI_APP_PASSWORD`, `REDIS_PASSWORD`, `MINIO_SECRET_KEY`, `INIT_ADMIN_PASSWORD`, `AUTH_COOKIE_KEY`. All other values still come from `docker/.env` (`POSTGRES_USER`, `POSTGRES_DB`, `MINIO_ENDPOINT`, `MINIO_ACCESS_KEY`, `MINIO_BUCKET`, `INIT_ADMIN_EMAIL`).

### The six flows
| # | Precondition | Actions | Expected | Failure signal |
|---|---|---|---|---|
| 1 login | fresh context, admin | open `/`, fill Email and Password, click "Log in" | heading "Law by AI" visible, cookie `law_by_ai_auth` in `context.cookies()` | `Invalid email or password.` or no cookie |
| 2 reload, deep link | logged-in admin | `page.reload()`, then `goto("/users")` | no login form, Home after reload, heading "Users" at `/users` | login form shows |
| 3 logout | logged-in own unique user | click "Log out" | login form visible, cookie absent (polled up to 5 s) | cookie remains |
| 4 re-login | own unique user logged in and out in one context | log in again | Home visible, cookie present | login form stays |
| 5 revocation | logged-in own unique user | bump its `session_version` in the DB, reload | login form visible, no Home heading | Home still shows |
| 6 RBAC | logged-in unique `user` | check sidebar, `goto("/users")` | no "Users" link, no "Procedures" link, no "Fetch a document" link. `/users` is not in `st.navigation` for `user` (`src/ui/app.py:24-29`), so Streamlit shows a not-found page and Home (the "Page not found" text is informational, not asserted). The Users heading and the create form are absent and Home shows. | Users heading or create form visible |

## Risks and Mitigations
- Flakiness and timeouts: waits use selectors (`wait_idle`), never sleeps. Readiness polls 120 s. Rerun once by hand before judging a failure.
- Admin password in env: it is generated per run, lives in the shell and the container env only, and `down -v` removes the database.
- Cookies in traces: `test-results/` can hold session cookies. It is gitignored and local. Delete it after a run you share.
- Chromium sandbox: use the Playwright default (sandbox off in headless Linux containers with `cap_drop ALL`). The browser loads only the local `app:8501` on an isolated network. Add no extra flags.
- Concurrent runs: the project name `law-by-ai-e2e` is fixed and the host has no port in use. The script takes a `flock` lock and a second run exits 6 with a clear message, so one run cannot `down -v` the database of another. Runs are serial.
- Failures outside pytest: build failure exits 3, unhealthy stack exits 4 (with the app logs). Docker codes never reach the caller.
- Memory and CPU: 1536m, 1 CPU, 1 GB shm. An out-of-memory kill shows as exit 137.
- Regression detection is not enforced (no CI). Accepted risk. A skipped suite is noticed by a PR checklist item for changes to `src/ui/` or `src/core/security/`. The planted-regression result goes in the PR body.

## Alternatives Considered
1. **Dockerfile `e2e` stage plus overlay compose, own project (chosen).** One base image and one lock for app and tests. Gives up: more image size (no ceiling set, the size is measured after T1 and copied into `CONTRIBUTING.md` by T3), an apt step and a root step in the project Dockerfile. A lock change rebuilds the Chromium layer.
2. **Official Playwright Python image.** No apt step in our Dockerfile. Fails on Python drift from 3.13.18, a second base image to pin and audit, and a `uv sync` on each start.
3. **Host venv with `playwright install`.** Fastest loop. Rejected: the browser goes into the OS user cache, and fixtures cannot reach `postgres` on the backend network.

Reason for 1: the same Python, the same lock and the same base as the code under test, and the smoke-stack isolation pattern already exists. The cost is image size, paid only by people who run the suite.

## Detailed Implementation
- `pyproject.toml`: the extra keeps Playwright out of `dev`, so unit CI does not install it. The marker satisfies `--strict-markers`. The pyright `exclude` keeps the dev venv type check green.
- `uv.lock`: `--locked` builds need the new extra in the lock.
- `docker/Dockerfile`: the browser stays in an image. `PLAYWRIGHT_BROWSERS_PATH` makes it readable by `appuser`.
- `docker/docker-compose.e2e.yml`: an overlay keeps the main compose file unchanged and copies the smoke pattern (`!override` precedent in `docker/docker-compose.smoke.yml:11`).
- `scripts/e2e.sh`: the single command. It owns secrets in memory, the lock, isolation, exit codes and cleanup.
- `tests/conftest.py`: an explicit exclusion that does not depend on what is installed.
- `tests/e2e/conftest.py`, `tests/e2e/test_auth_flows.py`: fixtures and the six flows.
- `.gitignore`: no artefacts in git.
- `CONTRIBUTING.md`, `CLAUDE.md`: how humans and agents run the suite.

Reconcile note: the brief and this decision match. The review findings in `review-plan.md` and `review-plan-r2.md` are applied. Contested: R2 M5 (remove `REDIS_PASSWORD` from the e2e env). The owner keeps it: the stack's valkey requires the password, so the `e2e` service gets it by interpolation like the other secrets (`settings.py:346-348` defaults to empty, so it is harmless).
