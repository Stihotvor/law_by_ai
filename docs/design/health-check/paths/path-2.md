# Path 2: single function with short-lived clients

**Idea.** `core/health.py` holds one `health()` function and two private helpers. It builds a short-lived Redis client and a short-lived engine per call. It probes one after the other. `app.py` wraps the call in `st.cache_data(ttl=10)` inline.

## Files
- `src/core/health.py`: `health()` and private helpers. No Streamlit import.
- `src/ui/app.py`: wrapper and sidebar line inside the admin check.
- `docs/adr/0010-health-checks.md`: add one link.
- `tests/unit/test_health.py`.

## Flow
1. Admin only: the cached wrapper calls `health()`.
2. Redis probe: `Redis.from_url` with short timeouts, `ping()`, `close()`.
3. Postgres probe: `create_engine(NullPool, connect_args={"connect_timeout": 1, ...})`, `SELECT 1`, `dispose()`.
4. Return `{postgres, redis, status}`. One outer `except Exception`.

## Timeouts
Probes run in sequence. With 2 s each the total is 4 s, which breaks the requirement of under 3 s. This path uses a shared 2.8 s budget and about 1.4 s per probe. libpq `connect_timeout` takes whole seconds. A stuck DNS lookup is not bounded.

## Tests
Patch `Redis.from_url` and `create_engine`. Cases: all up, Redis error, Postgres error, unexpected exception, secret test, timing test with a fake clock.

## Effort and risk
Effort S, about 60 lines. Risks: contradicts the 2 s per-probe and parallel requirements, the 3 s bound is soft, the first probe can starve the second.

## Gives up
Parallelism, the full 2 s per probe, a hard time cap.
