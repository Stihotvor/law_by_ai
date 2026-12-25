# Decision: tenant leak tests and ADR-0003 acceptance

## Context
Issue #103 asked for one new test file and the ADR-0003 status flip. Its own table list (notes, state, failed_tasks, procedure_progress) was stale: those first three do not exist, and `answer`/`citation` landed with RLS after the issue was filed. The solution-architect and the dba reviewed the design before any test code was written.

## Decision
The solution-architect and the dba reviewed the design. Both agree on the points below.

### Scope: six tables, not the issue's original list
- `tenants`, `users`, `admin_action_audit`, `failed_tasks`, `answer`, `citation` — every table the schema currently grants tenant-scoped RLS, confirmed by reading each table's migration and grants directly, not by trusting the issue text.
- `legal_document` is excluded from the six-table loop (it has no RLS by design) and gets its own two cases: no row in `pg_policies`, and tenant A and tenant B both read a shared (NULL-tenant) row.
- A completeness test reads `pg_class`/`pg_attribute` for every `public` table with a `tenant_id` column, plus `tenants`, minus `legal_document`, and asserts that set equals the six tables above. This is what makes "a later task must add its case here" enforced rather than a comment.

### Depth: thin canonical file, not a duplicate edge-case suite
- One case per table: read isolation (own row seen, foreign row not), write isolation (UPDATE/DELETE of a foreign row, per the outcome table below), insert rejection (RLS WITH CHECK). Plus one schema check (RLS enabled, forced, policy present) and one role-identity check, both read from the catalog rather than inferred from behaviour — a dropped FORCE or a connection as the wrong role must fail loudly, not pass by accident.
- Migration round trips, `auth_lookup_user`, retention/purge jobs, and the application-level `legal_document` guard stay in their existing files. This file does not re-test them.
- The no-tenant-set and empty-string-tenant cases are each one test parametrized over the six tables, not six repeats of the same assertion — the tables share one policy expression, so repeating it six times over proves nothing extra.

### Outcome per table (UPDATE / DELETE of a foreign row)
Grants as of migrations `b7e2d41c9a30`, `c4a91e7f2b58`, `b7d2e4f9a613`, `e5a3c91d7b24`, confirmed by reading each migration's GRANT/REVOKE statements:

| Table | UPDATE | DELETE |
|---|---|---|
| `tenants` | 0 rows (full grant, RLS filters) | 0 rows (full grant, RLS filters) |
| `users` | 0 rows (full grant, RLS filters) | 0 rows (full grant, RLS filters) |
| `admin_action_audit` | permission denied (no grant) | permission denied (no grant) |
| `failed_tasks` | 0 rows (`UPDATE (state, retried_at)` granted, RLS filters) | permission denied (no grant) |
| `answer` | permission denied (no grant) | 0 rows (DELETE granted, RLS filters) |
| `citation` | permission denied (no grant) | permission denied (no grant) |

A filtered UPDATE/DELETE succeeds with zero affected rows -- no error at all. It is RLS-rejected inserts and permission-denied errors that share the same SQLSTATE (42501), so the test asserts on the error message text (`row-level security` vs. `permission denied`), never on SQLSTATE alone.

### Citation foreign key, separate from the RLS case
- `citation.tenant_id` = B and `answer_id` = B's answer, run as tenant A: rejected by RLS (the ordinary case).
- `citation.tenant_id` = A (passes RLS) and `answer_id` = B's answer: rejected by the composite foreign key `(tenant_id, answer_id) → answer (tenant_id, id)`, not by RLS. This is the one case a same-table RLS check alone would miss, so it gets its own test and its own assertion (`foreign key`, not `row-level security`).

### Contract section: not applicable
This issue adds no production code path and no new call signature — tests and four documentation edits only. The issue text records this explicitly so CodeRabbit's issue/PR comparison does not flag a missing contract.

### ADR-0003: wording fixes, not new decisions
ADR-0003 already named Qdrant and Neo4j (the issue's "Chroma/Memgraph" claim was stale). Two of its three enforcement bullets did not match the code and needed correcting before acceptance, together with the status flip:
- PostgreSQL bullet now states the `legal_document` shared/private split and that only `PostgreSQLStore` enforces the private case — this records the tenant-read-guard decision the owner already accepted on 2026-11-18, not a new one.
- Qdrant bullet now matches `docs/architecture.md`'s one-shared-collection design (a later task builds it).
- Neo4j bullet gets "(planned, not built)" appended; the subgraph-per-tenant decision itself is unchanged.

`docs/adr/index.md` and the ADR-0003 row of `docs/architecture.md` move to `Accepted`. `docs/adr/0013-streamlit-authenticator.md`'s "Cross-tenant leak tests are not built yet" line is corrected, since it is now false. `CLAUDE.md`'s ADR-status summary line is corrected in the same step (ADR-0003 and ADR-0008 accepted, ADR-0004 superseded by ADR-0013), since it was already wrong on ADR-0008 and ADR-0004 independently of this task.

## Consequences
- The test file grows by one case per future tenant-owned RLS table; the completeness test forces that, rather than relying on a reviewer to notice a missing case.
- CLAUDE.md's broader "open tenant gaps" paragraph (the `legal_document` index, `get_recent_changes` LIMIT, the RLS session hook's tenant source) is untouched — none of it is in scope for this issue, and fixing it would be a general RLS overhaul this task explicitly excludes.
