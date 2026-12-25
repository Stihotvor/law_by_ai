# Decision: users page defects

## Overview
Fix four defects on the admin Users page: a cut button label, a Deactivate button on the own row, a create form that keeps its input after success, and one generic error for all bad input. Add an inline confirm step for Deactivate. The service API, the port, the store and the schema do not change. Role change, re-activation and password reset are a separate task (owner decision).

Recommended option: A, shared pure rule functions (see the brief). It gives up one new small core module and a public contract on the reason texts. The alternatives stay below so the owner can override at G1.

## Goals and Non-Goals
Goals:
- The button shows "Deactivate" in full at desktop width.
- The own row has no button. The row shows the text "you".
- Deactivate needs a Confirm click. Cancel and any other action drop the pending confirm.
- A successful create empties email, name, password and role. A failed create keeps email, name and role and clears the password.
- Bad email, password or name gives a reason for each rule that failed. A duplicate email keeps "Cannot create this user."
- Unit tests and one e2e check cover each change.

Non-goals: activate, set role, reset password, new service or port methods, migrations, audit actions, changes to self-deactivation and last-admin rules, per-field messages inside the form.

## Technical Plan

```mermaid
flowchart LR
    P[users.py page] -->|create_input_problems| R[core/users/rules.py]
    SV[UserService.create_user] -->|create_input_problems| R
    P -->|no problems| SV
    P -->|compare id| AU[auth.get_current_user]
    SV --> RP[(UserRepository port, unchanged)]
```

1. `src/core/users/rules.py` (new, pure, no I/O). It holds `MAX_EMAIL_CHARS`, `MAX_NAME_CHARS`, `PASSWORD_RULE` (moved from `service.py`) and `create_input_problems(email, password, role, name) -> list[str]`. The function returns one fixed reason text for each failed rule, in field order, and never repeats the input. It normalises the email itself (`normalise_email`, idempotent), so a caller cannot skip it. Rules are the ones the service has today: email needs exactly one `@` and at most 256 characters, name at most 256 characters, role is valid, password has at least `MIN_PASSWORD_CHARS` characters and at most `MAX_PASSWORD_BYTES` bytes (count `len(password.encode())`). An empty email is a problem. A name of only spaces is allowed, like today.
2. `UserService.create_user` calls `create_input_problems` after the limiter hit and raises `UserCreateRefusedError("; ".join(problems))` if the list is not empty. Order and exception class do not change. The refusal text now joins all reasons with "; " (it held the first failure before). No caller shows that text. The service keeps the limiter before the checks.
3. The page `_create_form` normalises the email with `normalise_email`, calls `create_input_problems`, and on problems sets the flash to an error that lists the reasons (markdown bullets), sets the clear-password flag, logs one INFO line with the problem count and no input, and reruns without a service call. The flash text is set before the rerun, so `_show_flash` shows it at the top of the next run.
4. Form reset: `_run` gets one boolean parameter `clears_form` (default `False`). The create call passes `True`. In the `else` branch of `_run`, a `True` value sets `CLEAR_FORM_KEY`. At the start of the next run, before the widgets exist, the page resets email, name, password and role. `CLEAR_CRED_KEY` stays for the failure path.
5. Own row: `current = get_current_user()`; the row compares `str(user["id"])` with `str((current or {}).get("id", ""))`. A missing id never matches, so the button stays (the backend is the real guard). No new helper in `auth.py`.
6. Width: `_WIDTHS = (3, 2, 1, 1, 2)` and `st.button(..., width="stretch")` (Streamlit 1.66.1 has `width`; `use_container_width` is the deprecated form).
7. Confirm step: key `CONFIRM_KEY` holds the target id. A click on Deactivate stores the id and reruns. A panel below that row shows "Deactivate <email>?" with Confirm and Cancel, each with a key made from the user id. Confirm pops the key before it calls the service, then runs the action with the existing flash. Cancel pops the key and reruns. The create submit and any Deactivate click on another row replace or drop the key. The stale-key drop runs in `_user_table` right after `list_users`: it drops a key that is not in the list, is the own id, or is inactive. Confirm button keys use the prefix `confirm_` and `cancel_`, never `deactivate_`, because tests count `deactivate_` keys. The service call always receives the id from the key, never a row index.
8. Existing tests that must change in `tests/unit/ui/test_users_page.py`: `test_invalid_input_shows_fixed_message_and_no_trace` (rewrite on a fake that refuses the create, because the page now stops bad input), `test_password_is_cleared_for_the_next_submit` (use a valid email so the check passes), the one-click `_deactivate` helper (now two clicks), `test_demoted_session_cannot_deactivate` (must still prove the guard after the two-click flow), and `test_deactivate_button_only_for_active_users` (the page now needs a session user id, and `_page` sets none). The fake service gets an option to refuse a call so tests prove "no service call on page problems".

