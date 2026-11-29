# Decision: persistence for answers and citations

Status: path 1 chosen. The task brief asks for a parent `answer` table and a child `citation` table. The DBA review of 2026-11-28 is applied (blocker B1: batched purge, and the non-blocking notes).

## Context
ADR-0008 (accepted) keeps `Citation` a value object and defers persistence "until answers are stored". `Citation`, `Answer` and `NoReliableAnswer` are frozen dataclasses in `src/core/citations.py`, and they stay there. The DBA notes from `citations-confidence` ask for a parent `answer` table, a composite tenant FK, RLS and a retention rule. Answers are always per tenant (ADR-0003). The RLS session hook sets `app.current_tenant` from the context, not from a method argument. Requirements: `requirements.md`.

Two lenses were sketched, not four. The scope is two tables and one adapter, and `procedure-kb` and `citations-confidence` also used two.

## Options
- Path 1 (chosen): parent `answer` and child `citation` tables, composite tenant FK, RLS on both. Effort M.
- Path 2: one `answer` table with the citations as a JSONB array. Effort S. The composite FK becomes moot, and the database cannot check citation fields.

| | Path 1 (normalized) | Path 2 (JSONB) |
|---|---|---|
| Fit to constraints | Meets all, the composite FK literally | Composite FK moot; "2 of 2 tables" metric changes to 1 |
| Listed failure modes | All handled | All handled; bad citation fields only caught by app code |
| Complexity | 2 tables, 2 policies, 1 join | 1 table, 1 policy, a JSON codec and a read validator |
| Effort | M | S |
| Main risk | Grants across roles (purge cascade, new `users` key) | A later `Citation` field change needs versioned JSON elements |

## Decision
Path 1. Reasons:
1. The task brief asks for parent and child tables.
2. The database proves the child tenant (composite FK) and the citation ranges and lengths (CHECKs).
3. A change to `Citation` is a plain `ALTER TABLE`. Path 2 needs a version key in every JSON element.

Given up: about one task of effort, and a single-INSERT save.

```mermaid
flowchart LR
  UI[Streamlit page or agent] -->|save, get, list_for_user, erase| SVC[core AnswerService]
  SVC -->|port AnswerStore| ADP[PostgresAnswerStore]
  ADP -->|app.current_tenant from context| PG[(answer 1..n citation<br/>RLS tenant-only, FORCE)]
  BEAT[Celery daily purge task<br/>loop of batches] --> SVC
  SVC -->|purge_expired| FN[public.purge_expired_answers<br/>SECURITY DEFINER, owner lawbyai_auth]
  FN -->|cross-tenant batch DELETE, cascade| PG
```

### Module
- `src/core/answers.py` (imports only `core.citations` and `core.security`):
  - `StoredAnswer`: frozen dataclass with `id: UUID`, `user_id: str`, `question: str`, `result: Answer | NoReliableAnswer`, `created_at: datetime`.
  - `AnswerStore`: Protocol, the repository port, with the same method names as the service.
  - `AnswerStoreError(Exception)`: it has `operation: str` and `sqlstate: str | None`. The message holds the operation name and the SQLSTATE only.
  - Length caps as module constants: question 4000, quote 4000, `law`, `article` and `paragraph` 200, notice 2000, citations per result 100. The migration CHECKs use the same numbers.
  - `AnswerService(store)`: it checks the rules below, then calls the port.
- `src/plugins/relational_db/answers.py`: `PostgresAnswerStore(engine: Engine)`.
  - The engine must have the `apply_tenant_rls` hook registered. The constructor gets an engine from `PostgreSQLStore.initialize()` or calls `apply_tenant_rls(engine)` itself. A test proves that a store built from a fresh engine sets `app.current_tenant`.
  - Each method reads `get_current_tenant()` once and uses that value for the answer row and every citation row. The hook reads the same context value at transaction begin.
  - Each method opens its own `Session`. Writes use READ COMMITTED with `SET LOCAL lock_timeout = '5s'`. `get` and `list_for_user` use REPEATABLE READ, so the answer rows and their citations come from one snapshot.
  - Error mapping: `SQLAlchemyError` becomes `AnswerStoreError(operation, sqlstate) from None`. The DB error is not chained and not logged, because its DETAIL can hold a question or a quote. The adapter logs only the operation name and the SQLSTATE.
