# Indexes for the document list

## Goal
Lower the cost of the queries behind the Documents page, and only with indexes that a query
uses. The method signatures and results do not change.

## Decision
- Add `ix_legal_document_tenant_source` on `(tenant_id, source)`, built with `CONCURRENTLY`.
  It serves the source filter of `list_documents` and `list_document_sources`.
- `list_document_sources` no longer runs `SELECT DISTINCT`. A recursive query jumps from one
  source to the next in that index. Its cost grows with the number of sources (at most 100),
  not with the number of rows. It gets no statement timeout, as the owner decided.
- Do not add an index on `(tenant_id, last_updated)`. No query uses it (see below).
- Do not add a trigram index. See the evaluation.

## Contract
`list_document_sources(*, tenant_id=None) -> list[str]`: distinct sources of own and shared
rows (shared only with no tenant), sorted, at most `MAX_SOURCES`. No change.

## Measurements
PostgreSQL 18.6 of the test stack, 20,000 rows, 60 % shared, 40 sources, 4 KB of text for each
row, warm cache. One run for each value, so read them as an order of size.

| Query | Before | After |
|---|---|---|
| Distinct sources | 6 to 9 ms, reads every row | 0.9 ms with the recursive query |
| Distinct sources, new index but old `DISTINCT` | 6 to 9 ms | 6 ms, the index is not used |
| List with a source filter | 4.9 ms | 1.7 ms (measured with a wider index on the same first columns) |
| List with no filter | 15 ms | 22 ms with `(tenant_id, last_updated DESC, id DESC)`: the plan does not use it |

The list query counts all matching rows with `count(*) OVER()`. It therefore reads all of
them, and an index that gives the order saves nothing.

## Evaluation: content search
The filter `content ILIKE '%q%'` took 1,020 ms on 20,000 rows. That is over the default
statement timeout of 300 ms, so this search fails before the table reaches that size.

| Option | Search time | Index size (76 MB of text) | Notes |
|---|---|---|---|
| Trigram GIN on `content` | 265 ms for 5 letters, 830 ms for 2 letters (index not used) | 115 MB, built in 31 s | needs `CREATE EXTENSION pg_trgm`, which `lawbyai_owner` cannot run |
| Existing `search_vector` GIN | 0.2 ms for one rare word | already there | finds words and their forms, not parts of words |

The test text is random hexadecimal, which is a hard case for trigrams. Real text can give
better trigram times.

**Open for the owner**: move the search box of the Documents page to the full-text search. It
needs no new index, but a part of a word no longer matches. An earlier decision keeps the
substring match, so this change is not made here.

## Alternatives
- Index on `source` alone: the tenant filter would still need the rows. Rejected.
- `min(source)` in the recursive query: for `tenant_id IS NULL` PostgreSQL does not use the
  index order and reads every shared row (40 ms). The query uses `ORDER BY tenant_id, source`.
