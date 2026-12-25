# Plan review: users page defects

Mode: REVIEW. Lenses: design, implementation-readiness, codebase-details, applied by the synthesizer directly against the code. No reviewer subagent was spawned, so the Reviewer Status table below says so.

| Lens | Status |
| --- | --- |
| egm-design | completed (inline) |
| egm-implementation-readiness | completed (inline) |
| egm-codebase-details | completed (inline) |

Claims checked and found true: service constants at `src/core/users/service.py:33-38`; no other importer of `MAX_EMAIL_CHARS`, `MAX_NAME_CHARS`, `PASSWORD_RULE` (grep, only `service.py` and the unrelated `procedures/errors.py:8`); `_WIDTHS` and `get_current_user()` exist (`users.py:61`, `auth.py:336`); Streamlit pinned at 1.66.1 and `st.button` has `width` (`button.py:153`); test line ranges 135-137, 278-282, 323-364 are right; `tests/e2e` is collected by folder (`docker-compose.e2e.yml:46`); `make_user`, `login`, `wait_idle` exist; no basename clash for `test_users_page.py` (e2e has `__init__.py`, unit dirs have none).

## Major

### M1. The e2e check cannot detect the cut label
- Scope: T3 spec line 10, scenario "Browser check on the stack"; `decision.md` goal 1.
- `get_by_role("button", name="Deactivate", exact=True)` matches the accessible name, which is the full text even when CSS clips it. The label is already "Deactivate" in the old code (`users.py:136`); the defect is column width. The unit test for "width stretch" only checks a prop. No test proves the label is not clipped.
- Fix: in e2e compare `scrollWidth <= clientWidth` of the button text node (or the bounding box against the text) at a stated viewport (for example 1280x720). Name the viewport in the spec.

### M2. Existing tests that break are not all listed
- Scope: `decision.md` step 8, T2 spec line 10-11.
- `test_demoted_session_cannot_deactivate` (`test_users_page.py:181-187`) clicks Deactivate once, demotes, runs. With the confirm step the first click only stores the key, so the test passes without proving the guard. It must click Confirm after the demotion.
- `test_deactivate_button_only_for_active_users` (`:203-205`) expects `deactivate_u-1`. The own row now has no button, and `_page` sets no `id` (`:118`), so the expected set changes only if the session gets `id: "u-1"`.
- Fix: add both to step 8 and to T2. Say which fixture change sets the session `id`.

### M3. E2E row locators are not defined and `Deactivate` is not unique
- Scope: T3 spec line 10.
- The e2e DB is shared across tests. Each `make_user` and each UI create adds an active row, so many "Deactivate" buttons exist. A bare `get_by_role(...)` breaks Playwright strict mode on `is_visible()` or `click()`.
- "The own row has no such button" needs a row scope. Streamlit rows have no row test id. Suggest `page.locator('[data-testid="stHorizontalBlock"]').filter(has_text=admin_email)` and then `.get_by_role("button")`.
- Fix: put the locators and the unique-row rule in the spec.

## Minor

### m1. "Behaviour does not change" is not exact
- `decision.md:31` and T1 line 8: the service refusal text now holds every failed rule joined by "; ", where `_check_input` raised the first failure (`service.py:60-66`). Callers see only the class, logs hold no message (`service.py:70`), so the risk is low. State the text change. Add a test for a multi-failure input at service level (the T1 scenario covers it).

### m2. tasks.json and T3 disagree on `scripts/e2e.sh`
- `tasks.json:42` lists `scripts/e2e.sh`. T3 line 11 says drop it if untouched. `decision.md:53` also lists it. Remove it from both lists.

### m3. The `_ValidatingService` test loses its meaning
- `test_users_page.py:298-364` drives the real service checks through the page. After T3 the page stops these inputs before the service, so the real checks are never reached. The `_NoWriteRepo` guard becomes dead. Rewrite the test on `FakeService(refuse_create=True)` and move the real-service check into T1 tests. Say so in T3.
- `test_password_is_cleared_for_the_next_submit` (`:278-282`): the intent was "password clears". After the change the empty email fails first. Keep the intent: fill valid fields, submit with an invalid role of password, assert the password field is empty.

### m4. Button width cannot be asserted as written
- T2 scenario "the button has width stretch". AppTest `Button` (`element_tree.py:702`) exposes the proto. Name the attribute (for example `width_config.use_stretch`) after checking it on 1.66.1, or drop the assertion and rely on M1.

### m5. Where the stale-key drop runs is vague
- `decision.md:36`, T2 line 9: "on every page entry" needs the user list, which `_user_table` fetches (`users.py:140-149`). Say the drop runs in `_user_table` after `list_users()` and before the rows. If `list_users` fails, drop the key.
- Keep the confirm keys out of the `deactivate_` prefix, or `_deactivate_keys` (`test_users_page.py:145-146`) will list them.

### m6. Module docstring is now wrong
- `users.py:3-5` says every error maps to a fixed message and no text beyond that. Page problems now show rule reasons. Update the docstring. Reasons start in lower case (`service.py:52`); capitalise or mention that they appear in an `st.error` bullet list.

### m7. Dead rule on the page
- A bad role cannot reach the page check (`test_users_page.py:367-375`). Harmless, since the rule set is shared. No action, only note it in T1 so nobody adds a page test for it.

## Nit
- Quality gate (ruff, pyright, `-m 'not integration'`) appears only in T3 DoD in `tasks.json`. T1 and T2 specs have it; copy it to their `done_when`.
- `scripts/e2e.sh` needs Docker and runs long. Run it in the main chat, not in a subagent (memory: long commands).