- `src/data/models.py`: ORM `AnswerRow` and `CitationRow` on the shared `Base`. They declare the same names as the DDL: PKs, `uq_` unique keys, `ck_` CHECKs, the composite FKs, the indexes (with `created_at DESC, id DESC`) and `uq_users_tenant_id_id` on `User`. `compare_metadata` in `tests/integration/test_document_status_migration.py` must report no difference.
- `src/tasks/`: Celery task `purge_expired_answers` and one daily beat entry. The task calls `AnswerService.purge_expired` in a loop, one transaction per call, and stops when a call deletes fewer rows than the batch. A hard cap of 1000 calls ends the loop. At the cap the task logs a warning, and the next daily run deletes the rest. The task logs the total count.
- `docker/docker-compose.yml`: the `celery-worker` command gets `--beat --schedule=/tmp/celerybeat-schedule`, so no new container is added. The container is read-only, and `/tmp` is the writable tmpfs, so the beat schedule file goes there.
- Settings: `answer_retention_days` from `ANSWER_RETENTION_DAYS`, int, 30 to 3650, default 90.

### Contract
No method takes a tenant argument. The tenant comes from `get_current_tenant()` only, read once per call, so the RLS setting and the written tenant are always the same value.

| Method | Inputs | Output | Errors |
|---|---|---|---|
| `save` | `user_id: str`, `question: str`, `result: Answer \| NoReliableAnswer` | `StoredAnswer` | No tenant: `PrincipalRequiredError`. Blank question, a text over its cap, `Answer` with 0 citations, or more than 100 citations: `ValueError`. `user_id` not in the tenant, or DB error: `AnswerStoreError`. |
| `get` | `answer_id: UUID`, `user_id: str` | `StoredAnswer \| None` | Missing id, id of another user or another tenant: `None`. No tenant: `None` (RLS). DB error: `AnswerStoreError`. |
| `list_for_user` | `user_id: str`, `limit: int = 20` (1 to 100), `before: datetime \| None` | `list[StoredAnswer]`, newest first, citations in position order | `limit` out of range: `ValueError`. DB error: `AnswerStoreError`. |
| `erase_user` | `user_id: str` | `int` (answers deleted) | Not admin, or no tenant: `PrincipalRequiredError`. DB error: `AnswerStoreError`. |
| `erase_tenant` | none | `int` | Not admin, or no tenant: `PrincipalRequiredError`. DB error: `AnswerStoreError`. |
| `purge_expired` | `retention_days: int` (30 to 3650), `batch: int = 1000` (1 to 10000) | `int` (answers deleted in this call) | Out of range: `ValueError` (the function also raises SQLSTATE 22023). DB error: `AnswerStoreError`. |

Rules:
- `save` writes the answer and all citations in one transaction (one INSERT for the answer, one multi-row INSERT for the citations). `position` is the index in `Answer.citations` or `NoReliableAnswer.closest_sources`.
- `get` and `list_for_user` filter by `user_id` in SQL. A user sees only the answers of that user. RLS adds the tenant. The user filter is code only (see Open items).
- `list_for_user` runs two queries: the answers, then their citations with `answer_id = ANY(:ids)`. No N+1. Both queries run in one REPEATABLE READ transaction, as do the two reads of `get`, so a concurrent purge or erase cannot leave an answer without its citations.
- `purge_expired` needs no tenant. It is the only cross-tenant call. One call is one transaction and deletes at most `batch` answers.

### DDL (one migration after `11728fef4f4a`)
Names are frozen literals. Upgrade and downgrade start with `SET LOCAL lock_timeout = '5s'`.

The migration docstring states: `ALTER TABLE users ADD CONSTRAINT ... UNIQUE` takes an ACCESS EXCLUSIVE lock on `users` and builds a unique index. Logins wait while it runs. The `lock_timeout` of 5 s makes the migration fail fast instead of blocking logins behind a long queue. The `users` table is small, so the build takes milliseconds.

Prerequisite check, first step of upgrade (as in `b7e2d41c9a30`). The upgrade raises `RuntimeError` and changes nothing when one of these fails:
- The roles `lawbyai_app` and `lawbyai_auth` exist.
- `lawbyai_auth` has `rolbypassrls = true` and `rolcanlogin = false`.
- `current_user` owns `public.users` and `public.tenants`.
- `public.users` and `public.tenants` have RLS enabled and forced.

