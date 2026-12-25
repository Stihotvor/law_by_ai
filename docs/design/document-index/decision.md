# Decision: document-index

## Overview

The Celery task `index_document` makes the vectors of one document match its row in
PostgreSQL. PostgreSQL is the source of truth, and Qdrant holds a copy. The task reads the
current state each time, so one task serves every event: a new text, an approval, a delete.

## Contract

| Call | Inputs | Output | Errors |
|---|---|---|---|
| `DocumentIndexer.index(document_id)` | id of a document of any tenant | `indexed`, `synced` or `removed` | `VectorStoreError`, `EmbeddingError`, `DocumentChangedError`, `AdvisoryLockTimeout`, database errors |
| `index_document(document_id)` (task) | the same | the same text | retries the four named errors 5 times, with a growing wait up to 600 s |
| `backfill_document_vectors()` (task) | none | number of queued documents | broker and database errors |
| `queue_document_index(document_id)` | the same | none | broker errors, after one try |
| `QdrantStore.delete_document(document_id, from_position=0)` | non-empty id | none, no match is no error | `ValueError`, `VectorStoreError` |
| `QdrantStore.set_document_facets(document_id, facets)` | facet keys only, `None` removes a key | none | `ValueError`, `VectorStoreError` |
| `PostgreSQLStore(on_document_deleted=, on_document_approved=)` | one listener or a sequence | store | none; a listener error is logged |

Point payload: `document_id`, `position`, `tenant` and the facets `status`, `area`,
`jurisdiction` and `type`. The tenant is the tenant of the document, or shared.

## What happens when PostgreSQL succeeds and Qdrant fails

1. The document stays saved, and `is_processed` stays false.
2. The task retries 5 times.
3. The nightly backfill queues the document again.

The same holds when the broker does not take the message: a fetch and an approval succeed,
the error is logged, and the backfill repairs the vectors.

## Rules

- `is_processed` is true only after all vectors are written, and only if the text still has
  the hash that was indexed. A changed text sets it back to false.
- A run with `is_processed` true writes only the facets. It embeds nothing.
- New points have no status until all are written, so no status filter finds a part of a
  document.
- The state is read again after the facets are written. An approval or a delete that commits
  in between is applied in the same run.
- A PostgreSQL advisory lock lets one run at a time work on a document. Without it, a slow
  run with an old text could write over the vectors of a new text. The lock takes the second
  connection of the worker pool (size 1, overflow 1).
- The point id depends on the tenant and the chunk id, so a repeat replaces points.
- The processor works on the documents of every tenant. No user request reaches its calls.

## Tenants and row level security

- Row level security hides a document of another tenant. A hidden document must not look
  deleted, because the run would then remove its vectors.
- Two `SECURITY DEFINER` functions see all documents: `document_ids_after` gives the ids for
  the backfill, and `document_tenants` gives the tenant of a document. They return no text.
- `PostgresChunkStore.exclusive` looks up the tenant and sets it for the whole run. So the
  tenant of the caller or of the task header does not matter.
- An approval can set the area. The run copies the area, the jurisdiction and the type to the
  points and to the stored chunks. The app role may update only these three columns of `chunk`.
- **`chunk` has no row level security.** Every read joins `legal_document`, whose policy then
  applies. A test checks that another tenant gets no chunk. New code that reads `chunk` alone
  would see the chunks of all tenants.
- The app role can call the two functions, so app code can learn ids and tenant ids of all
  documents. It cannot read their text this way.

## Not covered

- The delete event is not connected in this task. A repeat run already removes the vectors
  of a missing document.
- No real embedding model was called.
- A change of the model or its dimension needs a new collection.
