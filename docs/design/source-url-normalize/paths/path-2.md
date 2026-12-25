# Path 2: stored normalized column with owner-run backfill

## Idea
Add `rejected_document.source_url_norm`. An owner-run Alembic migration (after head `e5a3c91d7b24`) fills it for old rows with a frozen copy of the normalizer. `reject` writes raw and normalized values. `is_rejected` normalizes the input and does one equality lookup on the new indexed column. The raw `source_url` is never rewritten.

## Files
- `src/core/source_url.py` (new): pure function, never raises.
- `migrations/versions/<new>_add_source_url_norm.py`: `SET LOCAL lock_timeout='5s'`, add nullable column, backfill in batches of about 1000 with a frozen normalizer copy, sweep rows that are still NULL, `SET NOT NULL`, create index. Downgrade drops index and column.
- `src/data/models.py`: `source_url_norm` String(1024), indexed, NOT NULL.
- `src/plugins/relational_db/postgres.py`: `reject` sets both values. `is_rejected` compares `source_url_norm`.
- Tests: unit (edge cases), integration (4 variants), migration test (legacy row matches after upgrade, downgrade keeps raw), drift test between the frozen copy and the app function, privileges test stays green.

## Flow
1. `reject(id)`: DELETE RETURNING raw URL, insert audit row with raw and normalized values, one transaction.
2. `is_rejected(url)`: one equality query on `source_url_norm`.

## Fit and risk
- Old rows match after the backfill. App role stays INSERT and SELECT only. One indexed query.
- A later rule change needs a new revision with a new frozen copy and a re-backfill.
- Effort: M.
- Main risks: drift between the migration copy, the app function and stored values. Table lock during `SET NOT NULL` and index build. A NULL written by old code in the deploy window (closed by the second sweep).