```sql
-- FK target for the composite user FK
ALTER TABLE public.users
  ADD CONSTRAINT uq_users_tenant_id_id UNIQUE (tenant_id, id);

CREATE TABLE public.answer (
  id          uuid         NOT NULL DEFAULT gen_random_uuid(),
  tenant_id   varchar(64)  NOT NULL,
  user_id     varchar(64)  NOT NULL,
  question    text         NOT NULL,
  kind        varchar(32)  NOT NULL,
  confidence  double precision,
  notice      text         NOT NULL,
  created_at  timestamptz  NOT NULL DEFAULT now(),
  CONSTRAINT answer_pkey PRIMARY KEY (id),
  CONSTRAINT uq_answer_tenant_id_id UNIQUE (tenant_id, id),
  CONSTRAINT answer_tenant_fk FOREIGN KEY (tenant_id)
    REFERENCES public.tenants (id),
  CONSTRAINT answer_user_fk FOREIGN KEY (tenant_id, user_id)
    REFERENCES public.users (tenant_id, id),
  CONSTRAINT ck_answer_kind
    CHECK (kind IN ('answer', 'no_reliable_answer')),
  CONSTRAINT ck_answer_question
    CHECK (btrim(question) <> '' AND char_length(question) <= 4000),
  CONSTRAINT ck_answer_notice
    CHECK (btrim(notice) <> '' AND char_length(notice) <= 2000),
  CONSTRAINT ck_answer_confidence CHECK (
    (kind = 'answer' AND confidence IS NOT NULL AND confidence BETWEEN 0 AND 1)
    OR (kind = 'no_reliable_answer' AND confidence IS NULL))
);

CREATE TABLE public.citation (
  answer_id   uuid             NOT NULL,
  tenant_id   varchar(64)      NOT NULL,
  position    smallint         NOT NULL,
  source_url  varchar(1024)    NOT NULL,
  quote       text             NOT NULL,
  confidence  double precision NOT NULL,
  law         text,
  article     text,
  paragraph   text,
  document_id varchar(64),
  CONSTRAINT citation_pkey PRIMARY KEY (answer_id, position),
  CONSTRAINT citation_answer_fk FOREIGN KEY (tenant_id, answer_id)
    REFERENCES public.answer (tenant_id, id) ON DELETE CASCADE,
  CONSTRAINT ck_citation_position CHECK (position BETWEEN 0 AND 99),
  CONSTRAINT ck_citation_source_url CHECK (btrim(source_url) <> ''),
  CONSTRAINT ck_citation_quote
    CHECK (btrim(quote) <> '' AND char_length(quote) <= 4000),
  CONSTRAINT ck_citation_law       CHECK (char_length(law) <= 200),
  CONSTRAINT ck_citation_article   CHECK (char_length(article) <= 200),
  CONSTRAINT ck_citation_paragraph CHECK (char_length(paragraph) <= 200),
  CONSTRAINT ck_citation_confidence CHECK (confidence BETWEEN 0 AND 1)
);

CREATE INDEX ix_answer_tenant_user_created
  ON public.answer (tenant_id, user_id, created_at DESC, id DESC);
CREATE INDEX ix_answer_created_at ON public.answer (created_at);

ALTER TABLE public.answer   ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.answer   FORCE  ROW LEVEL SECURITY;
ALTER TABLE public.citation ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.citation FORCE  ROW LEVEL SECURITY;

CREATE POLICY answer_isolation ON public.answer
  USING      (tenant_id = nullif(current_setting('app.current_tenant', true), ''))
  WITH CHECK (tenant_id = nullif(current_setting('app.current_tenant', true), ''));
CREATE POLICY citation_isolation ON public.citation
  USING      (tenant_id = nullif(current_setting('app.current_tenant', true), ''))
  WITH CHECK (tenant_id = nullif(current_setting('app.current_tenant', true), ''));

REVOKE ALL ON public.answer   FROM PUBLIC;
REVOKE ALL ON public.citation FROM PUBLIC;
REVOKE ALL ON public.answer   FROM lawbyai_app;
REVOKE ALL ON public.citation FROM lawbyai_app;
GRANT SELECT, INSERT, DELETE ON public.answer   TO lawbyai_app;
GRANT SELECT, INSERT         ON public.citation TO lawbyai_app;

-- Cross-tenant retention purge. The only SECURITY DEFINER path.
GRANT SELECT (id, created_at), DELETE ON public.answer TO lawbyai_auth;

CREATE FUNCTION public.purge_expired_answers(
    p_retention_days integer,
    p_batch integer DEFAULT 1000)
  RETURNS bigint
  LANGUAGE plpgsql VOLATILE STRICT SECURITY DEFINER
  SET search_path = pg_catalog, pg_temp
  SET lock_timeout = '5s'
AS $$
DECLARE
  v_count bigint;
BEGIN
  IF p_retention_days < 30 THEN
    RAISE EXCEPTION 'retention must be at least 30 days' USING ERRCODE = '22023';
  END IF;
  IF p_batch < 1 OR p_batch > 10000 THEN
    RAISE EXCEPTION 'batch must be between 1 and 10000' USING ERRCODE = '22023';
  END IF;
  DELETE FROM public.answer
   WHERE id IN (
     SELECT id FROM public.answer
      WHERE created_at < now() - make_interval(days => p_retention_days)
      ORDER BY created_at
      LIMIT p_batch);
  GET DIAGNOSTICS v_count = ROW_COUNT;
  RETURN v_count;
END
$$;
REVOKE EXECUTE ON FUNCTION public.purge_expired_answers(integer, integer) FROM PUBLIC;
GRANT  EXECUTE ON FUNCTION public.purge_expired_answers(integer, integer) TO lawbyai_app;
ALTER FUNCTION public.purge_expired_answers(integer, integer) OWNER TO lawbyai_auth;
```

