# Decision: saved checklist progress

## Problem
The Ask page shows a checklist, but a user cannot mark a step as done and find it later.

## Decision
- Table `procedure_progress`, as the issue describes it (migration `d4c8a1e97f36`).
- `ProgressStore` (port in `src/core/progress.py`, adapter in
  `src/plugins/relational_db/progress.py`), beside the answer store. The tenant comes from the
  context. Every statement also filters by user.
- `src/ui/components/checklist.py` shows the steps with a tick box per step. The Ask page uses it
  for the last checklist and for the section "Saved checklists".
- Retention: a daily task `purge_expired_progress`. It uses `ANSWER_RETENTION_DAYS`, because the
  owner chose the same period as for stored answers.

## Contract (checked against the code)
| Call | Input | Output | Errors |
| --- | --- | --- | --- |
| `confirm(user_id, slug, step_key, revision)` | the revision on the screen | `True`, or `False` when the revision or the step is not current | `ValueError` (bad slug, key, revision), `PrincipalRequiredError` (no tenant), `ProgressStoreError` |
| `withdraw(user_id, slug, step_key)` | | none, also when there is no tick | the same |
| `list_for_user(user_id)` | | slug to step key to tick, newest procedure first. `{}` with no tenant | `ProgressStoreError` |
| `purge_expired(retention_days, batch)` | 30 days or more, 1 to 10000 | number of deleted rows | `ProgressStoreError` |

The slug and key rules equal `core.procedures.models` (a unit test pins them). A step key has at
most 64 characters (`MAX_STEP_KEY_CHARS`), which is the column width.

## Rules
- "90 days after the last tick" applies to the checklist of one procedure. Its ticks expire
  together, so a user who still works on a procedure does not lose the early ticks.
- The app role has no UPDATE. A tick on a newer revision deletes the old row and inserts a new one
  in one transaction. A repeated tick on the same revision keeps the first time.
- A tick is accepted only for the current revision. If the procedure changed while the page was
  open, the page says so and removes the old checklist.
- A tick from an older revision stays ticked, with the text "Procedure changed ...". The user
  unticks and ticks it to confirm the new text. A tick whose step is gone is not shown.
- The last checklist stays in the session, because each tick reruns the page. It is bound to the
  user id, so the next user of the browser does not see it.
- Ticks run in the script body, not in a widget callback, as all actions of the app. The widget
  key holds the stored state, so a change in another session is shown and never undone.
- A tick needs no question and does not use the question quota.

## Alternatives
- Tick boxes in each history entry. Rejected: two answers on one procedure would show the same
  boxes twice, and an entry holds the old text of the steps.
- Expire each row on its own. Rejected: a slow procedure would lose its first ticks.
- A separate retention setting. Rejected: the owner decided on one period.

## Known limits
- "Saved checklists" reads each procedure with ticks on every run of the page (one query each).
- The checklist on the screen does not notice a new revision before the next tick or question.

## QA cases
| Case | Test |
| --- | --- |
| Tick, new login, still ticked | `tests/e2e/test_ask.py`, `test_new_session_shows_the_ticks_under_saved_checklists` |
| Another tenant and another user read and change nothing | `test_another_tenant_and_another_user_see_and_change_nothing` |
| RLS alone protects the rows | `test_rls_alone_hides_and_protects_the_rows` |
| A new revision keeps the ticks and the import never fails | `test_import_never_fails_and_keeps_the_ticks` |
| Old tick shows "procedure changed" | `test_tick_of_an_older_revision_shows_procedure_changed` |
| Purge: only idle checklists, all tenants, batch limit | `test_task_purges_idle_checklists_of_every_tenant`, `test_purge_honors_the_batch` |
| Upgrade, downgrade, and downgrade with rows | `test_downgrade_and_upgrade_pass`, `test_downgrade_with_rows_raises_and_keeps_the_table` |
| Failed write, unreadable ticks, no tenant | `tests/unit/ui/test_ask_page.py` |
