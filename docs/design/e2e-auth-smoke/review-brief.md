# Goldfish Review Report (BRAINSTORM)

**Target:** `docs/design/e2e-auth-smoke/brief.md` (context: `requirements.md`)

## Reviewer Status

| Reviewer | Status |
| --- | --- |
| `egm-design` | completed |
| `egm-zoom-out` | completed |
| `egm-codebase-details` | completed |

Totals: 1 Blocker, 12 Major, 7 Nit.

## Blocker

### B1. One command does not isolate the e2e stack from the dev stack
* **Lens:** design (zoom-out agrees)
* **Scope:** Key Decisions / One command
* **Problem:** `scripts/e2e.sh` makes new secrets each run, but existing Postgres and Redis volumes keep the old secrets. Then init or auth fails. "Stops the stack" also stops a running dev stack. Each run leaves `user` rows and a raised admin `session_version` in the dev data.
* **Recommendation:** Run under a separate compose project name (for example `-p law-by-ai-e2e`) with throwaway volumes. Run `down -v` in a `trap`, so cleanup also runs on failure and Ctrl-C. State that the dev stack is never touched.

## Major

### M1. Exclusion depends on whether `playwright` imports
* **Lens:** design, zoom-out, codebase-details
* **Scope:** Key Decisions / Exclusion
* **Problem:** The `collect_ignore` rule runs only when `playwright` is missing. `uv sync --all-extras`, or a transitive dependency, makes the unit gate collect browser tests. A broken e2e install collects zero tests and passes silently.
* **Recommendation:** Exclude explicitly: `--ignore=tests/e2e` or `-m "not integration and not e2e"`. The e2e service passes `tests/e2e` explicitly. Do not mask pytest exit code 5 (no tests collected). Register the `e2e` marker in `pyproject.toml` (`--strict-markers`).

### M2. Chromium install as root is unreadable by `appuser`
* **Lens:** design, codebase-details
* **Scope:** Alternative 1 / Dockerfile stage
* **Problem:** The `test` stage ends with `USER appuser`. `playwright install --with-deps` needs root for apt and puts browsers in `/root/.cache/ms-playwright`.
* **Recommendation:** Set `PLAYWRIGHT_BROWSERS_PATH=/ms-playwright`, make it readable, install as root, then go back to `USER appuser`. Pin the Playwright version. Put the browser layer before the source copy, so code changes keep it cached.

### M3. `uv sync --extra e2e` removes the `dev` extra
* **Lens:** codebase-details
* **Scope:** Alternative 1
* **Problem:** `uv sync` removes extras that are not requested, so pytest is uninstalled.
* **Recommendation:** Use `uv sync --locked --extra dev --extra e2e`.

### M4. Secrets plan ignores `env_file` and all `change-me` checks
* **Lens:** codebase-details
* **Scope:** Key Decisions / secrets, Analysis
* **Problem:** Compose services declare `env_file: .env`, and compose fails without `docker/.env`. The smoke flow edits `docker/.env` with `sed` (`ci.yml:145`, `CONTRIBUTING.md:109`). `change-me` checks are in `init_stack.py:41` (INIT_ADMIN_PASSWORD, POSTGRES_PASSWORD, MINIO_SECRET_KEY, REDIS_PASSWORD), `settings.py:685` (AUTH_COOKIE_KEY, at least 32 characters) and `initdb/00-roles.sh` (LAWBYAI_OWNER_PASSWORD, LAWBYAI_APP_PASSWORD).
* **Recommendation:** List every secret that the script generates. State how the script meets `env_file` with no repo file (for example a temp env file outside the repo). Reword "init refuses change-me" to name all three places.

### M5. `CookieManager` does not exist in the code
* **Lens:** codebase-details
* **Scope:** Analysis (also requirements.md)
* **Problem:** The code uses `streamlit_authenticator.models.CookieModel` with `set_cookie()` and `delete_cookie()` (`auth.py:16`, `:243-245`).
* **Recommendation:** Name `CookieModel` (streamlit-authenticator 0.4.2) and its frontend component in both documents.

