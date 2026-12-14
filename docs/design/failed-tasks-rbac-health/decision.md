# Decision: failed-task registry, page, RBAC wiring, Qdrant health

## Technical plan
- **Store.** `src/plugins/relational_db/failed_tasks.py`: `PostgresFailedTaskStore` mirrors `PostgresAnswerStore` (ADR-0014 direct integration, tenant from `get_current_tenant()` only, errors map to a safe error with operation and SQLSTATE). Methods: `record(task_id, task_name, args, error_class, reason_code)`, `list_failed(limit)`, `mark_requeued(id)`, `purge_expired`. Rejected: `src/storage/failed_tasks.py` named in the issue, because `src/storage` holds vector and lock code and every relational adapter lives in `plugins/relational_db`.
- **Migration.** New revision after the current head: table `failed_tasks` with CHECKs (task_name allowlist `fetch_document`, `reason_code` in `retries_exhausted`, `permanent`; `state` in `failed`, `requeued`; args size), FK to `tenants`, index on `(tenant_id, created_at DESC)`, forced RLS with one tenant-only policy, column-level UPDATE grant, `SECURITY DEFINER` purge function owned by `lawbyai_auth`. Downgrade drops function then table.
- **Handler.** Celery `task_failure` signal in `tasks/failures.py` (included in the app). It runs only when retries are over (`fetch_document` uses `autoretry_for` transient errors, `retry_backoff=True`, `max_retries=3`; a permanent error fails at once with `reason_code=permanent`). It reads the tenant from the task request header, builds the allowlisted args, and writes through the store inside the tenant context. A DB failure in the handler is logged and swallowed.
- **Beat.** A second beat entry runs the purge daily, as for answers.
- **View.** `src/ui/views/failed_tasks.py` with `require_admin()` first; nav entry admin-only in `app.py`. Re-run sends `app.send_task(FETCH_DOCUMENT, args=..., headers={"tenant_id": ...})` then `mark_requeued`. A service function `rerun(role, ...)` calls `check_privilege_escalation`.
- **RBAC.** `admin_only` in `ui/components/auth.py`; audit existing views; `tests/unit/ui/test_ui_rbac.py` drives each view with `AppTest`.
- **Health.** `probe_qdrant` uses `QdrantStore` readiness with the 2 s limit; added to `_default_probes`.

## DBA fixes (G1 round 1, all accepted)
1. Tenant leak: the handler validates the header first (str, 1 to 64 chars), sets the tenant context with a token and resets it in `finally`. Test: a failing task, then a no-tenant task in the same process, writes no row for the first tenant.
2. Double re-run: `mark_requeued` is `UPDATE ... SET state='requeued', retried_at=now() WHERE id=:id AND state='failed' RETURNING`; the page sends the task only when one row returns. CHECK `(state='failed' AND retried_at IS NULL) OR (state='requeued' AND retried_at IS NOT NULL)`.
3. `UNIQUE (task_id)` (a repeated signal writes one row, `ON CONFLICT DO NOTHING`). `error_class` CHECK `~ '^[A-Za-z_][A-Za-z0-9_.]{0,127}$'`. `args` is `jsonb` with CHECK object type and `octet_length(args::text) <= 4096`.
4. Purge as for answers: `GRANT SELECT (id, created_at), DELETE ON failed_tasks TO lawbyai_auth`, index `ix_failed_tasks_created_at`, function with `search_path=pg_catalog, pg_temp`, `lock_timeout`, batch cap 10000, retention floor 30; order create, REVOKE EXECUTE FROM PUBLIC, GRANT EXECUTE TO lawbyai_app, ALTER OWNER TO lawbyai_auth; copy the prerequisite check. `down_revision` is the current head `845ec83746a4`.
5. Downgrade: `SET LOCAL lock_timeout='5s'`, `SET LOCAL ROLE lawbyai_auth` to drop the function, `RESET ROLE`, revoke grants, drop the table. Losing registry rows on downgrade is accepted (they are re-creatable failure records) and stated in the migration docstring.
- Tenant precedence: the registry takes the tenant from the request header only. The UI never passes a `tenant_id` argument. A fetch queued with an argument and no header writes no registry row. A UI fetch with only the header still saves shared rows.
- Test uses a real Celery worker path, not eager mode (integration, CI only).

## Architect fixes (G1 round 1, all accepted)
- Retry set is exactly `(FetchTransportError,)` minus `RedirectNotAllowedError` (permanent): implemented as `autoretry_for=(FetchTransportError,)` with `dont_autoretry_for=(RedirectNotAllowedError,)`. Database `OperationalError` is not retried here (the store handles its own pool). Handler rule: the error is a `FetchTransportError` that is not a redirect error gives `retries_exhausted`; anything else gives `permanent`. The handler skips any task not named `fetch_document`.
- Header read: `sender.request.get("tenant_id")`, checked with `validate_tenant_id`, store call inside `tenant_context(...)` (token reset in `finally`). A missing or bad header writes nothing and logs one warning.
- Qdrant probe (issue 120, built before the review): `GET /readyz` over httpx with a 2 s timeout, no key sent, no redirects, `trust_env=False`. This avoids the `QdrantStore` timeout and compatibility check, and needs no change to `QdrantStore`. Accepted.
- `rerun` uses `require_admin_principal()` as the procedure writes do; `admin_only` raises `PrivilegeEscalationError` (a `PermissionError`).
- The stuck sweep and the ADR-0006 status change go to follow-up issues written with the cut reason.

## Cuts (follow-up issues)
- Stuck-task sweep: needs a running-task record (new data, task hooks). `stuck` is not in the CHECK, so no dead state.
- ADR-0006 `accepted`: own ADR PR.

## Detailed implementation (files)
`migrations/versions/<rev>_failed_tasks.py`, `src/plugins/relational_db/failed_tasks.py`, `src/plugins/relational_db/tenant_models.py` (row model), `src/tasks/failures.py`, `src/tasks/fetch.py` (retry options), `src/tasks/celery_app.py` (include, beat), `src/ui/views/failed_tasks.py`, `src/ui/app.py`, `src/ui/views/fetch.py` (tenant header), `src/ui/components/auth.py` (`admin_only`), `src/core/health.py`, tests for each plus `tests/integration/test_failed_tasks.py`.

## Alternatives considered
1. Store traceback and full args (issue text): rejected, personal data risk (DBA refinement of 2026-12-11).
2. Tenant as task argument: rejected for the UI queue call, because an argument makes the fetched documents tenant-owned and they must stay shared. The header carries the registry tenant only. The argument sets the document tenant and the header sets the registry tenant; the registry never reads the argument.
3. Shared rows with NULL tenant: rejected, the registry is per-tenant admin data.

## Known limits
- `lawbyai_app` can execute the purge function for rows older than the retention floor (same as answers).
- The tenant header is trusted as far as broker access is.
- Moving `_set_tenant_setting` to a shared `rls.py` is a follow-up refactor.
