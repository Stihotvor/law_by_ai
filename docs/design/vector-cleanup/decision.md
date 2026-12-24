# Decision: vector-cleanup

## Overview

A rejected or deleted document must leave no vectors. The store tells the task
`index_document` about each delete. The task finds no row and removes the vectors. There is
no second task and no call to Qdrant from the UI, so a reject never waits for Qdrant.

## Contract

| Call | Change |
|---|---|
| `PostgreSQLStore.reject`, `delete_document` | call the `on_document_deleted` listeners after the commit; `delete_document` only when a row was deleted |
| `queue_document_index(document_id, tenant=None)` | the message carries a tenant (argument, else the current one), so a failure belongs to somebody |
| `failed_tasks` | accepts `index_document` with the argument `document_id` (migration `a4f7e2c91b38`) |
| `rerun` | sends the arguments that `TASK_ARGS` names for the task |
| `PostgresChunkStore.missing(ids)` | returns the ids that have no document |
| `QdrantStore.document_id_pages(size)` | yields the ids of all documents that have points |
| `DocumentFetcherAgent.parse_document(...)` | returns `ParsedText(text, scanned)`; `parse` returns its text as before |

## When Qdrant is down

1. The reject succeeds. PostgreSQL has no row any more, and every search result is checked
   against PostgreSQL, so the document is not shown.
2. The task retries 5 times. Then the Failed tasks page of the tenant shows a row
   `index_document` with the document id and a Re-run button.
3. The nightly backfill also looks for documents that have vectors but no row, and queues
   them. This covers a message that never reached the queue.

A run without a tenant (the backfill) writes only a log line when it fails, because the
registry holds rows per tenant.

## Origin of the text

The fetch task saves `text_origin` in the metadata: `scan` when OCR read the text, else
`text`. The Documents page shows it in the detail, for the admin who reviews the document.
Documents from before this change have no value, and the page shows no line for them.
