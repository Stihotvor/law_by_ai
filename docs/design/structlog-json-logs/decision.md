# Decision: JSON logs without personal data

## Problem
The app and the worker wrote plain text logs. The worker logged task arguments, results and error messages. Nothing removed emails, tenant ids or secrets, and no id linked the lines of one request.

## Decision
- One formatter for the whole process. Modules keep the standard `logging` calls. structlog renders each record as one JSON line on stderr.
- Values are removed in the formatter, so a new log call cannot forget it.
- `src/ui/app.py` calls `configure_logging()` and `bind_request_id()` at the start of each script run. The worker calls `configure_logging()` through the Celery signal `setup_logging`, so Celery installs no handler of its own.

## Contract (checked against the code)

| Call | Effect |
|---|---|
| `configure_logging(level=INFO)` | Adds one handler to the root logger. A second call adds nothing. Console handlers that Streamlit puts on its own loggers get the same formatter. |
| `bind_request_id()` | Clears the bound context and binds a new `request_id`. |
| `bind_task_id(id)`, `unbind_task_id()` | Bound to the Celery signals `task_prerun` and `task_postrun`. |
| `hash_tenant_id(id)` | First 12 hex characters of the SHA-256. Telemetry reuses it. |

| Value | In the log |
|---|---|
| Email address | `***@example.com` |
| Text typed in the email field that is not an address | `[redacted]` |
| `tenant_id`, as a field or as `tenant_id=...` in text | 12-character hash |
| Fields `query`, `question`, `content` | dropped |
| Password, key and token fields, `Bearer` values, values of the secret environment variables | `[redacted]` |
| Exception | class names and stack frames, without the message |
| Celery arguments and results | `[redacted]` |
| `httpx` lines below WARNING | not logged, because they hold full URLs |

## Limits
- Free text in a message is not recognised. The rule for authors is in `src/core/observability/README.md`.
- The tenant hash has no key, so a person who knows a tenant id can compute it.
- User ids stay in the audit events and in the throttle warning. They are random ids, and an audit line without the actor has no use. This is an assumed owner decision.
- The status fragment of the fetch page runs without `app.py`, so its lines have no `request_id`.
- Start banners of Streamlit and Celery are printed, not logged, and stay plain text. The `init` and seed programs keep their text output.

## Alternatives
- Replace each `logging` call with structlog: a large change with no gain, and library logs would still need the formatter.
- Keep exception messages: a database error message holds the statement parameters, which can be document text.