Notes for the DBA:
- B1 is fixed. The purge deletes at most `p_batch` rows per call, oldest first, in the transaction of the caller. The subquery has no `FOR UPDATE`, because `lawbyai_auth` has no UPDATE privilege. Two parallel purges can pick the same rows. The second DELETE then skips the rows that are gone, and the count is lower. The task loop handles that.
- Retention floor: any app code path can call the purge, because `lawbyai_app` has EXECUTE. The function refuses less than 30 days. So a bug or a compromised app path can delete only answers older than 30 days, and it cannot delete fresh answers of any tenant. The setting range (30 to 3650) matches the floor.
- `lawbyai_app` has DELETE on `answer` only, for GDPR erasure under tenant RLS. It has no DELETE on `citation`: the FK cascade removes the child rows. Referential actions run as the table owner and bypass RLS. A test as `lawbyai_app` must prove that the cascade works for `erase_*` and for the purge.
- No UPDATE and no TRUNCATE for `lawbyai_app` on either table. A stored answer never changes.
- `answer_tenant_fk` and `answer_user_fk` are NO ACTION. No app code hard-deletes a user or a tenant today (users are deactivated). A future hard delete must erase the answers of that user or tenant first, or the delete fails.
- The uuid PK needs no sequence grant, and it does not show answer counts across tenants. uuidv7 is not used.
- `document_id` has no FK to `legal_document`. The citation keeps its copy when a document is rejected or deleted.
- `source_url` has a length cap of 1024 (`MAX_URL_LENGTH`). The scheme rule stays in `decide()` (see Open items).
- `position` is capped at 99, and the service caps a result at 100 citations, so the two limits agree.
- `ix_answer_created_at` serves the purge subquery. The PK prefix `answer_id` of `citation` serves the cascade lookup on `(tenant_id, answer_id)`.
- `lawbyai_auth` is reused as the BYPASSRLS owner, because a migration cannot create a role (`lawbyai_owner` is NOCREATEROLE, roles come from `docker/initdb/00-roles.sh`). This widens the role from "auth" to "auth and purge".

### Downgrade
1. `SET LOCAL lock_timeout = '5s'`.
2. `ALTER TABLE public.answer NO FORCE ROW LEVEL SECURITY`, then `SELECT count(*) FROM public.answer`. With FORCE on, the owner sees 0 rows and the guard would pass on a full table. If the count is above 0, raise `RuntimeError` and drop nothing (the transaction rolls back, FORCE stays on).
3. `SET LOCAL ROLE lawbyai_auth; DROP FUNCTION IF EXISTS public.purge_expired_answers(integer, integer); RESET ROLE`.
4. `REVOKE SELECT (id, created_at), DELETE ON public.answer FROM lawbyai_auth`.
5. `DROP TABLE public.citation`, `DROP TABLE public.answer`.
6. `ALTER TABLE public.users DROP CONSTRAINT uq_users_tenant_id_id`.

