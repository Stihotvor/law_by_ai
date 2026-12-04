# Decision: normalize source URLs for the rejection check

## Context

`PostgreSQLStore.is_rejected` compares the exact string. A rejected document returns on the next fetch run when its URL differs by host case, trailing slash, fragment or a tracking parameter. Old audit rows must still match. The audit table is append-only for `lawbyai_app`, and only the owner role can change old rows. Requirements are in `requirements.md`.

## Options

- Path 1: normalize at write and lookup, no schema change. Old rows match only on an identical raw string. Effort S.
- Path 2: stored `source_url_norm` column, owner-run backfill in batches over three revisions with a concurrent index build. Effort M.
- Path 2-lite: the Path 2 schema with one migration and a simple backfill. Effort S+.

## Decision

Path 2-lite, chosen by the owner at G1. The owner also decided: `ref` is not stripped, and `legal_document.source_url` gets no unique constraint now.

### Function contract

`normalize_source_url(url: str) -> str` in `src/core/source_url.py`. Pure: no I/O, no settings.

- Input: any string. The function always trims whitespace first, for valid and invalid input.
- Invalid input (no scheme, no host, or a `ValueError` from `urlsplit` or `.port`, such as `http://[::1` or port `99999`) returns the trimmed string. The function catches only `ValueError`. It never raises.
- Valid input rules:
  - Lower-case the scheme and the host.
  - Drop the fragment.
  - Drop the default port: 80 for http, 443 for https.
  - Drop all trailing slashes of the path (one pass is enough, so the function stays idempotent). The root path becomes empty, so `https://x` and `https://x/` both give `https://x`.
  - Drop an empty query (`?`).
  - Uppercase `%xx` triplets in the path and the query, never in the host.
  - Strip the parameters `utm_*`, `fbclid`, `gclid`, `mc_cid`, `mc_eid`. Keep `ref` and all others.
  - Keep blank values (`?a=`). Sort the remaining query segments as raw `k=v` strings. Do not rebuild the query with `urlencode`.
- Output invariants, both tested: idempotent (`f(f(x)) == f(x)`) and `len(f(x)) <= len(x.strip())`. The second invariant guarantees that the value fits 1024 characters whenever the raw URL does.

### Schema and flow

- `rejected_document` gets `source_url_norm` (String 1024, NOT NULL, new index `ix_rejected_document_source_url_norm`). The raw `source_url` and its old index stay. The raw value is never rewritten.
- `reject` writes the raw and the normalized value. `is_rejected` normalizes the input and runs one equality query on `source_url_norm`.
- The fetcher does not change. The `RejectionChecker` port docstring states that the implementation normalizes the URL. `DocumentRejectedError` does not change.

### Migration (one revision after head `e5a3c91d7b24`, owner role)

1. Fail early unless `current_user` has UPDATE on `rejected_document` (DBA review: a privilege check, not a literal role name, so a superuser or a member of the owner role also passes; the app role fails).
2. `SET LOCAL lock_timeout = '5s'`.
3. Add the nullable column.
4. Backfill in Python: select `id` and `source_url`, compute the value with a frozen copy of the function inside the migration, then `executemany` an `UPDATE`. A single SQL `UPDATE` cannot call the Python function.
5. Fail with a clear message if any row still has a NULL `source_url_norm`, then `SET NOT NULL`, then create the index. All of it runs in one transaction.
6. Downgrade: set `lock_timeout`, drop the index, drop the column. No data is lost, because the raw value stays.

Pre-checks recorded in the plan: the `count(*)` of `rejected_document` (a plain index build is accepted under 100k rows, otherwise switch to batched revisions with a concurrent index build), `relrowsecurity` and policies on `rejected_document`, and a `pg_dump` of the table before the migration. Table-level grants cover the new column, so the migration adds no GRANT.

### Deploy order

Run the migration first, in a quiet window, then the new app. Old app code fails its reject insert after `SET NOT NULL` and the reject rolls back cleanly. No `server_default` is added. Rollback order: old app first, then the downgrade.

### Tests

- Unit: all edge cases of `requirements.md`, the two invariants, `ValueError` inputs (`http://[::1`, port `99999`).
- Drift test: the frozen copy and the live function run on the same fixed corpus. A rule change then needs an updated corpus and a new migration on purpose.
- Integration: reject URL A, then `is_rejected` is true for 4 variants.
- Migration test: insert legacy raw rows, upgrade, `is_rejected` matches, then downgrade and check that the raw `source_url` did not change. Run upgrade, downgrade, upgrade on a table with rows. `lawbyai_app` still has no UPDATE, DELETE or TRUNCATE (the existing privileges test).
- EXPLAIN check runs in an integration test with `enable_seqscan=off`.

### Follow-up

A per-tenant unique index on `legal_document` (`tenant_id`, `source_url`) with `NULLS NOT DISTINCT`, built after a duplicate cleanup and after normalization on write.

## Consequences

- Old audit rows match after the migration, and the audit keeps the raw URL.
- A later rule change needs a new owner migration with a new frozen copy and a re-backfill. The app code and the stored values must ship together.
- The migration holds a short table lock on a small table.
- Open item for the plan: the row count of `rejected_document` and the live RLS state, both checked against a database before the migration is written.
