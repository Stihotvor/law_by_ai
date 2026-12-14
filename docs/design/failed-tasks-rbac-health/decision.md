# Decision: failed-task registry, page, RBAC wiring, Qdrant health

## Technical plan
- **Store.** `src/plugins/relational_db/failed_tasks.py`: `PostgresFailedTaskStore` mirrors `PostgresAnswerStore` (ADR-0014 direct integration, tenant from `get_current_tenant()` only, errors map to a safe error with operation and SQLSTATE). Methods: `record(task_id, task_name, args, error_class, reason_code)`, `list_failed(limit)`, `mark_requeued(id)`, `purge_expired`. Rejected: `src/storage/failed_tasks.py` named in the issue, because `src/storage` holds vector and lock code and every relational adapter lives in `plugins/relational_db`.
- **Migration.** New revision after the current head: table `failed_tasks` with CHECKs (task_name allowlist `fetch_document`, `reason_code` in `retries_exhausted`, `permanent`; `state` in `failed`, `requeued`; args size), FK to `tenants`, index on `(tenant_id, created_at DESC)`, forced RLS with one tenant-only policy, column-level UPDATE grant, `SECURITY DEFINER` purge function owned by `lawbyai_auth`. Downgrade drops function then table.
- **Handler.** Celery `task_failure` signal in `tasks/failures.py` (included in the app). It runs only when retries are over (`fetch_document` uses `autoretry_for` transient errors, `retry_backoff=True`, `max_retries=3`; a permanent error fails at once with `reason_code=permanent`). It reads the tenant from the task request header, builds the allowlisted args, and writes through the store inside the tenant context. A DB failure in the handler is logged and swallowed.
- **Beat.** A second beat entry runs the purge daily, as for answers.
- **View.** `src/ui/views/failed_tasks.py` with `require_admin()` first; nav entry admin-only in `app.py`. Re-run sends `app.send_task(FETCH_DOCUMENT, args=..., headers={"tenant_id": ...})` then `mark_requeued`. A service function `rerun(role, ...)` calls `check_privilege_escalation`.
- **RBAC.** `admin_only` in `ui/components/auth.py`; audit existing views; `tests/unit/ui/test_ui_rbac.py` drives each view with `AppTest`.
- **Health.** `probe_qdrant` uses `QdrantStore` readiness with the 2 s limit; added to `_default_probes`.

## Cuts (follow-up issues)
- Stuck-task sweep: needs a running-task record (new data, task hooks). `stuck` is not in the CHECK, so no dead state.
- ADR-0006 `accepted`: own ADR PR.

## Detailed implementation (files)
`migrations/versions/<rev>_failed_tasks.py`, `src/plugins/relational_db/failed_tasks.py`, `src/plugins/relational_db/tenant_models.py` (row model), `src/tasks/failures.py`, `src/tasks/fetch.py` (retry options), `src/tasks/celery_app.py` (include, beat), `src/ui/views/failed_tasks.py`, `src/ui/app.py`, `src/ui/views/fetch.py` (tenant header), `src/ui/components/auth.py` (`admin_only`), `src/core/health.py`, tests for each plus `tests/integration/test_failed_tasks.py`.

## Alternatives considered
1. Store traceback and full args (issue text): rejected, personal data risk (DBA refinement of 2026-12-11).
2. Tenant as task argument: rejected, the fetch signature must not change; header used.
3. Shared rows with NULL tenant: rejected, the registry is per-tenant admin data.