### Tenant leak tests (integration, real PostgreSQL in docker, connected as `lawbyai_app`)
1. Tenant A saves an answer. In tenant B, `get` returns `None`, `list_for_user` returns `[]`, and `erase_tenant` returns 0. In tenant A the answer is still there with all citations.
2. With `app.current_tenant = ''`, a raw `SELECT count(*)` on `answer` and `citation` returns 0 while rows exist. A raw INSERT fails with an RLS error.
3. With the setting A, a raw INSERT of an `answer` row with `tenant_id = B` fails with an RLS error. The same holds for `citation`.
4. With the setting B, a raw INSERT of a `citation` row with `tenant_id = B` and the `answer_id` of an A answer fails with an FK error (composite FK).
5. With the setting A, `save` with the `user_id` of a B user raises `AnswerStoreError`. Nothing is written. The error message and the log lines hold no question text.
6. `save` with no tenant raises `PrincipalRequiredError`. Row counts do not change.
7. In tenant A, `get` with the id of another user of A returns `None`.
8. `erase_user(u1)` in tenant A deletes only the answers of `u1` and their citations. Answers of `u2` in A and all answers in B stay.
9. UPDATE and TRUNCATE on both tables, and DELETE on `citation`, fail with a permission error.
10. `purge_expired_answers(30)` deletes answers older than 30 days in A and in B, with their citations, and keeps newer rows. `purge_expired_answers(29)`, `purge_expired_answers(30, 0)` and `purge_expired_answers(30, 10001)` raise SQLSTATE 22023 and delete nothing.
11. Batch: with 2500 expired answers across A and B, `purge_expired_answers(30, 1000)` deletes exactly 1000 rows (the oldest). The Celery task with batch 1000 deletes all 2500 in 3 calls and stops. With the call cap set to 2 in the test, the task stops after 2000 rows and logs a warning.
12. Catalog: both tables have `relrowsecurity` and `relforcerowsecurity` true and exactly one policy with the exact expression. The ACL (`proacl`) of `purge_expired_answers(integer, integer)` is exactly `{lawbyai_auth=X/lawbyai_auth,lawbyai_app=X/lawbyai_auth}`. The function is SECURITY DEFINER, owned by `lawbyai_auth`, with `search_path=pg_catalog, pg_temp` and `lock_timeout=5s` in `proconfig`.
13. Migration: upgrade, downgrade and upgrade again on an empty database pass. The downgrade with one stored answer raises and leaves both tables in place. `compare_metadata` reports no difference.
14. Hook: a `PostgresAnswerStore` built on a fresh engine saves and reads in tenant A. This proves that the RLS hook is registered.

To create old rows, a test inserts as the owner with `created_at` in the past. A raw test may connect as the owner for setup only. Every assertion runs as `lawbyai_app`.

## Assumptions
- The question text is stored (up to 4000 characters).
- Retention is 90 days by default, through `ANSWER_RETENTION_DAYS` (30 to 3650). The function floor is 30 days.
- Length caps: quote 4000, `law`, `article` and `paragraph` 200, notice 2000, 100 citations per result. `Citation` has no length rule today, so these caps are new. The current notice is about 150 characters.
- A user reads only the answers of that user. Admins do not read the answers of other users in the MVP.
- Only an admin calls `erase_user` and `erase_tenant` (RBAC: `admin` manages data).
- The purge runs once a day as a beat entry inside the existing worker (`celery worker --beat`).
- The stored notice is a copy of the text that the user saw.

## Open items
- OPEN: is the retention period 90 days right for the product and for RODO (GDPR)? The owner, or later a lawyer, sets it.
- OPEN: erasure in backups, logs and traces is out of scope. ADR-0005 keeps question text out of telemetry, but backups need a rule.
- OPEN: the confidence weights are provisional (ADR-0008). Stored scores do not say which weights made them. A `scoring_version` column is a cheap follow-up, if the owner wants it now.
- OPEN: `citation.source_url` has no scheme CHECK. The build task must read `_valid_url` in `citations.py` and add the same rule as a CHECK if it is a plain prefix rule.
- OPEN: the user filter in `get` and `list_for_user` is code only. RLS per user needs an `app.current_user` setting, which does not exist.
- OPEN: `--beat` on the worker is safe only while one worker process runs. A second worker would run a second beat. The batched purge stays correct with two beats, but it does the work twice.
- OPEN: the owner must confirm that `lawbyai_auth` may own the purge function.

## Consequences
- Answers are stored per tenant with the database as the guard: RLS on both tables, a composite tenant FK on the child and on the user, CHECKs on scores and lengths.
- Stored answers never change. Erasure and retention are the only ways to delete them.
- The purge holds short locks only: at most 10000 rows per transaction.
- The migration changes the existing `users` table (one new unique key, a short ACCESS EXCLUSIVE lock).
- A future hard delete of a user or a tenant must erase its answers first.
- ADR-0008 text "persistence is deferred until answers are stored" is now done. The build adds one line to the ADR to say so.
- CLAUDE.md "Current state" gets one line about the answer store.
