# Brainstorm review: users page defects

Mode: BRAINSTORM. Reviewers: egm-design (completed), egm-zoom-out (completed), egm-codebase-details (completed). No Blocker found.

## Major

1. Flash cannot show on a page-check failure. `_show_flash` runs before `_create_form`, so a failure that skips `_run` sets the flash too late. Set the flash and call `st.rerun()`, or render inline. Still set `CLEAR_CRED_KEY` and keep email, name and role. Evidence: src/ui/views/users.py:154,156,96,109,121.
2. The plan breaks existing tests and does not list them. Rewrite `test_invalid_input_shows_fixed_message_and_no_trace` (asserts the generic text only), `test_password_is_cleared_for_the_next_submit` (empty password now blocked by the page), and the `_deactivate` helper and its callers (they need a confirm click). Evidence: tests/unit/ui/test_users_page.py:324-364, 278-282, 135-137, 183, 394, 415, 439.
3. Rule drift is not structurally prevented. Expose one `create_input_problems(email, name, password) -> list[str]` in `rules.py`. The service raises on the first problem and the page shows the list. This removes the need for a parity test. Role stays out of the page check. Evidence: src/core/users/service.py:60-66; brief.md:22.
4. The reuse list is wrong. `MAX_EMAIL_CHARS`, `MAX_NAME_CHARS` and `PASSWORD_RULE` live in service.py, and `__init__` does not export them. Only `MIN_PASSWORD_CHARS` and `MAX_PASSWORD_BYTES` come from `core.security.passwords`. Move the constants to `rules.py` and re-export. `rules.py` must not import streamlit. The "256" text is hardcoded. Evidence: src/core/users/service.py:33-38,52,63; src/core/users/__init__.py:3,16-26.
5. The confirm state has gaps. Pop the pending id before the action and before `st.rerun()`. Clear it on page entry because session_state survives navigation. Use keys distinct from `deactivate_{id}`. Refuse a pending id equal to the own id. Evidence: src/ui/views/users.py:96,135; brief.md:36,44.
6. `use_container_width=True` may be deprecated in the pinned Streamlit (`width="stretch"`). Check against 1.66.1 before the design fixes the API. A warning may fail the AppTest or e2e gates. Evidence: pyproject.toml:31.
7. The new current-user id helper is probably not needed. `get_current_user()` exists and procedures.py uses it. Use at most a thin wrapper. Compare `str(id)` and return None when `id` is missing, because test fixtures have no `id`. Evidence: src/ui/components/auth.py:336,376; tests/unit/ui/test_users_page.py:118,175,183,203.
8. Observability gap. Page-side rejections skip `_RefusalLog` and the service WARNING. Add a page log with the failed rule codes and the actor id, never the input. Also say that the check lowers the limiter count only for format typos. A duplicate email still uses a slot. Evidence: src/core/users/service.py:69-93,126-132.

## Minor

9. The `on_success` hook is more than needed for two callers. Set the clear flag in the `else:` branch before the rerun, and let one flag clear all four fields. Reset role to `ROLES[0]`. Evidence: src/ui/views/users.py:94,96,109-110,122,137.
10. Edge cases to decide: a name of only spaces, password byte count by `len(password.encode())`, and import `normalise_email` from `core.security.emails`. The email rule is only non-empty, one `@`, at most 256 characters. The user text must not promise more. Evidence: src/core/users/service.py:51,56; src/core/security/emails.py:8.
11. Test notes. Width at 768 px is testable only in e2e. The double-click fake needs a `False` option. Reuse `_ValidatingService`, `_fill`, `_submit`. Add boundary tests at 11/12 characters, 72/73 bytes, 256/257 and the `@` count. Evidence: tests/unit/ui/test_users_page.py:95,298-312; tests/unit/core/users/test_service.py:99-134.
12. Facts confirmed: `_WIDTHS` is used for the header and the rows. `_PUBLIC_FIELDS` has five fields, not two. The limiter runs before the input checks. The double click returns `False` with no error. Evidence: src/ui/views/users.py:61,128,146; src/ui/components/auth.py:38; src/core/users/service.py:129-132,152-154.
