# Users page defects

## Overview
The Users page (`src/ui/views/users.py`) has four defects: a cut button label, a Deactivate button on the own row, a create form that keeps email and name after success, and one generic error for all bad input. The fix stays in the UI layer plus one small pure module in `src/core/users/`. The service API, the port, the store and the schema do not change. Role change, re-activation and password reset are a separate task (owner decision).

## Analysis
- Label: `_WIDTHS = (3, 2, 1, 1, 1)` gives the button column about one eighth of the page. "Deactivate" does not fit.
- Own row: the page does not know who is logged in. The session user dict has `id` and `email`.
- Form reset: Streamlit forbids setting a widget value after the widget exists in the run. The page already uses a flag (`CLEAR_CRED_KEY`) that clears the password at the start of the next run. The same flag pattern can clear all fields, but today the flag is set on every submit and the page never learns if the call worked, because `_run` ends with `st.rerun()`.
- Errors: `UserService` raises `UserCreateRefusedError` with a clear reason text for bad input, but the page maps the class to one fixed text because the same class also covers a duplicate email. Showing the exception text would leak the duplicate case and trust text we did not write for users.
- Rate limit: the service counts every attempt that passes the actor check, also invalid input. A page check before the call keeps typos away from the limit.

## Goals vs. Non-Goals
Goals: full label, no button on the own row, confirm step, form cleared on success only, field reasons for format rules, generic text for a duplicate, tests for each.
Non-goals: activate, set role, reset password, new service or port methods, migrations, audit changes, changes to backend refusals.

## Alternatives Weighed

### A. Shared pure rule functions in core, used by the service and the page (chosen)
Mechanism: a new module `src/core/users/rules.py` holds `email_problem`, `name_problem` and `password_problem`. Each returns a fixed reason text or `None`. The service helpers call them and raise `UserCreateRefusedError(reason)`, so service behaviour does not change. The page calls the same functions before the service call, collects the reasons, and shows them in one message.
Trade-off: one source of truth for limits and texts. The page and the service import one more name. The reason texts become a public contract of the module, so tests pin them.
Fails when: someone adds a rule to the service and not to `rules.py`. A test that sends a valid-by-page input and checks that the service accepts it, and a service test that every refusal reason comes from `rules.py`, cover this.

### B. Typed subclass `UserInputError` raised by the service, page shows its text
Mechanism: `_check_*` raise `UserInputError(UserCreateRefusedError)` with a safe reason. The page catches the subclass and shows the text. Duplicate stays the base class.
Trade-off: no rule copy in the page and no new module. But the call burns one rate-limit hit per typo, because the limiter runs before the input checks. Moving the limiter after the checks changes a documented rule ("every attempt counts") and needs its own review.
Fails when: an admin makes a few typos and hits the create limit, or when anyone reorders the limiter for a fix and changes the abuse guard silently.

### C. Copy the rules in the page
Mechanism: the page holds its own regex and length constants.
Trade-off: smallest diff now. Two sources for limits that must match a DB CHECK and the service.
Fails when: one side changes. The page then accepts input the service refuses, and the admin sees the generic text again. Rejected.

### Smaller choices
- Own row: hide the button and show the text "you" (chosen) or show a disabled button. A disabled button keeps the layout but tells nothing. Text explains why. Both are UX only.
- Confirm step: inline second click (owner choice). The confirm panel shows below the row, full width, with the user email, a Confirm button and a Cancel button. A pending id lives in `st.session_state`. It holds the user id, not an index. Any create submit, Cancel or other row click replaces it.
- Width: widen the action column to `(3, 2, 1, 1, 2)` and set `use_container_width=True` on the button. Putting Confirm and Cancel in the narrow cell would fail at 768 px, so the panel goes below the row.
- Form reset: `_run` gets an `on_success` hook. On success the hook sets one flag. At the start of the next run the page resets email, name, password and role before the widgets exist. On failure only the password is cleared (today's rule).

## Key Decisions
1. Alternative A: shared pure rules module. Gives up: one new small module and a public text contract.
2. Page check runs on the normalised email (`normalise_email`), so the page and the service judge the same string.
3. Field reasons go in one flash message, shown at the top of the page like all other outcomes. Gives up: reasons next to each field (Streamlit forms cannot place a message inside a field after submit without a rerun trick).
4. Pending-confirm state holds the user id and is dropped when the id is not in the current list.
5. Name stays optional (service allows it today). Flagged for the owner at G1.
6. The new current-user id helper lives in `src/ui/components/auth.py` next to `current_role`.
