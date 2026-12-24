# Decision: erase the stored data of a user

## Problem
Answers and checklist progress expire after the retention period. Nobody can erase them earlier.

## Owner decisions
- A user erases their own data. A tenant admin erases the data of any user of the tenant.
- Whole-tenant erasure is a proposal here. It is not built.

## Decision
- Two store calls in `UserStoreMixin` delete the answers (citations cascade) and the ticks of
  one user, and append one audit row, in one transaction.
- The Users page has the button "Erase data" per user. The Ask page has the section "Your data"
  with "Erase my data". Both ask for a second click.
  The admin also types their own password (design record `admin-step-up`).
- `admin_action_audit` gets the action name `erase_user_data` (migration `c7e2b95a4d18`). When
  actor and target are equal, the user erased their own data.

## Contract (checked against the code)
| Call | Input | Output | Errors |
| --- | --- | --- | --- |
| `UserService.erase_user_data(user_id, admin_password)` | tenant and admin principal from the context | `True` if data existed | `PrincipalRequiredError`, `StepUpFailedError`, `StepUpThrottledError`, `UserNotFoundError`, `RedisError`, database errors unmapped |
| `erase_own_data(repo)` | tenant and principal from the context, no user id | the same | `PrincipalRequiredError`, database errors unmapped |
| `UserRepository.erase_user_data(user_id, actor_id)` | | the same | the same, in the check order of the port |
| `UserRepository.erase_own_data(email)` | normalised email of the principal | the same | `PrincipalRequiredError` (no tenant, or no active user) |

## Rules
- A user cannot name another user: the own-data call takes no id. The admin call checks the
  admin row in the database, so a wrong role in the principal is not enough.
- The user row is locked `FOR UPDATE`. An answer or tick that is being saved holds a key share
  lock on that row (foreign key), so the erasure waits for it and deletes it too.
- The target can be inactive. The account stays: this erases data, it does not delete the user.
- The audit row holds the tenant, the actor id, the action, the target id and the time. An erasure that
  found nothing writes no row, as the other admin actions do.
- After an own erasure the page also drops the checklist that the session still holds.

## Alternatives
- A separate erasure store. Rejected: it would copy the actor locks and the audit insert.
- Two action names, for own and admin erasure. Rejected: actor and target already say it.
- Delete the user row. Rejected: the owner asked for the data, and the audit needs the id.

## Known limits
- A question that is being answered during the erasure is saved after it. The user can erase again.
- Another open browser session shows its last checklist until its next question or login.
- Backups and database logs are not touched. App logs hold user ids and class names, no questions.
- The quota counter in Redis holds the user id and a number. It expires after the window.
- A tick that replaces an older revision locks its row before the user row. Against an erasure at
  the same moment PostgreSQL can stop one of the two as a deadlock. Nothing is then half done,
  the page shows the error, and the user repeats the action.

## Proposal: erase a whole tenant (not built, needs an owner decision)
- Who: an operator with shell access, not a tenant admin. A wrong click would remove the data
  of every user, and no screen can bring it back.
- What: a script `scripts/erase_tenant.py --tenant <id> --confirm <tenant name>`. It runs as
  `lawbyai_owner` with `app.current_tenant` set, so forced RLS limits it to that tenant.
- Order in one transaction: `answer` (citations cascade), `procedure_progress`, `failed_tasks`,
  then, only with `--delete-users`, `users` and `tenants`. The last-admin trigger needs
  `app.skip_last_admin_check` for that step, which only the owner can use.
- Outside PostgreSQL: the points of the tenant in Qdrant, its nodes in Memgraph and its private
  documents (`legal_document.tenant_id`). These stores share no transaction with PostgreSQL, so
  the script erases them first and can run again after a failure.
- Record: one audit row with the action `erase_tenant_data` and no content.

Questions for the owner:
1. Does "tenant erasure" keep the users and the tenant, or does it end the contract and remove them?
2. How long do the audit rows of an erased tenant stay?
3. Who may request it, and is there a waiting period before the script runs?

## QA cases
| Case | Test |
| --- | --- |
| Nothing of the user is left, others and other tenants keep their rows | `test_user_erases_own_data_only`, `test_admin_erases_another_user_only` |
| A wrong admin password erases nothing | `test_wrong_admin_password_erases_nothing`, `test_service_step_up.py` |
| A user cannot erase another user | `test_user_cannot_erase_another_user`, `test_own_erasure_cannot_name_another_user` |
| An admin cannot reach another tenant | `test_admin_cannot_erase_a_user_of_another_tenant` |
| The audit row holds no content | `test_audit_names_actor_and_target_and_holds_no_content` |
| An answer saved at the same time | `test_an_answer_saved_at_the_same_time_is_erased` |
| Upgrade, downgrade, and downgrade with an erasure row | `test_downgrade_is_refused_with_an_erasure_row_and_passes_without` |
| Second click, cancel, failure text, next user of the browser | `tests/unit/ui/test_ask_page.py`, `tests/unit/ui/test_users_page.py` |
| Both flows in the browser | `tests/e2e/test_ask.py`, `tests/e2e/test_users_page.py` |
