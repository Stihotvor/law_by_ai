# Requirements: Polish full-text search

## Business Goals
- A search for "dzieci" finds a document that says "dziecko". Polish is highly inflected, so substring search misses most word forms.
- The search stays cheap to run and to maintain on a host with 4 to 6 GB of RAM.

## Technical Constraints
- Owner decision (2026-12-24): use the Morfeusz 2 analyser (package `morfeusz2`, BSD 2-clause, SGJP data) with the PostgreSQL `simple` configuration. This replaces the earlier hunspell decision.
- Why hunspell was dropped (measured on 2026-12-24 with the pinned PostgreSQL 18.6 image): the Polish dictionaries keep "dzieci" as a separate word, and each database connection needs about 35 MB, so the 128 MB limit fails at 3 connections.
- The PostgreSQL image and its memory limit do not change.
- The tenant read rules of `PostgreSQLStore` stay: a tenant reads own rows and shared rows. A caller with no tenant reads shared rows only.
- The migration runs up and down. It runs as `lawbyai_owner`.
- Non-goals: search facets, vector search, a change to the Documents page filter (`list_documents`).

## Edge Cases
- A word with two base forms ("lata": "rok", "lato", "latać") matches each of them.
- An unknown word or a number ("PESEL", "2024") matches itself.
- An empty query, or a query with no letters or digits, returns no rows.
- A document can have 5,000,000 characters. A PostgreSQL `tsvector` must be under 1 MB.
- Documents that exist before the migration must be searchable after it.

## Failure Modes
- The analyser cannot load: the save and the search fail with an error. They do not store or search unreduced text without a sign.
- Text with very many distinct words must not make a save fail.
- The package has no Linux arm64 build and no source package. The project cannot be installed on arm64 Linux after this change.

## Success Metrics
- "dzieci" matches "dziecko" through the store, against a real database.
- `EXPLAIN` shows that the search uses the GIN index (with `enable_seqscan=off` on a small table).
- `alembic upgrade head`, `downgrade -1` and `upgrade head` all succeed.
- The full quality gate passes, and the containers stay inside their memory limits.
