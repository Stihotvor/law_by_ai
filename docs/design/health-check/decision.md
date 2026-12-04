# Decision: app-level health check

## Context
The compose healthchecks cover the Streamlit process only. The app does not check PostgreSQL and Redis. Requirements: `health()` never raises, each probe has a 2 s timeout, total under 3 s when a service hangs, no secret in output or logs, admin-only sidebar status cached for 10 s. See `requirements.md`.

## Options
- Path 1: injected `Probe` port, parallel probes, one shared 2 s deadline.
- Path 2: single sequential function with short-lived clients and a shared 2.8 s budget.

## Decision
Path 1, with four fixes from the architect review.
1. Redis client uses `retry=Retry(NoBackoff(), 0)` (no retry, and a test asserts it), `socket_connect_timeout=2`, `socket_timeout=2`.
2. PostgreSQL engine uses `NullPool`, `connect_args={"connect_timeout": 2, "options": "-c statement_timeout=2000"}`, then `SELECT 1`. `dispose()` runs in a `finally` block.
3. The probes build their own client and engine from `get_settings()`. They do not reuse `get_redis()` or `get_store()`. Those live in UI and plugin code, and the shared pool would risk exhaustion.
4. The mutation metric is dropped for this task. `[tool.mutmut]` stays unchanged. Line coverage of `src/core/health.py` is the gate.

The executor ends with `shutdown(wait=False, cancel_futures=True)`, never with a `with` block, because a `with` block waits for a hung thread and breaks the 3 s limit.
A failed probe logs the service name and the exception class only. No exception text goes to the return value or to a log line.
ADR-0010 gets a link to `src/core/health.py`.

The UI adapter is `src/ui/components/health_status.py`. It checks the admin role first and wraps `health()` in `st.cache_data(ttl=10)`.

## Consequences
- Each check opens a new connection (one handshake every 10 s per process). Accepted.
- A probe thread can stay alive after a DNS hang until the OS call returns. Bounded by the OS timeout. Accepted.
- A debug log record from a dependency (psycopg) can hold the host or error text when an operator sets that logger to DEBUG. The module sets no logger levels. This stays an operator setting. Accepted.
- The 2 s value is set in the library options and in the `wait` deadline. One shared constant keeps both equal.
- Adding a service later means adding one `Probe`.
- Follow-up: extend the mutmut scope to `src/core` (separate task).
