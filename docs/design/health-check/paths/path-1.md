# Path 1: hexagonal with injected probes

**Idea.** `core/health.py` owns a small `Probe` port (name plus a callable that raises on failure). `health(probes=None)` runs the probes in parallel under one shared 2 s deadline. Any failure maps to `down`. Streamlit stays in a thin UI adapter.

## Files
- `src/core/health.py`: `Probe` (frozen dataclass), `default_probes()`, `health()`, two private adapters for Postgres and Redis. No Streamlit import.
- `src/ui/components/health_status.py`: `render_health_sidebar()`. Admin check first, then a `st.cache_data(ttl=10)` wrapper around `health()`.
- `src/ui/app.py`: one call after `require_auth()`.
- `docs/adr/0010-health-checks.md`: add one link.
- `tests/unit/test_health.py`.

## Flow
1. Non-admin or anonymous user: the adapter returns early. `health()` is not called.
2. Admin: the cached wrapper calls `health()`. Reruns inside 10 s hit the cache.
3. `health()` submits each probe to a `ThreadPoolExecutor`, then calls `wait(timeout=2.0)` once. The deadline is shared.
4. A probe that finished without an exception is `up`. A probe that raised or is still pending is `down`. The log line holds only the service name and the exception class.
5. The executor shuts down with `wait=False, cancel_futures=True`. A last-resort `except Exception` returns all `down`.

## Timeouts
- Redis: `Redis.from_url(url, socket_connect_timeout=2, socket_timeout=2)`, then `ping()`, then `close()`.
- PostgreSQL: `create_engine(url, poolclass=NullPool, connect_args={"connect_timeout": 2})`, then `SELECT 1` after `SET LOCAL statement_timeout = 2000`. Then `dispose()`.
- The `wait` deadline is the backstop for a stuck DNS lookup.

## Tests
Inject fake probes: all up, one raising, unexpected exception type, hanging probe (assert return under 3 s), two hanging probes (assert parallel). Patch the adapters to assert the timeout arguments. Secret test with a known password. UI test for admin only and one call per 10 s.

## Effort and risk
Effort S. Risks: a leaked thread on a DNS hang, unverified psycopg option behaviour, easy mutants on the timeout constants.

## Gives up
Connection reuse (new handshake each 10 s). More structure than two checks need today.
