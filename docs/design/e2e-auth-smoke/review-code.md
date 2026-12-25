# Code review: e2e-auth-smoke

Verdict: PASS WITH WARNINGS. Scope: `main..feature/e2e-auth-smoke`, 17 files outside the design record.

## Layer 1 gate
- ruff check, ruff format --check: pass. pyright: 0 errors. bandit: pass. Unit tests: 3179 passed (`-m "not integration"`).
- TDD order: pass. pip-audit of the `e2e` extra: no known vulnerabilities.
- e2e suite (`scripts/e2e.sh`): 6 passed in 34.8 s after the fixes below.

## Fixed
- Security, medium: failure traces (passwords, cookies) could enter image layers. Fix: `test-results` in `.dockerignore`, folder mode 700.
- Security, medium: the e2e `app` inherited live third-party keys. Fix: the overlay blanks the LLM, embedding, Qdrant, Mistral and Tavily keys.
- Security, low: the e2e service lacked `read_only` and `pids_limit`. Fix: both added. Output moved to `test-results/run` (pytest-playwright cannot remove a mount point on a read-only root).
- Structure, medium: the collection tests collected the whole tree. Fix: they ignore the other `tests/` folders and keep the guard under test.
- Structure, medium: the cookie name was copied. Fix: read from `Settings().auth_cookie_name`.
- Structure, low: the sleep ban did not recurse. Fix: `rglob`.

## Kept, with reason
- Structure, medium: fixtures use `UserStore` directly. The G1 decision chose plain `UserStore` calls with no new helpers, and the user service needs a signed-in admin principal.
- Structure, low: unit tests check doc and script text. They guard the agreed one-command contract and the exit codes. Accept.
- Structure, low: the opt-in rule lives in `tests/conftest.py` (collection) and the readiness fixture (setup). They check different things. Accept.
- Structure, low: `test_skeleton.py` covers many concerns. Pre-existing, not in this scope.
- Security, low: `scripts/e2e.sh` prints the app log on an unhealthy stack. The secrets are per run and the stack is destroyed. The run is local only (no CI). Accept.
- Security, low: apt packages and the Chromium build are not pinned by digest. Playwright itself is pinned, and the Chromium build follows that version. Accept. The licence of `text-unidecode` (via `python-slugify`) is a dev-only test dependency. It is recorded for the owner.

## Performance
No findings. The whole-stack budget was not measured against 4-6 GB. The e2e service is capped at 1.5 GB.
