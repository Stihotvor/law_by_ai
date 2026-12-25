# Decision: one row per source URL

## Requirements

- A second fetch of one URL updates the stored row. It does not add a row.
- The database guards the rule, also when two workers save at the same time.
- Existing duplicates are merged, and no row is lost for good.
- The strict tenant rule for writes stays (`IS NOT DISTINCT FROM`).

Non-goals: detecting unchanged content, a version history, a merge across tenants.

## Owner decision (confirmed 2026-12-25)

Option A: the migration keeps the newest row of each group and removes the others
from `legal_document`. The removed rows go to `legal_document_duplicate` in full,
and the downgrade restores them.

## Paths

1. **A normalized column with a unique index (chosen).** `source_url_norm` next to
   the raw `source_url`, as `rejected_document` has it. The raw URL stays the link
   that the user opens.
2. Normalize `source_url` itself. No new column, but the normal form drops a
   trailing slash and the fragment, so some stored links would stop working.
3. Hide duplicates in the list (option B). The data stays wrong, and a version
   store needs one row per document.

## Contract

`PostgreSQLStore.upsert_document_by_source_url(document, tenant_id=None) -> SavedDocument`

- Input: the payload of `save_document`. `title`, `content`, `source` and
  `source_url` are needed. `id`, `status` and `tenant_id` in the payload are not used.
- Output: `document_id` and `outcome` (`new` or `updated`).
- Errors: `StoreDocumentRejectedError` (rejected URL), `ValueError` (empty URL), and
  the database errors that `save_document` raises.
- Tenant: the argument, else the context. Only a row of exactly that tenant matches.
- Locks: row lock, then the URL advisory lock, as in `save_document` and `reject`.
  An insert that loses a race fails on the index and is tried again as an update.

`save_document` and `update_document` get one new error,
`StoreDocumentDuplicateError`, when the URL belongs to another row of the tenant.
The message has the document id only.

The model sets `source_url_norm` whenever `source_url` is set, so no store method can
forget it. The index uses `NULLS NOT DISTINCT`, so shared rows are guarded too. It
skips empty URLs, because an empty URL names no document.

The task `fetch_document` returns `saved` for a new row and `updated` for a known one.

## Review state

An update that changes the text sets the row back to `needs_review`. Before this
change, a second fetch made a new row that needed a review. Without the reset, text
that nobody has read would show as approved.

## Derived data

Chunks and links of a removed row go by cascade. The trigger on `legal_document` queues
the row for the graph sync. A migration cannot reach Qdrant, so the vectors stay until
`backfill_document_vectors` finds that their document is gone. The search reads each
document from PostgreSQL, so it never shows them. A restored row is marked as not
processed, and the same task indexes it again.

## Risks and follow-ups

- `approve(document_id)` does not name the text it approves. If a fetch changes the
  row while an admin reads it, the approval is for text they did not see. The window
  is small. A fix needs a version argument on `approve`.
- A URL in non-Latin script of more than about 2700 bytes can be too large for a
  B-tree entry. The save then fails. The index on `rejected_document` has the same limit.

## Tasks

1. Model, migration and archive. Done when the upgrade with duplicates and the
   downgrade pass on a scratch database.
2. Store method and errors. Done when concurrent saves of one URL give one row.
3. Fetch task and status text. Done when a second fetch reports `updated`.

## QA cases

| Case | Test |
|---|---|
| Newest row stays, the rest is archived unchanged | `test_migration_one_row_per_url.py` |
| Equal dates, two tenants, shared rows, empty URLs | same file |
| No chunk or link of a removed row is left; the graph sync is queued | same file |
| Downgrade restores every row, then upgrade again | same file |
| Index refuses a second row, also for the NULL tenant | same file |
| Same URL in four forms gives one row | `test_document_upsert.py` |
| 20 saves in 5 threads give one row and one `new` | same file |
| Rejected URL and empty URL write nothing | same file |
| Changed text of an approved row needs a review | same file |
| Two fetches through the Celery task give one row | `test_fetch_task_integration.py` |
| App role cannot read the archive | `test_tenant_leak.py` |
