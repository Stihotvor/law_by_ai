# QA results: Users page keeps the wide layout

Measured at 1280 px on the Docker stack. Each load is a new browser context with the login cookie. The width of the main block is read on every frame for 6 s after the page is ready.

| Requirement | Status | Evidence |
|---|---|---|
| R1 | PASS | 20 of 20 loads hold 980 px. Before the change: 2 of 20 held it, 12 stayed at 736 px and 6 dropped for a moment. |
| R2 | PASS | Home, Procedures, Ask, Documents, Fetch and Failed tasks: 2 loads each, always below 800 px. `test_layout_is_set_once_per_run` and `test_login_form_on_the_users_url_is_centered` cover each page, the no-access view and the login form. |
| R3 | PASS | The test reads the width on every frame and needs 2 s without a change. On the old code it fails in 2 of 6 runs, because the defect itself depends on timing. The unit test fails on the old code every time. |
| R4 | PASS | The test waits for the field to leave the page. |
| R5 | PASS | 3 runs in a row, 18 passed in each. |

## Races found in the e2e tests on the way to R5
`wait_idle` could return while the script still ran: the status widget shows late, so "widget absent" was true too early. Repeated runs failed in different tests:
- Two "Law by AI" headings for 9 to 360 ms after a login. Seen in 9 of 100 logins on `main` and 16 of 100 with this change. The difference can be chance. It always went away.
- The create form read before the run had cleared it.
- Header clip check during the sidebar animation (about 0.3 s) after a resize to 768 px.
- "Search" label matched the table toolbar button too, once the table was loaded.
- Quiet check on the Fetch page saw the end of the last rerun, 78 ms after the text.

`wait_idle` now waits for `data-test-script-state="notRunning"` and for one copy of the element. Each check above waits for its end state.