## Alternatives Considered
- B. `UserInputError` subclass raised by the service, page shows its text. No rule copy and no new module. Every typo uses one create-limit slot because the limiter runs before the checks. Moving the limiter changes a documented abuse rule. Not chosen.
- C. Copy the rules in the page. Smallest diff. Two sources for limits that must match the service and the DB. Rejected.
- Disabled button on the own row instead of the text "you": keeps the layout, tells nothing. Not chosen.
- Modal dialog for confirm: owner chose the inline step.

## Detailed Implementation
- `src/core/users/rules.py` (new): constants and `create_input_problems`, so the page and the service share one rule set.
- `src/core/users/service.py`: import the rules, delete the private `_check_*` helpers and moved constants, keep `PASSWORD_RULE` and the limits importable from the old place only if a test or the page imports them from there (the spec lists the importers).
- `src/core/users/__init__.py`: export `create_input_problems` and the limit constants the page needs.
- `src/ui/views/users.py`: width, own-row text, confirm panel, form check, form reset, flash text. The module docstring keeps the rule that actions run in the script body.
- `tests/unit/core/users/test_rules.py` (new): one case for each rule at its boundary (255, 256, 257 email characters, 11, 12 characters, byte limit with multi-byte characters, name 256 and 257, two `@`, empty email, bad role).
- `tests/unit/core/users/` service tests: a valid-by-rules input is accepted by the service, and a refusal text equals the joined rule texts.
- `tests/unit/ui/test_users_page.py`: changed tests above, plus new cases: own row has no button, full label, confirm flow (confirm, cancel, stale id, own id), form cleared on success, kept on failure, field reasons shown, duplicate text unchanged, no service call on page problems.
- `tests/e2e/test_users_page.py` (new, collected by folder, `scripts/e2e.sh` unchanged): one case for the label, the own row, the form reset and a bad email. Row locators scope to the row (`stHorizontalBlock` filtered by the e-mail text). The label check compares `scrollWidth` with `clientWidth` of the button text at the default desktop viewport and at 768 px, because a role-name locator matches clipped text too.
- The `src/ui/views/users.py` module docstring says every known error maps to a fixed message. Change it: field reasons are fixed texts from `rules.py`, never the input.
- No migration, no new dependency, no new service method.

## Reconcile with the brief
- The brief listed an `on_success` hook for `_run`. The review found it too much for two callers. This decision uses one flag set in the success branch.
- The brief put the id helper in `auth.py`. This decision uses the existing `get_current_user()` instead.
- The brief used `use_container_width`. This decision uses `width="stretch"`, which exists in the pinned Streamlit 1.66.1.

## AFK review notes
- After the page check, a refusal "Cannot create this user." can only mean a taken email. An admin can already read the tenant user list, so this leaks nothing new. Accepted and recorded here.
- The confirm panel shows the email with `st.text`, never markdown, because the email is user controlled.
- The `create_user` docstring in `service.py` says every attempt counts, also invalid input. T1 keeps that true for the service and adds: the page stops obvious typos before the call, so they skip the limiter.
- The stale-key drop in `_user_table` also runs on the `list_users` error path.
