# Requirements: app-level health check

## Business Goals
- An admin sees at a glance whether PostgreSQL and Redis answer, without `docker inspect`. This serves the health-check ADR (proposed) and the observability item of the MVP.
- Now, because the compose healthchecks cover only the Streamlit process (`/_stcore/health`), not its two dependencies.
- Decided: admin-only sidebar status in the Streamlit app. Normal users see nothing.

## Technical Constraints
- Module `src/core/health.py` with `health()`. Import: `from core.health import health`. No Streamlit import in `core`.
- Probes: PostgreSQL `SELECT 1`, Redis `PING`. Each probe has a 2 s timeout.
- Return value: `{"postgres": "up"|"down", "redis": "up"|"down", "status": "ok"|"degraded"}`. `status` is `ok` only when both are `up`.
- Build a dedicated Redis client and a `NullPool` engine from `get_settings()`. Do not reuse `get_redis()` or `get_store()`. Add no new dependency.
- UI: sidebar line for admins only, result cached 10 s per process.
- Out of scope: compose changes, Qdrant check, metrics, public endpoint, ADR status change.
- ADR-0010 gets a link to `src/core/health.py`. Nothing else changes in the ADR.
- Quality gate: ruff check, ruff format --check, pyright, pytest. Coverage gate stays at 88%.

## Edge Cases
- Redis down: `health()` returns `redis: down` and `status: degraded` in less than 3 s.
- Both down: both `down`, `status: degraded`, total time under 3 s because probes run in parallel.
- Probe hangs (no reply): the 2 s timeout ends the probe. The result is `down`.
- Unexpected exception type from a client: result is `down`, never an exception to the caller.
- Non-admin or anonymous user: the sidebar line does not render and `health()` is not called.
- Several Streamlit reruns inside 10 s: at most one probe pair runs.

## Failure Modes
- `health()` never raises. Any probe error maps to `down`.
- Output holds no DSN, password, user name or host name. This applies to the return value, to log lines and to exception text. A test checks this with a URL that holds a known secret.
- A failed probe logs the service name and the exception class only.
- If a service is down, the admin sees `degraded` with the name of the service. The rest of the app keeps working.
- The health check must not exhaust the PostgreSQL pool. It uses one short connection and releases it.

## Success Metrics
- Unit tests: 4 scenarios from the issue pass (all up, Redis down, no secrets, ADR link).
- `health()` returns in under 3 s when one service does not answer (2 s timeout).
- Both probes down: total under 3 s (not 4 s).
- 100% line coverage of `src/core/health.py`.
- At most 1 probe pair per 10 s per process in the UI.
- Mutation testing is out of scope here. The mutmut scope covers only `src/agents/fetch/`.