### M6. The `test` service command is misquoted
* **Lens:** codebase-details
* **Scope:** Analysis
* **Problem:** The real command is `sh -c "alembic upgrade head && exec pytest -q -p no:cacheprovider"` (`docker-compose.yml:369`).
* **Recommendation:** Quote it. Decide if the `e2e` service needs the migration step.

### M7. `bump_session_version` can update zero rows
* **Lens:** codebase-details
* **Scope:** Key Decisions / Test data
* **Problem:** It updates "under the current tenant" (`user_store.py:209`). `create_user` requires `tenant_id`.
* **Recommendation:** Set the tenant with `set_current_tenant`, or confirm that the owner URL bypasses RLS. State how the fixture gets the admin tenant and id. Assert that exactly one row changed.

### M8. Existing smoke-stack pattern is not reused or discussed
* **Lens:** codebase-details
* **Scope:** Analysis / Alternatives
* **Problem:** The repo has `docker/docker-compose.smoke.yml`, `tests/smoke`, `SMOKE_WORKER` and `docker compose -p law-by-ai-smoke` (`CONTRIBUTING.md:113`).
* **Recommendation:** Extend it with an overlay and project name, or explain why a new profile is better. This also solves B1.

### M9. No memory limit or shared memory for Chromium
* **Lens:** design, zoom-out, codebase-details
* **Scope:** Constraints, compose service
* **Problem:** requirements.md asks for a memory limit, but the brief gives none (`app` 256m, `test` 1g today). Default `/dev/shm` is 64 MB, and headless Chromium crashes on it.
* **Recommendation:** Set `mem_limit` (about 1-1.5 GB) and `shm_size: 1gb`, or use `--disable-dev-shm-usage`. State the total stack budget (6 GB or less) in the goals.

### M10. Artefacts mount has a UID mismatch
* **Lens:** design
* **Scope:** Key Decisions / Artefacts
* **Problem:** `appuser` (10001) cannot write to a host-owned `test-results/`, so the trace of a failed run is lost.
* **Recommendation:** Run as `user: "${UID}:${GID}"`, or build with the host UID. Create the folder in the script first.

### M11. Cost of alternative 1 is understated, alternative 2 dismissed fast
* **Lens:** zoom-out
* **Scope:** Alternatives Weighed
* **Problem:** Alternative 1 adds a root step, about 400 MB, and apt packages to the project Dockerfile.
* **Recommendation:** Keep alternative 1, but state the cost. Confirm that the `app` target never inherits the `e2e` stage.

### M12. Fixture needs owner privileges and the full `src` import graph
* **Lens:** zoom-out
* **Scope:** Key Decisions / Test data
* **Problem:** `UserStore` with the owner URL puts owner credentials in the e2e container.
* **Recommendation:** Reuse `UserStore` with no new helpers, or use plain SQL. Use the least-privileged URL that does the job.

## Nit

1. **Waits** (zoom-out): Playwright `expect` already retries. One line is enough, and a helper may be unnecessary.
2. **Stack readiness** (all three): "`pytest.UsageError`-style" is vague and wrong for a setup error. Raise from a session fixture (`pytest.fail`). `depends_on: service_healthy` already covers `/_stcore/health`. Also check that `init` finished.
3. **Flow 5 ordering** (design): Create a separate admin per run for flow 5, so the order does not matter.
4. **Throttle claim** (design asked, codebase-details verified): The throttle records failures only and resets on success (`auth.py:146-169`). Keep the claim and cite the lines.
5. **`test-results/` gitignored** (codebase-details): `.gitignore` has no entry yet. Mark it as a change.
6. **`e2e` marker** (zoom-out, codebase-details): `tests/conftest.py` already names `tests/e2e`. Register the marker in `[tool.pytest.ini_options].markers`.
7. **`change-me` wording** (codebase-details): See M4.
