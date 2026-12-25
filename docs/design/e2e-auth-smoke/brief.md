# Brief: browser smoke tests for auth (on demand)

## Overview
Add a Playwright (Python, headless Chromium) suite with six auth flows. It runs against the Docker stack on demand, through one command. There is no CI job (owner decision, 2026-12-10). A `CLAUDE.md` rule tells the agent to run it for changes to `src/ui/` or `src/core/security/`. Size: M (test infrastructure, no product code change).

## Analysis
- The UI unit tests use `AppTest`, which never mounts frontend components. The cookie is set and deleted by streamlit-authenticator `CookieModel` (its frontend cookie component) in the browser, one render after the login (`COOKIE_PENDING_KEY` in `src/ui/components/auth.py`).
- `docker/Dockerfile` has a `test` stage (`uv sync --locked --extra dev`, user `appuser`). The compose `test` service runs `sh -c "alembic upgrade head && exec pytest -q -p no:cacheprovider"` on all of `tests/`, so a new e2e folder would be collected there unless it is excluded.
- Unit CI runs `pytest -m "not integration"` on all of `tests/`. Coverage `source` is `src` and `tests/smoke`, so e2e files are outside coverage already.
- The `app` service has a health check on `/_stcore/health`. `init` creates the admin. `change-me` values are refused in three places: `src/bootstrap/init_stack.py` (INIT_ADMIN_PASSWORD, POSTGRES_PASSWORD, MINIO_SECRET_KEY, REDIS_PASSWORD), `settings.py` (AUTH_COOKIE_KEY, 32 characters or more) and `docker/initdb/00-roles.sh` (LAWBYAI_OWNER_PASSWORD, LAWBYAI_APP_PASSWORD).
- The repo already has an isolated smoke stack: overlay `docker/docker-compose.smoke.yml`, project `-p law-by-ai-smoke`, own volumes. The e2e run copies this pattern.
- `bump_session_version` updates under the current tenant (RLS on `users`). A fixture must set the admin tenant first.
- `UserStore.create_user` and `bump_session_version` exist in `src/plugins/relational_db/user_store.py`. The login throttle counts failures only, so the correct logins in the suite do not lock the account.

## Goals vs. Non-Goals
Goals: six flows pass in headless Chromium; a cookie-write regression fails flow 1 or 2; one documented command; e2e tests never run in the unit gate or the Docker `test` service; trace and screenshot kept on failure; the browser lives only in an image.
Non-goals: a CI job, other pages, Firefox and WebKit, visual regression, a change to product code.

## Alternatives Weighed
1. **New `e2e` Dockerfile stage plus an overlay compose file, own project (chosen).** Mechanism: stage `e2e` FROM `test`. As root: `uv sync --locked --extra dev --extra e2e`, then `playwright install --with-deps chromium` into `PLAYWRIGHT_BROWSERS_PATH=/ms-playwright`, then `USER appuser`. Overlay `docker/docker-compose.e2e.yml` adds the `e2e` service (network `backend`, depends on a healthy `app`). The script runs it as project `law-by-ai-e2e`. Cost: about 400 MB more image, apt packages and a root step in the project Dockerfile, and the Chromium layer rebuilds when `uv.lock` changes. The `runtime` target never inherits `e2e`. Fails when the Debian Chromium packages change: the build breaks loudly, not at test time.
2. **Official Playwright Python image.** Mechanism: a service on `mcr.microsoft.com/playwright/python` (Ubuntu, browsers preinstalled), with the repo mounted and deps synced at start. Gains: no apt step in the project Dockerfile, a smaller diff. Cost: a second base image to pin and audit, a Python version that differs from the app (3.13.18), and `uv sync` on every start (slow, needs network). Fails when the image Python is not 3.13 or the lock lacks a wheel for it.
3. **Host venv with `playwright install`.** Mechanism: run the suite from `.venv` against `localhost:8501`. Trade-off: fastest loop, but the browser binary goes into the user cache of the OS, which the global rules forbid, and it cannot reach `postgres` on the backend network for the fixtures. Rejected.

## Key Decisions
- Runner: alternative 1. Isolation: own compose project `law-by-ai-e2e` with its own volumes. `scripts/e2e.sh` runs `down -v` in a `trap` on exit, failure and Ctrl-C. It never stops, changes or reads the dev stack or its data.
- Exclusion: explicit, not by import. `tests/conftest.py` puts `e2e` in `collect_ignore` unless `E2E_BASE_URL` is set. Only the e2e service sets it. The marker `e2e` is registered in `pyproject.toml` (`--strict-markers`). The e2e service runs `pytest -m e2e tests/e2e`, so an empty collection fails with exit code 5.
- Dependency: optional extra `e2e` (`playwright`, `pytest-playwright`, pinned), locked in `uv.lock`.
- Secrets: the script needs `docker/.env` (a copy of `.env.example`, as for the full suite). It generates every refused secret (the seven named above), exports them in the shell, and writes no file. The spec checks that each one reaches its service through `environment:` interpolation, not only through `env_file`.
- Resources: `e2e` service `mem_limit: 1536m`, `shm_size: 1gb`, `cpus: 1.0`. The whole stack stays at 6 GB or less.
- Artefacts: host folder `test-results/` (gitignored), created by the script, mounted read-write. The service runs as `${E2E_UID}:${E2E_GID}`, which the script exports from `id -u` and `id -g`.
- Test data: plain `UserStore` calls in session fixtures, no new helpers. The fixture reads the admin tenant and id, sets the tenant with `set_current_tenant`, creates a unique `user` account, and in flow 5 bumps `session_version` and asserts that one row changed. It uses the app role URL (least privilege). It uses the owner URL only if the spec proves that the app role cannot do it.
- Waits: a helper waits for the Streamlit status widget to leave "running", then for a locator. No fixed sleeps.
- Stack readiness: compose `depends_on: app: service_healthy`, plus a session fixture that polls `/_stcore/health` with a timeout and fails setup with "stack not ready".
- Each flow uses a fresh browser context. Flow 5 runs last.
