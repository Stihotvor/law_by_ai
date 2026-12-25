# Decision: Polish full-text search with Morfeusz

## Overview
The store reduces Polish words to base forms with Morfeusz 2 and stores them in a `tsvector` column. A search reduces the query the same way.

## Goals and Non-Goals
See `requirements.md`.

## Technical Plan

### Text module `src/core/polish_text.py`
- Input is normalised first: Unicode NFC, soft hyphens removed. PDF and DOCX text can carry both.
- A word is a run of letters and digits (`[^\W_]+`), found with `finditer`. The same splitter serves index and query.
- `base_forms(word) -> tuple[str, ...]`: the lemmas of the Morfeusz segments that start at the first position of the word. This drops the agglutinated "być" and "by" that "miałem" or "byłbym" otherwise produce. The homonym suffix after `:` is removed, the lemma is lower-cased, duplicates go. An unknown word returns itself, lower-cased.
- The analyser ignores case. A word over 64 characters is not analysed and not cached. A bounded `lru_cache` keeps the other results.
- One analyser, created on first use. A lock is held for each `analyse` call only, because the library does not state that it is thread safe.
- `index_terms(title, content) -> tuple[str, str]`: the two strings to index. They share one byte budget, because `||` adds the two vectors. A new term costs its bytes plus 6, each repeat costs 2, and a term is emitted at most 255 times. The budget is 900,000, under the PostgreSQL limit of 1 MB. Words are added until the budget is used. The module logs a warning when it drops words.
- `query_groups(query) -> list[tuple[str, ...]]`: one group of forms for each distinct query word, at most 32 groups.

### Schema
- `legal_document.search_vector tsvector NULL`, mapped as a deferred column so that reads do not load it.
- A GIN index `ix_legal_document_search_vector`.

### Writes
- One function in the SQL adapter builds the value: `setweight(to_tsvector('simple', :title), 'A') || setweight(to_tsvector('simple', :content), 'D')`. `'simple'`, `'A'` and `'D'` are SQL literals. Only the two term strings are bound. The store and the migration use this same function.
- `save_document` and `update_document` set it. The terms come from the merged row (stored values plus payload), so a title-only update keeps the content terms.
- When the payload has both title and content, the terms are computed before the session opens, so that analysis does not hold the row lock and the URL lock. A partial update computes them under the lock.

### Search
- `search_documents(query, limit, tenant_id)` keeps its signature and result shape.
- Forms of one word are joined with OR (`||` on `tsquery`), words with AND (`&&`). Each form goes through `plainto_tsquery('simple', :form)`.
- Filter: `search_vector @@ query` and the existing `_readable_by(tenant)`.
- Order: `ts_rank(search_vector, query, 1)` descending, then `last_updated` descending, then `id`. Flag 1 divides by document length, so that long documents do not win by size.
- The query runs under the same statement timeout as `list_documents` and raises `StoreQueryTimedOutError`.
- A query with no words returns `[]` without a database call.

### Migration (down revision `21c909dd73e4`)
- Upgrade: set `lock_timeout` to 5 s, add the column, fill existing rows, create the index.
- The fill reads the ids first, then one row at a time, because the `init` service has 128 MB.
- `migrations/env.py` runs in one transaction, so the table stays locked until the end. Stop `app` and `celery-worker` before the upgrade. Otherwise an old process can write a row with no vector. The upgrade notes say this.
- The migration calls `core.polish_text`. A later change of the reduction rules needs a new migration that fills the column again.
- Offline mode (`--sql`) emits the column, the index and a comment that rows are not filled.
- Downgrade: drop the index and the column.

### Dependency and licence
- `morfeusz2==1.99.16` in `pyproject.toml` and `uv.lock`.
- `THIRD_PARTY_NOTICES.md` carries the BSD 2-clause notice. The Dockerfile copies it into the runtime image.

### Memory
The analyser loads on first use. The build measures the peak of `postgres`, `init`, `seed-demo`, `app` and `celery-worker` (two children) while each handles a document of the maximum size. A memory limit changes only if the measurement requires it, and only after a check of the open pull request that edits the Compose file.

## Alternatives Considered
See `brief.md`: hunspell in PostgreSQL, and `simple` with `unaccent`.

## Known limits
- No arm64 Linux install: `morfeusz2` publishes x86-64 Linux, x86-64 Windows and macOS builds only.
- A row written with plain SQL has no vector and is not found.
- Stop words are not removed, so a query word such as "na" must be in the document.
- Positions above 16383 are clamped by PostgreSQL, so ranking is coarse for very long documents.
- The Documents page filter stays a substring match.
- `search_documents` has no caller in `src/` yet, so no user sees the new matching until a feature calls it.

## Detailed Implementation
| File | Reason |
|---|---|
| `src/core/polish_text.py` (new) | Only place that calls Morfeusz |
| `src/data/models.py` | Column and index |
| `migrations/versions/<new>.py` | Column, fill, index, downgrade |
| `src/plugins/relational_db/search.py` (new), `postgres.py` | Set the vector on writes, rank in search |
| `pyproject.toml`, `uv.lock` | Dependency |
| `THIRD_PARTY_NOTICES.md` (new), `docker/Dockerfile` | BSD notice |
| `tests/unit/core/test_polish_text.py` (new) | Splitter, forms, budget |
| `tests/integration/test_fts_search.py` (new) | Match, rank, index use, tenants, size, migration |
| `tests/unit/plugins/test_postgres_tenant_guard.py`, `tests/integration/plugins/test_postgres.py` | The search statement and its matching change |
| `docs/architecture.md`, `docs/migrations.md` | How search works, and the upgrade order |
