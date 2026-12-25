# Requirements: tenant leak tests and ADR-0003 acceptance

## Business Goals
- One file proves, for every table that carries tenant-scoped row level security (RLS), that tenant A reads and writes zero rows of tenant B.
- A later task that adds a new tenant-owned table with RLS must add its own case to this file, or a test fails. The file enforces this itself; it does not rely on a reviewer noticing.
- ADR-0003 moves from `proposed` to `accepted`, with its PostgreSQL, Qdrant and Neo4j bullets corrected to match the code.

## Technical Constraints
- PostgreSQL, Alembic, SQLAlchemy, three roles (`lawbyai_owner`, `lawbyai_app`, `lawbyai_auth`). Tests run as `lawbyai_app` against a module-scoped scratch database at head.
- Six tables carry RLS today: `tenants`, `users`, `admin_action_audit`, `failed_tasks`, `answer`, `citation`. All six use the same policy expression: `tenant_id = nullif(current_setting('app.current_tenant', true), '')` (for `tenants`, the column is `id`).
- `legal_document` has no RLS and must never be tested as if it did. A row with no tenant is shared; a row with a tenant is private, and only `PostgreSQLStore`'s application-level guard enforces that (`tests/integration/plugins/test_postgres_tenant_guard.py`). `rejected_document` has no `tenant_id` column at all.
- The six tables do not all grant the same DML to `lawbyai_app`: `tenants` and `users` have full SELECT/INSERT/UPDATE/DELETE; `failed_tasks` has SELECT, INSERT and `UPDATE (state, retried_at)` only; `answer` has SELECT, INSERT, DELETE; `citation` and `admin_action_audit` have SELECT and INSERT only. A cross-tenant UPDATE or DELETE therefore either affects 0 rows (RLS filters it, when the grant exists) or raises a permission error (when the grant does not exist) — never the same outcome for both.
- This file does not duplicate the edge-case suites each table already has (`test_rls_hardening.py`, `test_failed_tasks.py`, `test_answer_store.py`, `test_postgres_tenant_guard.py`): no migration round trips, no `auth_lookup_user`, no retention/purge jobs, no application-level guard semantics.

## Edge Cases
- `answer` and `citation` have a composite foreign key (`tenant_id`, `answer_id`) → `answer (tenant_id, id)`. An insert with `citation.tenant_id` = A (passes RLS) but `answer_id` from a B answer must fail on that foreign key, not on RLS. The two failures have different messages (`row-level security` vs. `foreign key`) and must not be confused.
- No tenant ever set on the connection, and a tenant explicitly set to `''`, must behave the same: zero rows on every RLS table (the `nullif` in the policy expression treats both the same).
- A table-owner or superuser connection would bypass the proof even with FORCE RLS set, because FORCE only binds the table owner, not a role with `BYPASSRLS`. The suite asserts `current_user = 'lawbyai_app'` and `rolbypassrls = false` once, so a test run under the wrong role fails loudly instead of passing for the wrong reason.
- A dropped `FORCE ROW LEVEL SECURITY` or a deleted policy can still pass every behavioural read/write check if the test seed happens not to exercise the gap. The suite also reads `pg_class.relrowsecurity`/`relforcerowsecurity` and `pg_policies` directly for each of the six tables.

## Non-Goals
- New tenant-owned tables (their own task adds the policy and appends a case here).
- Qdrant leak tests.
- Fixing the application-level `legal_document` tenant guard (already covered elsewhere).
- A general RLS overhaul of the gaps CLAUDE.md separately tracks (`legal_document.tenant_id` index, `get_recent_changes` LIMIT, the RLS session hook's tenant source) — none of those are RLS gaps on a tenant-owned table, which is what this task's acceptance criteria cover.

## Success Metrics
- `tests/integration/test_tenant_leak.py` passes against the Docker integration stack.
- `docs/adr/0003-multi-tenancy.md` status is `accepted`; `docs/adr/index.md` and `docs/architecture.md` show the same status for ADR-0003; `docs/adr/0013-streamlit-authenticator.md` no longer claims leak tests are unbuilt.
