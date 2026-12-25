# QA results

Docker suite: 4309 passed, 6 skipped. Unit suite: 3796 passed, 1 skipped, coverage 98.65%. Browser smoke tests: two full runs, each 17 passed and 1 failed (a different test each time). Counts: 13 pass, 1 fail.

| Case | Result | Evidence |
|---|---|---|
| QA-001 | pass | The search gives 0 matches |
| QA-002 | pass | The search gives 0 matches |
| QA-003 | pass | A local `.opencode/agent.md` stays untracked and ignored; 0 tracked files; `.dockerignore` has the line |
| QA-004 | pass | `test_local_env_example_works` |
| QA-005 | pass | `test_local_env_example_works` |
| QA-006 | pass | Manual: an empty `CELERY_BROKER_URL` gives an empty string; the example warns about it |
| QA-007 | pass | 0 changed files in the store, its tests and `pyproject.toml`; the tests pass in both suites |
| QA-008 | pass | Live stack with `APP_PORT=8600`: HTTP 200 on port 8600 |
| QA-009 | pass | Live stack with `APP_NAME` still in the env file: app and worker healthy, HTTP 200 on port 8501 |
| QA-010 | fail | `scripts/e2e.sh` exits 1. Both failures also occur on `main`, see below |
| QA-011 | pass | 0 changed files in `migrations/` |
| QA-012 | pass | Lint, format, types, unit tests, Docker suite and the strict docs build pass |
| QA-013 | pass | No text presents a removed item as current |
| QA-014 | pass | Only ADR-0014 changes, 8 added lines |

## QA-010: failures that also occur on `main`
The branch changes no file in `src/ui/` or `tests/e2e/`. Repeated loads of the same page on both trees:

| Behaviour | `main` | Branch |
|---|---|---|
| The Users page drops from the wide to the narrow layout and stays there (`test_sidebar_navigation_resets_layout`) | 5 of 9 | 6 of 10 |
| The password field is still in the page when the success text shows, gone 200 ms later (`test_reset_password_flow`) | 10 of 24 | 8 of 22 |

The first is a defect of the page. The second is a race in the test. A separate issue tracks them.

## Notes
The local images were built from a scratch copy that trusts the proxy certificate of the build machine. No repository file has that change.
