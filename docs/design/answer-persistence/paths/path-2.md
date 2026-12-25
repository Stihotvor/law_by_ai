# Path 2: document per answer (one `answer` table, citations as JSONB)

Core idea: each saved answer is one immutable row. The ordered citations live in a JSONB array in that row. The domain model validates them on write and on read. One table gives one RLS policy and one INSERT per save.

## Structure
- `src/core/`: port `AnswerStore` (Protocol), frozen `StoredAnswer`, `AnswerStoreError`.
- `src/data/models.py`: ORM `AnswerRow`.
- `src/plugins/relational_db/`: SQL adapter with the codec `Citation` to JSON and back, and the validation on read.
- One migration after `11728fef4f4a`: table, RLS, grants, purge function, guarded downgrade.
- A daily Celery task calls `purge_expired_answers(days)`. Setting `ANSWER_RETENTION_DAYS` (1..3650, default 90).

## Columns (table `answer`)
`id` uuid PK default `gen_random_uuid()`, `tenant_id` NOT NULL, `user_id` NOT NULL, `question` text, `kind` (`answer` or `no_reliable_answer`), `confidence` NULL for a refusal, `notice` text, `citations` jsonb (ordered array: the citations, or the closest sources for a refusal), `created_at` timestamptz default now().

## Constraints
- FK `(tenant_id, user_id)` to `users(tenant_id, id)`. This needs a new UNIQUE `(tenant_id, id)` on `users`. FK to `tenants(id)`.
- CHECKs: `kind` list, question 1..4000 characters, `jsonb_typeof(citations) = 'array'`, confidence in [0, 1] or NULL.
- CHECK: `kind = 'answer'` needs at least 1 element and a confidence. `kind = 'no_reliable_answer'` needs no confidence and at most 3 elements (`CLOSEST_SOURCES_LIMIT`).
- CHECK: at most 50 elements (assumption: a cap on row size).
- The database does not check inside the elements (URL scheme, score range). This is the cost of the lens.

## RLS
ENABLE and FORCE. One policy `answer_isolation`, FOR ALL, USING and WITH CHECK `tenant_id = nullif(current_setting('app.current_tenant', true), '')`.

## Indexes
- `(tenant_id, user_id, created_at DESC, id DESC)`: history list with keyset paging.
- `(created_at)`: the cross-tenant purge.

## Grants
- `lawbyai_app`: SELECT, INSERT, DELETE on `answer`. No UPDATE and no TRUNCATE. No sequence (uuid PK).
- `public.purge_expired_answers(p_days int)`: SECURITY DEFINER, `search_path = pg_catalog, pg_temp`, raises if `p_days < 1`, returns the count. EXECUTE only for `lawbyai_app`. Owner `lawbyai_auth`, which gets SELECT and DELETE on `answer`.

## Store contract (no tenant argument)
- `save(user_id, question, result) -> StoredAnswer`. Errors: `PrincipalRequiredError`, `ValueError`, `AnswerStoreError` (cause chained, no question text and no quote).
- `get(answer_id) -> StoredAnswer | None`. `list_for_user(user_id, limit, before)`, newest first.
- `erase_user(user_id) -> int`, `erase_tenant() -> int`, `purge_expired(days) -> int`.
- Read path: JSON to `Citation` to `Answer` or `NoReliableAnswer`. A bad element raises `AnswerStoreError`. The reader needs public validators from `citations.py` (assumption).

## Fit
- Tenant-only RLS on one table. Append-only by grants. Only the purge is SECURITY DEFINER.
- The composite tenant FK for the child becomes moot: no child table exists. The DBA note is met by construction, not literally. The owner must accept that, and the requirements change from 2 tables to 1.
- About 150 to 200 lines of production code (assumption).

## Effort
S.

## Main risk
Citation integrity rests on app code. A later change to `Citation` needs a version key per element (`"v": 1`) or a tolerant reader, because a plain ALTER cannot migrate old rows. Smaller risks: row growth from big quotes, and the new unique key on `users`.
