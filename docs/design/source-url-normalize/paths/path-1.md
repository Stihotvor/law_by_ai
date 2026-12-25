# Path 1: query-time normalization, no schema change

## Idea
A pure `normalize_source_url` in `src/core/source_url.py` runs when `reject` writes the audit row and when `is_rejected` looks up. The audit table does not change. The lookup matches the normalized input OR the raw trimmed input, so legacy raw rows match only when the incoming raw string equals the stored raw string.

## Files
- `src/core/source_url.py` (new): pure function. It never raises. Invalid input returns the trimmed string.
- `src/plugins/relational_db/postgres.py`: `reject` stores the normalized value. `is_rejected` runs `source_url IN (norm, raw_trimmed)`.
- `src/data/models.py`: docstring only.
- Tests: unit tests of the function (edge cases, idempotence), integration test for 4 variants, integration test for a legacy raw row.

## Flow
1. `reject(id)`: DELETE RETURNING raw URL, insert audit row with the normalized URL, one transaction.
2. `is_rejected(url)`: `n = normalize(url)`, `r = url.strip()`, `EXISTS(... WHERE source_url IN (n, r))` on the existing index.

## Fit and risk
- No migration. The app role only INSERTs and SELECTs.
- Legacy gap: a legacy row `R0` with a trailing slash does not match an incoming slash-less URL. The requirement "old audit rows must still match" is met only for identical raw strings.
- Effort: S.
- Main risk: the legacy gap. A messy rejected URL can come back until an owner backfill runs.
