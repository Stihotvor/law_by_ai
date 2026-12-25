# Requirements: users page defects

An admin uses the Users page to create and deactivate users. UI testing on 2026-12-10 found four defects on the page. This task fixes them. Role change, re-activation and password reset move to a separate task.

## Business Goals
- Who gains: an admin who manages users. The page shows the full button label, protects the admin from a click on the own row, stops duplicate submits, and tells the admin why an input is wrong.
- Decided by the owner (G0 answers): two PRs. This PR fixes defects 1 to 4 and adds a confirm step for Deactivate. Activate, set role and reset password are a follow-up task with its own design (service and port methods, audit action list, session version rules).
- Non-goals: activate, set role, reset password, new service or port methods, migrations, new audit actions, changes to the last-admin and self-deactivation rules in the store.

## Intent (before)

```mermaid
flowchart LR
    F[Create form] --> S[UserService.create_user]
    S -- ok --> A[Success, email and name stay in the form]
    S -- any refusal --> B[Cannot create this user, no reason]
    R[User row] --> D[Deactivate button, label cut to D..., also on own row]
```

## Intent (after)

```mermaid
flowchart LR
    F[Create form] --> V{Page checks: email format, password length, name length}
    V -- fail --> E1[Field message, input kept, no service call]
    V -- ok --> S[UserService.create_user]
    S -- ok --> OK[Success, form cleared]
    S -- duplicate email --> E2[Generic message, input kept]
    R[User row] --> O{Own row?}
    O -- yes --> N[No button, text: you]
    O -- no --> C[Deactivate, then Confirm or Cancel]
```

## Success Metrics
- All four defects are gone in the browser smoke test (`scripts/e2e.sh`) and in unit tests (`AppTest`, fake service).
- The own row has no active Deactivate button. Other active rows show the full label "Deactivate".
- A valid create leaves an empty form. An invalid create shows its field messages and sends no service call (the create counter does not move).
- A duplicate email gives the same text as before the change.
- Coverage and mutation gates pass with no relaxed threshold.

## Technical Constraints
- Stack: Streamlit page `src/ui/views/users.py` (the issue names `src/ui/pages/`, which does not exist). Core code in `src/core/users/`.
- Actions run in the script body after `require_admin()`, never in widget callbacks (page docstring rule).
- The tenant comes from the login context. No tenant field in any form.
- The page needs the current admin identity. The session user dict holds `id` and `email` (`_PUBLIC_FIELDS` in `src/ui/components/auth.py`). Compare by `id`. The backend refusals (`SelfDeactivationError`, `LastAdminError`) stay as the real guard. The hidden button is UX only.
- Input rules must have one source. `src/core/users/service.py` holds the email, name and password checks as private helpers. The page must reuse the same rules and limits (`MAX_EMAIL_CHARS`, `MAX_NAME_CHARS`, `MIN_PASSWORD_CHARS`, `MAX_PASSWORD_BYTES`), not copy them.
- The service counts every create attempt that passes the actor check, also invalid input, against the per-admin limit. A page-side check stops a typo from using the limit.
- Security: a duplicate email keeps the generic message "Cannot create this user." Field reasons name only rules the user can see anyway: email format, password length, name length. Messages never repeat the input, a password or a hash.
- Hard budget and dependencies: no new dependency, no new table, no migration.
- Quality gate: ruff check, ruff format --check, pyright, `.venv/bin/pytest -m "not integration"`, coverage and mutation gates (CONTRIBUTING.md). `scripts/e2e.sh` runs before done because the change touches `src/ui/`.

## Edge Cases
- Email `abc` (no `@`), two `@`, empty, over 256 characters, surrounding spaces and capitals (the service normalises, the page check must use the normalised value).
- Password of 11 characters, 12 characters, a password over `MAX_PASSWORD_BYTES` bytes (multi-byte characters can break the byte limit before the character limit).
- Name over 256 characters. An empty name stays allowed (the service allows it today).
- Role value not in the select: the select cannot produce it, the service still refuses it.
- Several errors at once: the page shows all field messages in one render, not one by one.
- The session user is also the only admin: no button on the own row, and no other admin row exists.
- A second admin row: the button shows, and the backend refuses a last-admin case with its fixed message.
- Inactive users show no button (unchanged).
- A double click on Confirm: the second run gets "already inactive" from the store and the page shows success (the service returns `False`, no error).
- Pending confirm state when the list changes (the target is deleted or deactivated by another admin): the stale confirm state must not act on another row. The confirm state holds the user id, not a row index.
- The button label at narrow widths: the label must stay readable at the default Streamlit desktop width and at 768 px.

## Failure Modes
- Page check fails: field message, nothing sent to the service, email, name and role stay, password is cleared.
- Service refuses (duplicate, throttle, Redis down, DB error): the existing fixed messages stay, the form keeps email, name and role, the password is cleared.
- Create succeeds: success message, email, name and password are empty, role returns to the default.
- Confirm step abandoned (Cancel, or another action on the page): nothing is deactivated.
- Must survive: the backend rules (self, last admin, tenant scope, admin principal) hold even if the page check or the hidden button is bypassed.
- The user never sees a stack trace, SQL, raw error text or a password.

## Open for the owner
- A name is optional today. The issue text lists "empty name" as a visible rule. This plan keeps the name optional. Say so at G1 if the name must be required.
- The follow-up task (activate, set role, reset password) needs a new issue, and issue 305 needs a text change to match this scope. Both are outward edits and wait for owner approval.
