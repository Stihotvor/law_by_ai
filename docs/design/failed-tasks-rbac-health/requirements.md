# Requirements: failed-task registry, failed-task page, RBAC wiring, Qdrant health

One PR delivers four board issues. Branch `feature/failed-tasks-rbac-health`.

## R1 Failed-task registry (issue 100)
- R1.1 A fetch task that ends in failure after its retries writes one row to `failed_tasks` for the tenant of the admin who queued it.
- R1.2 The row holds: task id, task name, allowlisted args (fetch: `source`, `external_id`, at most 4096 bytes), `error_class`, `reason_code`, `state`, `tenant_id` (NOT NULL), `created_at`, `retried_at`. No traceback and no message text (they can hold personal data).
- R1.3 `fetch_document` retries with exponential backoff and a bounded `max_retries` (default 3) on transient errors only.
- R1.4 A task with no tenant header writes nothing and logs one warning.
- R1.5 Forced tenant-only RLS. `lawbyai_app` can SELECT, INSERT, and UPDATE `state` and `retried_at`. No DELETE. Retention (30 days) runs through a `SECURITY DEFINER` function called by a daily beat task, as for answers.
- R1.6 Tenant leak test covers `failed_tasks`.
## R2 Failed-task page (issue 115)
- R2.1 Admin-only Streamlit view lists failed rows of the admin's own tenant, newest first, with a Re-run button per row in state `failed`.
- R2.2 Re-run sends the task with the stored args and the tenant header, then sets the state to `requeued` and `retried_at`. A user role sees no page and the re-run function raises `PermissionError`.
- R2.3 The fetch page sends the tenant header so its failures reach the registry.
## R3 RBAC wiring (issue 93)
- R3.1 `admin_only(...)` helper that raises `PermissionError` for a non-admin role.
- R3.2 Every write widget on every view is behind an admin check; a unit test per view proves a `user` role renders 0 write widgets and an admin renders them; anonymous gets the login form.
## R4 Qdrant in health (issue 120)
- R4.1 `health()` has a `qdrant` probe with the shared 2 s deadline; down gives `"qdrant": "down"` and status `degraded`.
- R4.2 Compose already has a qdrant healthcheck (verified), so no compose change.

## Out of scope
Stuck-task sweep (needs a record of running tasks, a data and scope decision), ADR-0006 status change (own `adr/` PR by project rule), bulk re-run, edit args, delete, Neo4j, alerting.
