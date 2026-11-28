# Requirements: answer-persistence

Source: the task "persistence for answers and citations". Facts come from `src/core/citations.py`, `src/core/notices.py`, `src/core/security/tenant.py`, `src/plugins/relational_db/{postgres,procedures,user_store,tenant_models}.py`, `migrations/versions/*`, `docker/initdb/00-roles.sh`, ADR-0003, ADR-0006, ADR-0008, ADR-0015 and the design record `citations-confidence` (checked 2026-11-28). The DBA review of 2026-11-28 is applied.

The owner gave no answers in this stage. The architect picked each default below. Each default is marked `Assumption:` and the owner can change it at the design gate.

## Business Goals
- A user sees the answers that the system gave to the user before, with the same citations, confidence scores, source links and notice. Today the system stores no answer.
- ADR-0008 (accepted) defers persistence of `Citation` "until answers are stored". This task is that step. `Citation`, `Answer` and `NoReliableAnswer` stay frozen value objects in `src/core/citations.py`.
- The task brief asks for a parent `answer` table and a child `citation` table.
- A stored answer is a record of what the user saw. The system never changes a stored answer.
- Answers hold personal data (the question of the user). The tenant must be able to erase it, and old answers must expire.
- Assumption: the stored row keeps the question text. An answer without its question has no use in a history view.
- Non-goals: UI history page, LLM answer text (no agent writes it yet), search over answers, feedback on answers, backups and log erasure.

## Technical Constraints
- PostgreSQL 18, SQLAlchemy, Alembic. One migration after head `11728fef4f4a`. No new dependency. No new service (4-6 GB RAM budget).
- Answers are always per tenant: `tenant_id` NOT NULL, no shared (`NULL`) rows (ADR-0003).
- RLS is ENABLE and FORCE on every new table. Each policy matches only `tenant_id = nullif(current_setting('app.current_tenant', true), '')`. An empty setting matches nothing.
- A child `citation` row has the same `tenant_id` as its parent `answer` row. A composite foreign key proves it (DBA note from `citations-confidence`).
- A `SECURITY DEFINER` function is used only for a cross-tenant operation (the retention purge), as `public.auth_lookup_user` in `b7e2d41c9a30`. It is owned by `lawbyai_auth` (NOLOGIN, BYPASSRLS), because `lawbyai_owner` is NOBYPASSRLS and a migration cannot create a role.
- The purge deletes in batches (default 1000, 1 to 10000 rows per call), one transaction per call, so it never holds long locks.
- The RLS session hook sets `app.current_tenant` from `get_current_tenant()`, not from a method argument (open gap in CLAUDE.md). So the answer store takes no tenant argument. It reads the tenant from the context once per call.
- `lawbyai_app` gets no UPDATE and no TRUNCATE on the new tables.
- Layering follows `procedure-kb`: port and models in `src/core/`, SQL adapter in `src/plugins/relational_db/`, ORM tables in `src/data/models.py`. The ORM tables declare the same constraint and index names as the migration, so the `compare_metadata` test passes.
- Assumption: retention is 90 days by default, set by `ANSWER_RETENTION_DAYS` (30 to 3650). The purge function refuses less than 30 days.
- Assumption: a Celery beat entry runs the purge once a day, inside the existing worker (`--beat`).

## Edge Cases
- A save with no tenant in the context: `PrincipalRequiredError`. Nothing is written.
- A `NoReliableAnswer` with 0 closest sources: the store saves it with 0 citation rows.
- An `Answer` with 0 citations, or a result with more than 100 citations: `ValueError` (ADR-0015: every answer rests on sources).
- An empty or whitespace question, or a question longer than 4000 characters: `ValueError`. Nothing is written.
- A quote over 4000 characters, a `law`, `article` or `paragraph` over 200 characters, or a notice over 2000 characters: `ValueError`. The database has the same caps as CHECKs.
- A `user_id` that belongs to another tenant: the composite foreign key rejects the row. The store raises `AnswerStoreError`.
- A read of an answer id of another tenant: the store returns `None`, as for a missing id.
- An erase in a tenant with no answers: returns 0.
- A purge with retention below 30 days, or a batch outside 1 to 10000: the function raises SQLSTATE 22023. Nothing is deleted.
- More expired rows than one batch: the purge task calls the function again until a call deletes fewer rows than the batch, up to a hard cap of 1000 calls.
- A cited `document_id` that is later rejected or deleted: the citation keeps its copy (no foreign key to `legal_document`).
- The notice text changes after legal review: old rows keep the text that the user saw.
- A future hard delete of a user or a tenant: the NO ACTION foreign keys block it until the answers of that user or tenant are erased.

## Failure Modes
- A save fails in the middle: the answer and its citations are written in one transaction. A failure leaves no partial answer.
- A bug in app code sets a wrong tenant on insert: the RLS `WITH CHECK` rejects the row.
- An app code path with no tenant: it reads 0 rows and cannot insert, update or delete.
- A purge run fails or reaches the call cap: the next daily run deletes the rest. A late purge keeps data longer. A log line shows the deleted count and a warning shows that the cap was reached.
- Any app code path can call the purge, because `lawbyai_app` has EXECUTE. The 30-day floor in the function limits the damage: such a call can only delete answers older than 30 days.
- A downgrade on a database that holds answers: the migration stops with an error and drops nothing. Because of FORCE RLS, the owner check must turn FORCE off in the same transaction before it counts rows.
- A DB error: the store raises `AnswerStoreError` with the operation name and the SQLSTATE only. The DB error is not chained and not logged, because its DETAIL can hold question text or a quote.

## Success Metrics
- 100 % of the tenant leak tests in the decision pass on real PostgreSQL (docker, as `lawbyai_app`): 0 cross-tenant rows read, written or deleted.
- Catalog test: 2 of 2 tables have `relrowsecurity` and `relforcerowsecurity` true, and each has exactly 1 policy with the exact tenant-only expression.
- Privilege test: `lawbyai_app` gets a permission error on UPDATE and TRUNCATE of both tables. The purge function ACL is exactly `{lawbyai_auth=X/lawbyai_auth,lawbyai_app=X/lawbyai_auth}`.
- Purge test: rows older than the retention are deleted in 2 of 2 tenants, and 100 % of newer rows stay. With 2500 expired rows and a batch of 1000, one function call deletes exactly 1000 rows, and the task deletes all 2500 in 3 calls.
- A save and a read of one answer with 10 citations each take under 100 ms (integration test).
- Line coverage of the new `src/core/` module is 100 % in unit tests. Diff coverage meets the CONTRIBUTING.md gate.
- Quality gate: ruff check, ruff format --check, pyright, pytest all pass with 0 errors.
