# QA results: e2e-auth-smoke

Date: 2026-12-10. Branch feature/e2e-auth-smoke. Evidence: orchestrator runs (see end) plus `.venv/bin/pytest -q tests/unit/test_e2e_qa.py` (5 passed). Docker and `scripts/e2e.sh` were not run by QA.

Tests: `/home/yevhend/claude-projects/law_by_ai/tests/e2e/test_auth_flows.py` (flows), `/home/yevhend/claude-projects/law_by_ai/tests/unit/test_e2e_runner.py`, `/home/yevhend/claude-projects/law_by_ai/tests/unit/test_e2e_qa.py` (new, static checks).

| Case | Status | Evidence or gap |
|---|---|---|
| QA-001 | pass | test_login_sets_cookie (test_auth_flows.py:35), 6 passed |
| QA-002 | pass | test_reload_and_deep_link (:43) |
| QA-003 | pass | same test, /users deep link |
| QA-004 | pass | test_logout_deletes_cookie (:53), 5 s poll |
| QA-005 | pass | test_relogin_in_one_context (:59) |
| QA-006 | pass | test_revocation (:68), bump checked as exactly +1 in conftest |
| QA-007 | pass | test_rbac_user_role (:79) |
| QA-008 | pass | same test, /users as user |
| QA-009 | not-automated | out of scope per the issue (wrong password and lockout) |
| QA-010 | not-automated | no test; needs a browser and Docker, not in the six flows |
| QA-011 | not-automated | no test for anonymous /users; needs a browser and Docker |
| QA-012 | pass | login() waits for the Home heading, then the cookie is read; no false fail in the run |
| QA-013 | pass | no locator targets the cookie iframe; six flows pass |
| QA-014 | partial | no throttle message, six pass. The run makes 7 successful logins (case says 8); no explicit throttle assertion |
| QA-015 | partial | flow 5 uses its own user, flows 1 and 2 use the admin, and file order passed. No run with flow 5 first |
| QA-016 | partial | reverse order never run; each flow makes its own user and context, so the design supports it |
| QA-017 | partial | email is `e2e-<role>-<uuid4 hex[:8]>@example.com` in conftest.py:76; no test compares four emails |
| QA-018 | not-automated | out of scope per the issue (cookie replay after logout) |
| QA-019 | pass | `scripts/e2e.sh` exit 0, 6 passed in headless Chromium (35.5 s), 5m42s with build |
| QA-020 | pass | planted st.rerun() after set_cookie(): exit 1; flows 1, 2, 4, 6 failed, 3 and 5 passed. Reverted |
| QA-021 | pass | test_unit_run_skips_e2e (test_e2e_runner.py:35); 3174 passed with -m "not integration" |
| QA-022 | pass | test_leaked_variable_without_playwright_skips_e2e (:41) |
| QA-023 | partial | same marker and skip logic as QA-021; the Docker `test` service was not run |
| QA-024 | pass | the e2e service collected and ran 6 tests with E2E_BASE_URL set |
| QA-025 | pass | ruff, format, pyright 0 errors, 3174 passed |
| QA-026 | partial | test_lock_and_pyproject_declare_e2e_extra checks the extra, lock entry and dev extra; the overlay worked in the real run. `uv lock --check` and `compose config` not run alone |
| QA-027 | partial | conftest.py:33 fails with "stack not ready" after 120 s; not executed with a bad URL |
| QA-028 | partial | e2e.sh sets rc=4 and prints app logs; trap runs `down -v`. Not executed |
| QA-029 | partial | overlay command sets `--tracing retain-on-failure --screenshot only-on-failure`; test-results/ is gitignored (unit test). Artefacts of the planted-regression run not recorded |
| QA-030 | not-automated | needs a source edit and a rebuild; `dc build` runs on every call, but a stale image was not tested |
| QA-031 | partial | test_qa_031 checks message and `exit 2` statically; script not run with the file moved |
| QA-032 | partial | flock code and exit 6 in e2e.sh; no second run done |
| QA-033 | partial | first real build failed with exit 3 (missing libatomic1), so exit 3 is observed. Cleanup after it not checked |
| QA-034 | not-automated | interactive Ctrl-C; trap sets rc=130 (code read only) |
| QA-035 | partial | overlay sets `ports: !reset []`, own project name `law-by-ai-e2e`; no run with a live dev stack |
| QA-036 | partial | secrets are generated in the shell, never written (e2e.sh); no search of the repo after a run |
| QA-037 | partial | test_qa_037: 7 distinct names, each `openssl rand -hex 24` (48 hex). Uniqueness of values and a `change-me` .env not run |
| QA-038 | pass | overlay mem_limit 1536m; the run finished with 6 passed, no exit 137 |
| QA-039 | partial | the browser is in the image and the run passed; host cache not inspected |
| QA-040 | pass | test_qa_040 (test_e2e_qa.py:12): 0 sleeps or fixed timeouts; helpers poll with a 5 s deadline |
| QA-041 | pass | measured: build plus run 5m42s; flows 35.5 s; `law-by-ai:e2e` 2.13 GB vs `law-by-ai:test` 878 MB (+1.25 GB). CONTRIBUTING.md states about 2.1 GB, 1.25 GB more, 4-6 min, 35 s. No ceiling set |
| QA-042 | pass | test_qa_042 (test_e2e_qa.py:24) |
| QA-043 | pass | test_qa_043 (test_e2e_qa.py:38) |

## Counts

- pass: 21
- partial: 16
- fail: 0
- not-automated: 6 (QA-009, 010, 011, 018, 030, 034)

## Notes

- First image build failed with exit 3 (missing libatomic1); fixed.
- Host "app" is HSTS-forced by Chromium (.app TLD); the overlay uses the alias `lawbyai-app`.
- pip-audit on the e2e extra: no known vulnerabilities.
- No product bug found.
