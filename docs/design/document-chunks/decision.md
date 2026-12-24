# Decision: document-chunks

## Overview

`DocumentProcessorAgent.chunk` splits a stored document into chunks with offsets and
metadata. The table `chunk` stores them. Embedding and Qdrant are a later task.

## Contract

| Call | Inputs | Output | Errors |
|---|---|---|---|
| `DocumentProcessorAgent().chunk(document)` | dict as `PostgreSQLStore.get_document` returns it: `id`, `content`, `source_url`; optional facets | `list[DocumentChunk]`, `[]` for a text with nothing visible | `KeyError` when a needed key is missing |
| `PostgreSQLStore.chunk_store()` | none | `PostgresChunkStore` | as `answer_store()` |
| `replace(document_id, chunks)` | chunks of that document only | `None`, one transaction | `ValueError` (foreign chunk), `ChunkDocumentMissingError`, `SQLAlchemyError` |
| `list_for_document(document_id)` | id | chunks in text order | `SQLAlchemyError` |

Checked against the code: `get_document` returns `content` (never `NULL`), `source_url`
and `metadata` (a dict or `None`). It has no facet columns yet.

## Rules

- `chunk.text == content[start:end]`, always. Outer whitespace is left out by moving the
  offsets. A `CHECK` compares the text length with the offsets.
- At most 1200 characters, with an overlap of at most 150. A cut goes to the last blank line,
  line end, sentence end or space in the second half of the window, in this order. A text
  with no such place is cut at the limit.
- 1200 is a start value. It is below the quote limit of a stored answer (4000), and small
  enough for models that read about 512 tokens. The embedding eval can change it.
- `area`, `jurisdiction`, `doc_type` and the date (`published_at`) come from the document,
  else from its `metadata`, else they are `NULL`.
- The table has no `tenant_id` and no RLS, like `legal_document`. A reader joins
  `legal_document` and applies its tenant rule.
- `ON DELETE CASCADE`: delete and reject remove the chunks.
- `search_vector` holds the base forms of the chunk text. Hybrid search uses it to pick the
  best quote of a document that only the full-text search found. It is here, so existing
  chunks never need a second fill.

## Alternatives

- Store offsets only and cut the text at read time. Rejected: PostgreSQL must decompress the
  whole document (up to 5,000,000 characters) for each quote.
- A splitter library. Rejected: a new dependency for 30 lines.

## Tests

`tests/unit/agents/test_processor_chunking.py`, `tests/unit/plugins/test_postgres_chunks.py`,
`tests/integration/test_chunk_cascade.py`. Older tests that empty `legal_document` now use
`TRUNCATE ... CASCADE`, and the full-text migration test names its target revision, because
its revision is no longer the head.

## Open

- The fetch task does not store `published_at` or `doc_type` yet, so the date and type of
  new chunks are `NULL` until the facet task adds them.
