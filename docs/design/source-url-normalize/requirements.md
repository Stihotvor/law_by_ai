# Requirements: normalize source URLs for the rejection check

Source: the issue "Normalize source URLs for the rejection check".

## Business Goals

- An admin who rejects a document must not see it again on the next fetch run. A rejected document comes back today when the URL differs by trailing slash, host case, fragment or a tracking parameter.
- Why now: the fetch agent calls `is_rejected` for every candidate URL, so each missed match costs a fetch and a review.
- Decided: scope is the rejection check. The uniqueness of `legal_document.source_url` is NOT added in this task.

## Technical Constraints

- Stack: Python 3.13, SQLAlchemy, PostgreSQL, Alembic. Head revision is `e5a3c91d7b24`.
- One pure function normalizes a URL. It lives in `src/core/`, has no I/O and is reused by write and lookup.
- Rules: lower-case scheme and host, drop the fragment, drop all trailing slashes on the path (the root path becomes empty, so `https://x` and `https://x/` match), drop the default port, strip a fixed tracking list (`utm_*`, `fbclid`, `gclid`, `mc_cid`, `mc_eid`; `ref` is not stripped because some sources use it as a document id), keep other query parameters and sort them. Path case is kept.
- The audit table is append-only for `lawbyai_app` (no UPDATE, DELETE). Only the owner role changes old rows. The retention rule keeps them forever.
- Old audit rows must still match. Either the lookup also matches old raw rows, or an owner-run migration normalizes them.
- `rejected_document.source_url` is `String(1024)` with a plain index. The normalized value must fit 1024 characters.
- Each Celery task keeps its integration test. Mock only the network edge.
- Decided: no unique constraint on `legal_document.source_url` now. A global unique index breaks multi-tenancy, because two tenants may fetch one URL. A follow-up issue names a per-tenant unique index.

## Edge Cases

- `https://x/a` and `https://x/a/` are one URL.
- `HTTPS://X.Example/a` and `https://x.example/a` are one URL.
- `https://x/a#s1` and `https://x/a` are one URL.
- `https://x/a?utm_source=m&id=3` and `https://x/a?id=3` are one URL. `?id=3` and `?id=4` stay two URLs.
- `?b=1&a=2` and `?a=2&b=1` are one URL.
- A URL with a root path only: `https://x` and `https://x/` are one URL.
- Percent-encoding case: `%2f` and `%2F` are one URL.
- An input that is not a valid URL (empty, no scheme, no host) does not raise from `is_rejected`. It is compared as given, trimmed of whitespace.
- A URL longer than 1024 characters after normalization is not truncated. The existing 1024 limit stays the owner of that check.

## Failure Modes

- If normalization raises for any input, the fetch of that document must still fail closed: the fetcher treats the URL as not rejected only when the function returns, never on an unhandled error path that skips the check. Test: a malformed URL does not raise from `is_rejected`.
- If the audit insert fails, the reject transaction rolls back as today. The document row stays.
- A migration that rewrites old audit rows must be reversible or must keep the raw value. Test: downgrade restores the raw value, or no rows are rewritten.
- Two different documents must not be merged by over-normalization. Test: `?id=3` and `?id=4` stay distinct.
- The user (admin or fetch caller) sees the same `DocumentRejectedError` as today. No new error type.

## Success Metrics

- 100% of the variants in the Edge Cases section (at least 9 cases) are covered by unit tests of the pure function.
- 1 integration test: reject a document stored with URL A, then `is_rejected` returns true for 4 variants (trailing slash, host case, fragment, tracking parameter).
- 1 integration test: an audit row inserted with a raw legacy URL still matches the normalized lookup.
- 0 new quality-gate findings: ruff check, ruff format --check, pyright, pytest all pass. Coverage and mutation gates of the repo stay green.
- Lookup cost: `is_rejected` stays one indexed query, no sequential scan on `rejected_document` (checked with EXPLAIN in the integration test or the design note).
