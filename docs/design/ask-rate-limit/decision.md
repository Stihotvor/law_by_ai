# Decision: question quota per user on the Ask page

## Problem
A signed-in user can send questions without a limit. Each one builds an LLM client, runs the
retrieval, can make a paid model call and writes an `answer` row.

## Decision
- A quota per user in Redis (Valkey), with the existing `ActorThrottle` (option 2 of the issue).
- Default 20 questions per user in 3600 seconds: `ASK_QUESTIONS_MAX`, `ASK_QUESTIONS_WINDOW_SECONDS`.
- Fail closed: a limiter error refuses the question, as user creation does.
- `max_chars` on the question box, equal to `MAX_QUESTION_LENGTH` (`core.answers`). It is a help
  for the reader only. The agent still checks the length on the server.

**Owner decision assumed**, not confirmed by the owner in the issue: the number 20, the window,
Redis as the place, and fail closed.

## Alternatives
- Cooldown in the session state. Rejected: a new session or a script skips it.
- Also a cap of stored answers per user. Rejected for now: the quota already limits the growth
  (at most 480 rows per user and day), and the daily purge deletes old rows.

## Contract (checked against the code)
| Call | Input | Output | Errors |
| --- | --- | --- | --- |
| `ActorThrottle.hit(actor_id)` | `str(user["id"])` of the session user | `True` allow, `False` refuse | `RedisError` |
| `Settings.ask_questions_*` | environment | positive integer | `ValueError` for a bad value |

| Outcome | Page | Log |
| --- | --- | --- |
| allow | the agent runs, the answer is saved | none |
| refuse | "Too many questions in a short time. Try again later.", then stop | WARNING with the user id |
| any error | "Questions are not available now. Try again later.", then stop | ERROR with the class name |

The key is `ask:question:<user id>`. It holds a count and no text. User ids are unique across
tenants, so the key needs no tenant.

## Rules
- The check runs before the page builds the answer store, so a refused run makes no agent call
  and no store call. The history comes back on the next run of the page.
- A blank question and a plain rerun do not count. A question counts also when the agent fails
  or refuses it, because the retrieval or the model call has a cost.
- `INCR` is atomic, so parallel sessions cannot pass the limit.

## Known limits
- The window is fixed. It starts at the first question, so a user can send up to 40 questions
  around the end of a window.
- Valkey keeps no data on disk. A restart resets the counts.

## QA cases
| Case | Test |
| --- | --- |
| Over the limit: message, no agent, no store call | `test_over_the_quota_shows_the_message_and_calls_no_agent_and_no_store` |
| Two sessions share the quota, another user does not | `test_quota_is_per_user_and_not_per_session` |
| The same with a live Valkey, and the key expires | `tests/integration/test_ask_rate_limit.py` |
| Redis error refuses the question | `test_redis_error_fails_closed`, `test_unreachable_valkey_refuses_the_question` |
| Blank question does not count | `test_blank_question_and_plain_rerun_do_not_count` |
| Length cap on the question box | `test_question_box_has_the_length_cap` |
