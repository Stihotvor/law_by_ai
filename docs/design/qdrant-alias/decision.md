# Decision: qdrant-alias

## Overview

`QDRANT_COLLECTION` is a Qdrant alias. The real collection has the name
`<alias>--<hash of the model and its document prefix>-<vector size>`. The Celery task `rebuild_document_vectors(model,
vector_size, document_prefix)` fills the collection of another model and then moves the alias.

## Contract

| Call | Output | Errors |
|---|---|---|
| `QdrantStore(settings, rebuild_for=None)` | store on the alias, or on the collection of `rebuild_for` | `VectorStoreError` |
| `ensure_collection()` | makes collection, indexes and alias if they are missing | `VectorStoreError` when the alias is for another model, prefix or size |
| `make_live()` | moves the alias, returns the collection before it; a repeat does nothing | `VectorStoreError` |
| `DocumentIndexer.copy(document_id)` | `INDEXED`, `SYNCED` or `REMOVED` | the errors of `index` |
| `rebuild_document_vectors(model, vector_size, document_prefix)` | `building`, `switched` or `done` | `ValueError` for bad arguments; retries like `index_document` |

## Rules

- **The name of the vector holds the model and the document prefix.** Two models can have the same vector size. Their
  vectors must not be compared, and a wrong comparison gives wrong hits with no error. Qdrant
  refuses a call with an unknown vector name, so a process with the old setting gets an error,
  and the hybrid search goes on with the text search.
- Every point of a complete document has a hash of the text. It is written last. So a
  rebuild can stop at any point, and a new start embeds only what is missing.
- One step works for about 60 seconds and queues the next one, so a long rebuild does not
  block the worker.
- The passes repeat until one embeds nothing. Then the alias moves, in one Qdrant call. One
  more pass finds documents that changed around the switch.
- The rebuild does not touch `is_processed` or the stored chunks. They belong to the live
  collection.
- The tenant of a point comes from the document row, as in the normal index run. A test
  checks the tenant rule after the switch.
- The query prefix is not in the name. It does not change the stored vectors, so a change of it
  alone needs no rebuild.
- The old collection stays. It makes the way back cheap. The operator deletes it.

## Limits

- Between the switch and the restart with the new settings only the text search works.
- A real collection with the name of the alias (made by an older version) is deleted just
  before the alias is made. Qdrant cannot do these two steps as one.
- One embedding server must serve both models during the rebuild.
- A failed rebuild is only in the worker log. It has no tenant, so no page shows it.
- A change of the chunk size needs a rebuild too, but the hash does not see it.

## Not chosen

- **Set the new model first, then rebuild.** The vector search would be off during the whole
  rebuild.
- **Write every change to both collections.** It needs a shared "rebuild is running" state.
  The repeated passes give the same result without it.
