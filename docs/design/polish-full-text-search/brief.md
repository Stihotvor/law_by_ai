# Brief: Polish full-text search

## Overview
The store gets ranked full-text search that handles Polish word forms. The application reduces words to base forms. PostgreSQL indexes and ranks them.

## Analysis
`PostgreSQLStore.search_documents` uses `ILIKE` on title and content and orders by date. It has no caller in `src/` today. All document writes go through `save_document` and `update_document`.

## Goals vs. Non-Goals
Goals: base-form matching, a GIN index, ranking by `ts_rank`, a reversible migration, unchanged tenant rules.
Non-goals: facets, vector search, the Documents page filter.

## Alternatives Weighed
1. **Morfeusz in Python (chosen by the owner).** Mechanism: the store writes a `tsvector` from base forms. Trade-off: every write must go through the store. Fails when: a row is written with plain SQL, or on arm64 Linux.
2. **Hunspell dictionary in PostgreSQL.** Mechanism: a custom image and a text search configuration. Trade-off: about 35 MB for each connection, and a hand list for words such as "dzieci". Fails when: the connection count grows inside the memory limit.
3. **`simple` with `unaccent`.** Mechanism: no stemming. Fails when: the query uses another word form, which is the reported problem.

## Key Decisions
- One module owns the Morfeusz calls. Index and query use the same word splitter.
- The store sets the vector. There is no database trigger, because the database cannot call Morfeusz.
