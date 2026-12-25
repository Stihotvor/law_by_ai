# Decision: step-up password for every admin action on the Users page

## Requirements
- R1. Create, deactivate, activate, set role and reset password each need the acting admin's own password.
- R2. A wrong password blocks the action and changes nothing.
- R3. Failed attempts are limited. A Redis failure in the limiter blocks the action.
- R4. Two actions on one user at the same time end without a lost change. A deadlock is handled or documented.

Non-goals: mail notices, new settings for the limit.

## Design
`UserService` owns the check, not the page. Each action method has a required keyword argument `admin_password`, so a new caller cannot forget it.

Order in every action: actor check, step-up, then the rules that the action had before.

Step-up:
1. Count the attempt in Redis (`user:stepup:<actor id>`). Over the limit gives `StepUpThrottledError`, also for the right password.
2. Read the password hash of the actor. No active admin row gives `PrincipalRequiredError`.
3. Compare with bcrypt. A mismatch gives `StepUpFailedError`.
4. Clear the count.

The count goes up before the check, so parallel guesses cannot pass the limit. The limit uses the login values (`LOGIN_MAX_FAILURES`, `LOGIN_WINDOW_SECONDS`): both guard the same secret. One count covers all five actions.

The page has one "Your password" field in the create form and one in the confirm panel. Activate now opens a panel too. The page refuses an empty field without a service call, so it does not use up an attempt. A wrong password keeps the panel open. The fields are empty after each submit.

## Contract
| Call | Input | Output | Errors |
|---|---|---|---|
| `UserService.create_user(email, password, role, name, *, admin_password)` | own password as plain text | `UserRecord` | `StepUpThrottledError`, `StepUpFailedError`, `RedisError`, and the errors it had |
| `deactivate_user`, `activate_user`, `set_role`, `reset_password` | the same new keyword | as before | the same new errors |
| `UserRepository.admin_password_hash(user_id)` | id of the actor | bcrypt hash, or `None` when the row is not an active admin of the current tenant | none of its own |
| `StepUpLimiter.hit(actor_id)`, `reset(actor_id)` | id of the actor | `bool`, `None` | `RedisError` |

`check_password` returns `False` for every input that bcrypt refuses (for example over 72 bytes), so the password needs no other check.

`UserService(repo, limiter, reset_limiter, step_up_limiter)`: the fourth argument is required.

## Deadlock found by the race test
`reset_password` and `activate_user` lock the actor and the target in one statement in id order. `deactivate_user` and `set_role` locked the actor first and then the target. When the target id sorts before the actor id, reset against deactivate failed with SQLSTATE 40P01 (seen in the test before the fix).

`deactivate_user` and `set_role` on a user with role `user` now use the same ordered statement (`_lock_actor_and_target`). An admin target still takes the ordered pass over all admins. All locks are now in id order.

Cost: the actor row is locked `FOR UPDATE` and not `FOR SHARE`, so two actions of the same admin queue. They are short transactions.

Still open and accepted: a role read that is out of date when the lock is taken (the target became an admin in between) can still meet the lock pass of the last-admin trigger in another order. The page then shows the database error text.

## Alternatives
- Check in the page only: another caller of the service could skip it. Not chosen.
- A "recently confirmed" window of some minutes: fewer prompts, but the owner decision asks for the password before each action. Not chosen.
- Retry on 40P01: hides the lock order defect. Not chosen.

## QA
| Case | Test |
|---|---|
| Wrong password, each action, no write | `test_service_step_up.py`, `test_user_service.py::test_wrong_own_password_changes_nothing` |
| Limit reached, right password refused | the same files |
| Redis failure in count or clear blocks | `test_service_step_up.py::test_redis_failure_blocks_the_action` |
| Two resets at once, reset against deactivate (20 runs, both id orders) | `test_user_action_races.py` |
| Browser: wrong password, then right password | `tests/e2e/test_users_page.py` |
