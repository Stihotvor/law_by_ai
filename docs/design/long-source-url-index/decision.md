# Decision: indexes for a long source URL

## Problem

A B-tree entry holds about 2,700 bytes. A URL of 1,024 characters can need 4,096 bytes.
Reproduced on PostgreSQL 18.6 through `PostgreSQLStore`, with random letters that do not
compress:

| Call | URL | Error before the fix |
|---|---|---|
| `save_document`, `upsert_document_by_source_url` | 1,024 characters, CJK path (2,980 bytes) | `ProgramLimitExceeded` on `uq_legal_document_source_url_norm_tenant` |
| `reject` | short path, long CJK fragment | the same error on `ix_rejected_document_source_url` |
| `save_document` | more than 1,024 characters | `StringDataRightTruncation` |

In the second case the normalized URL is short, so the document is saved, but no admin
can reject it. Cyrillic letters need 2 bytes each, so such a URL fits.

## Paths

1. **Index a hash of the URL (chosen).** Every valid URL can be saved.
2. A byte limit before the write. It needs no migration, but it refuses valid URLs, and it
   must also refuse long URLs that PostgreSQL can compress and that work today.
3. A stored SHA-256 column. It needs a backfill and one more column that must stay equal
   to the URL. An index on a SHA-256 expression needs an own SQL function, because
   `convert_to` is not immutable.

## Design

- `legal_document`: the unique index keeps its name, `NULLS NOT DISTINCT` and the filter
  `source_url_norm <> ''`. Its first key is `md5(source_url_norm)`. PostgreSQL gives the
  same advice in the hint of the error.
- A lookup compares the hash and the URL. The hash finds the index entry, and the URL
  makes the match exact.
- `rejected_document`: both URL indexes become hash indexes. They only serve equality,
  and a hash index stores 4 bytes for each URL. The queries do not change.
- A URL of more than 1,024 characters raises `ValueError` before any database access.
  The message does not hold the URL.

What stays the same: the upsert reads the row with `FOR UPDATE`, inserts, and tries again
when the index refuses the insert. It finds that error by the index name. The advisory
lock and the rejected check use the full normalized URL.

No other index has a URL as its key. `chunk`, `citation`, `answer` and the archive
`legal_document_duplicate` hold URLs, but no index covers them.

## Locks

The swap locks writes and reads of both tables until the commit. Measured with 100,000
rows in each table: 0.2 s for `legal_document` and 0.2 s for the two indexes of
`rejected_document`. `lock_timeout` limits the wait for the lock to 5 s, not the build.

## Query plans

Checked with 30,000 rows. The lookup by URL and the rejected check use the new indexes.
A generic plan of a prepared statement cannot use the partial index, because it cannot
prove that the URL is not empty. That was so before. PostgreSQL keeps the custom plan,
because the generic one costs much more (checked after six runs).

## Risks

- Two URLs with one MD5 in one tenant: the second save ends after `UPSERT_ATTEMPTS` tries
  with `StoreDocumentDuplicateError`. The first document does not change. This does not happen
  by chance, and a person who makes such a pair only blocks their own second URL.
- A PostgreSQL server in FIPS mode refuses `md5()`. The Compose image does not use it.
- The downgrade fails and changes nothing while a stored URL is too large for the old
  indexes.
- An upgrade from a revision before the normalized URL columns still builds the old
  indexes first. It fails there if such a URL is already stored.

## QA cases

| Case | Test |
|---|---|
| Long URL saved, saved again, changed, in two tenants | `test_document_upsert.py` |
| Long path and long fragment can be rejected, then count as rejected | same file |
| Lookup uses the unique index, for a tenant and for shared rows | same file |
| Hash collision ends with the duplicate error | same file |
| Long URL fails before the upgrade and fits after it, on all three indexes | `test_migration_long_source_url.py` |
| One row per tenant and URL, NULL tenant and empty URL included | same file |
| The models and the migration build the same indexes | same file |
| Downgrade and second upgrade restore the index definitions | same file |
| Downgrade with a long URL changes nothing | same file |
| URL over the limit is refused with no database call | `test_postgres_upsert_by_url.py` |
| Lookup compares the hash and the URL | same file |
