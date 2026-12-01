# Path 1: normalized relational (parent `answer`, child `citation`)

> Note: the selected contract is in `../decision.md`. This sketch is superseded: its `save` return and `get(answer_id)` signatures are stale.

Core idea: one `answer` row per saved result and one `citation` row per cited source, written in one transaction. Both tables carry `tenant_id`, with FORCE RLS. A composite foreign key makes the database prove that the child tenant equals the parent tenant.

## Structure
- `src/core/`: port `AnswerStore` (Protocol), frozen `StoredAnswer`, `AnswerStoreError`, validation. No I/O.
- `src/data/models.py`: ORM `AnswerRow`, `CitationRow`.
- `src/plugins/relational_db/`: SQL adapter. The RLS hook sets the tenant.
- One Alembic migration after `11728fef4f4a`.
- A daily Celery task calls `public.purge_answers(days)`. Setting `ANSWER_RETENTION_DAYS` (default 90, 1..3650).

## Columns
- `answer`: `id` uuid PK, `tenant_id` NOT NULL FK `tenants(id)`, `user_id` NOT NULL, `question` text, `kind` (`answer` or `no_reliable`), `confidence` float NULL (NULL for a refusal), `notice` text (copy of what the user saw), `created_at` timestamptz default now().
- `citation`: `answer_id` uuid, `tenant_id`, `position` smallint (0-based), `source_url` varchar(1024) (= `MAX_URL_LENGTH`), `quote` text, `confidence` float, `law`, `article`, `paragraph` NULL, `document_id` NULL (no FK, the copy survives a deletion of the legal document).

## Constraints
- `answer`: UNIQUE `(tenant_id, id)` as FK target. FK `(tenant_id, user_id)` to `users(tenant_id, id)`, which needs a new UNIQUE `(tenant_id, id)` on `users`.
- `citation`: PK `(answer_id, position)`. FK `(tenant_id, answer_id)` to `answer(tenant_id, id)` ON DELETE CASCADE.
- CHECKs: confidence in [0, 1] on both tables, `kind` list, question 1..4000 characters and not blank, `position >= 0`, `kind = 'answer'` implies confidence NOT NULL.
- RLS: ENABLE and FORCE on both tables. One policy each, `<table>_isolation`, USING and WITH CHECK `tenant_id = nullif(current_setting('app.current_tenant', true), '')`.
- An `Answer` with 0 citations is rejected in the port with `ValueError`. The database cannot check a child count cheaply.

## Indexes
- `answer (tenant_id, user_id, created_at DESC, id DESC)`: history list, keyset paging.
- `answer (created_at)`: retention purge across tenants.
- `citation`: the PK prefix `answer_id` serves the read and the composite FK.

## Grants
- `lawbyai_app`: SELECT, INSERT, DELETE on both tables. No UPDATE and no TRUNCATE.
- `public.purge_answers(p_days int)`: SECURITY DEFINER, owned by `lawbyai_auth`, `search_path = pg_catalog, pg_temp`. It raises if `p_days < 1`, deletes old answers (the cascade removes the citations) and returns the count. EXECUTE only for `lawbyai_app`.
- `lawbyai_auth`: SELECT and DELETE on the tables it touches, granted before ALTER OWNER.

## Store contract (no tenant argument)
- `save(user_id, question, result) -> answer_id`. Errors: `PrincipalRequiredError`, `ValueError`, `AnswerStoreError` (cause chained, no question text or quote in the message).
- `get(answer_id) -> StoredAnswer | None`. A foreign id returns `None`.
- `list_for_user(user_id, limit, before) -> list[StoredAnswer]`. Two queries (answers, then citations with IN), newest first.
- `erase_user(user_id) -> int`, `erase_tenant() -> int`. RLS-scoped DELETE. The cascade removes the citations.
- `purge_expired(retention_days) -> int`: the only cross-tenant path.

## Fit and failure handling
- Tenant-only RLS on both tables, and the composite FK pins the child tenant. Append-only by grants. Only the purge uses SECURITY DEFINER.
- Handled: partial save, wrong tenant, no tenant, failed purge (the next run deletes), downgrade with data (FORCE off, count, stop), DB error, foreign `user_id`.
- Not handled: backups and log erasure (non-goal), BYPASSRLS roles (by design).

## Effort
M.

## Main risk
Missing privileges across roles: the cascade from the purge function into `citation` and the new UNIQUE key on `users`. Cover both with a real-Postgres test as `lawbyai_app`.
