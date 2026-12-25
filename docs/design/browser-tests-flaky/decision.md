# Decision: browser tests fail at random

## Causes
Three causes are defects of the app. The others are races in the tests.

| Failure | Cause | Fix |
|---|---|---|
| The login form stays after a correct login; a first submit has no effect | Every script run rendered the cookie library's read component. The browser answered about 0.4 s after the page load, and the answer started a second run. When that run cuts off the run that handles a submit, Streamlit drops the submit. | App: `src/ui/components/auth_cookie.py` renders a component only to write or delete the cookie. The app reads the cookie from the page request, so nobody used the answer. |
| A page opened by URL shows the login form although the user is signed in | After a logout on a page other than Home, the next login redirects to Home. The redirect ended the run that wrote the cookie, so the browser never got it. | App: `src/ui/app.py` redirects first. The run after it writes the cookie. |
| After a logout and a login the old page shows, not Home | The app forgot the target before the switch. A rerun from the browser that replaced the switch left the user on the old page. | App: `follow_target()` keeps the target until its page runs. |
| A page by URL after a second login shows the login form | The test logged in 80 ms after the logout. The browser had not removed the revoked cookie yet, so the wait for the new cookie ended at once. | `_logout()` waits until the cookie is gone. |
| The second import of a procedure reports "revision 1, unchanged" | Both uploads had the same file name, so the test clicked "Import" while the form still held the first file. | A new file name for each upload. |
| Reload or a page by URL right after a login shows the login form | The tests did not wait for the cookie, which arrives after the page shows. `test_revocation` could pass without a cookie. | `login()` waits for the cookie. |
| The option list of the Documents picker closes | Playwright scrolls and clicks at once. The scroll event comes after the click and closes the list. | `open_select()` scrolls first and waits for two frames. |
| Two "Email" fields or two "Law by AI" headings | A rerun shows the old and the new copy of an element for a moment. | `submit_login()` waits for one copy and for the end of the run. |
| A second try of a Documents test fails in its setup | The store refuses the URL of a rejected document for good, and the seed used fixed URLs. | New URLs for each test. |
| The next step reads the page of the step before | A text was visible before its run had ended. | The Documents tests use `wait_idle` and check the title of the picked document. |

Fixed before this change: the narrow layout of the Users page, the "Search" label that matched two elements, and the early return of `wait_idle`.

## Measurements (Docker stack, four browsers at once, CPU slowed 1x, 3x, 5x and 7x)

| Check | Before | After |
|---|---|---|
| Login submitted as soon as the form shows | at least 5 of 200 lost | 0 of 200 lost |
| Cookie present after logout and login on `/documents` | 0 of 12 | 12 of 12 |
| Admin opens `/documents`, searches, opens `/fetch` by URL and submits at once | login form in 0 of 100 | not repeated |

The report behind this issue was an admin who ended on the login form after that last flow. The flow alone never repeated it. The lost cookie gives the same picture when the admin had logged out and in again in the same tab before. This is the likely cause, not a proven one. A logout of the same user in any other browser also ends the session, by design.

**Ten runs in a row (2026-12-25):** all 35 tests passed in each run, with no retry. Each run started with an empty database, as `scripts/e2e.sh` does. The test files ran next to each other in seven containers, which is a heavier load than the script makes. Ten runs on one database are no valid check: the test users stay, and with some 300 rows the Users page becomes too slow for the 15 s wait.

## Contract (checked against the code)

| Call | Change |
|---|---|
| `CookieModel(name, key, expiry_days)` from `ui.components.auth` | Same arguments, `get_cookie`, `set_cookie` and `delete_cookie`. The token, options and component keys are the library's. The constructor renders nothing. |
| `follow_target(pages, current)` | Same arguments. The target goes away on arrival, or when no page has it. `app.py` calls it before `enter_session`. It needs no tenant and no principal. |

`auth_cookie.py` imports `_component_func` from `extra-streamlit-components`, a private name. The package is now a pinned direct dependency, and a unit test covers each call.

## Retry
`tests/e2e/conftest.py` gives each browser test one retry (`pytest-rerunfailures`). A retried test is named with its first error at the end of the output and in `test-results/run/retries.txt`. Playwright keeps the trace of each try in its own folder.

## Not included
- A CI job (owner decision, 2026-12-24).
- A dropped websocket. Closing it by hand during a submit left the page blank in 21 of 96 tries (a Streamlit rendering error, not the login form). A reload fixes the page.
