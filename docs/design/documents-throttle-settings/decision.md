# Decision: Documents list settings in Docker

## Problem
- The `app` service did not pass the three `DOCUMENTS_SEARCH_*` variables from `docker/.env`, so the stack always used the code defaults.
- No test checked the values that `src/ui/views/documents.py` gives to `ActorThrottle`.
- A malformed throttle setting raised out of the page script.

## Contract (checked against the code)

| Call | Inputs | Output | Errors |
|---|---|---|---|
| `Settings.documents_search_throttle_max_hits`, `..._window_s` | env, read on each access | `int` above 0 | `ValueError` for text, 0, a negative number or an empty value |
| `ActorThrottle(client, max_hits, window_s, prefix)` | positive numbers, checked by `Settings` only | limiter, no Redis call | none |
| `ActorThrottle.hit(actor_id)` | user id | `bool` | `RedisError` |

No signature changes.

## Decision
- Compose passes the three variables as bare keys, as it does for `USER_CREATE_MAX`. An unset variable stays unset, so the code default applies.
- `_check_throttle` catches `ValueError` next to `RedisError`. The page shows "Search unavailable. Try again later.", logs the class name only and makes no store call. The text of the timeout setting ("Search text is not valid.") is not reused, because the search text is not the cause.
- The unit tests compare the client, `max_hits`, `window_s` and the key prefix with the exact values.

## Not included
The statement timeout of `list_document_sources` is deferred to the index follow-up (owner decision, 2026-12-23).
