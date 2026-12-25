# Requirements: qdrant-store

Source: the issue "Qdrant integration". Facts come from `src/config/settings.py` (Qdrant keys), `docker/docker-compose.yml`, `src/core/security/tenant.py`, `src/plugins/relational_db/postgres.py` (tenant read and write rules), `src/data/models.py` (`legal_document`), ADR-0003 and ADR-0014 (checked 2026-12-09).

Owner answers (2026-12-09): a search returns own and shared points, the tenant comes from the argument else the context, and a new setting holds the vector size.

## Business Goals
- The charter plans semantic search over legal documents. Today no vector store exists. This task adds the store, not the search feature.
- A search filters by tenant and by facets (area, jurisdiction, type, status) at query time, so the faceted filters of the MVP can use it.
- Tenant data never leaks. A search for tenant A returns points of tenant A and shared points (they carry the `*shared*` tenant value). It never returns points of tenant B. This is the same rule as `PostgreSQLStore`.
- The issue `Blocks` the retrieval and health-check work. Those need a stable `ensure_collection`, `upsert`, `search` and `count` contract.
- Non-goals: chunking, embeddings (the embedding provider is a separate open issue), health check, rerank, a search UI, delete or re-index jobs.

## Technical Constraints
- Direct integration per ADR-0014. No plugin protocol. The old `src/core/plugins/protocols/vector_db.py` is not used.
- New module `src/storage/qdrant.py`. New dependency `qdrant-client` (owner approved in the issue).
- New compose service `qdrant`, pinned by tag and digest like the other images, with a `mem_limit` that fits the 4-6 GB budget and a named volume.
- Settings exist: `QDRANT_URL`, `QDRANT_API_KEY`, `QDRANT_COLLECTION`. New: `QDRANT_VECTOR_SIZE` (positive integer) and `QDRANT_TIMEOUT` (positive number). Distance is cosine.
- Tenant resolution: the argument, else `get_current_tenant()`. With no tenant, a search returns shared points only.
- A tenant write is strict: a point gets the resolved tenant in its payload. No caller can write a point for another tenant.
- Shared points carry one canonical `tenant` value (`*shared*`), a module constant that no valid tenant id can match. Every point has a `tenant` key.
- A write with no tenant (no argument, no context) raises. A shared write needs the explicit `SHARED` marker, so a lost Celery context never writes a point every tenant can read.
- Tenant ids are checked with one shared rule (`[A-Za-z0-9_-]{1,64}`, today in the fetch agent).
- Payload indexes on `tenant` and on each facet key, so filters stay fast.
- Point ids are stable: the same document chunk id gives the same Qdrant id (UUID derived from the id string), so a re-upsert replaces and does not duplicate.
- An API key over plain `http` to a non-loopback host is refused, as in the LLM client. The compose stack sets no Qdrant key.
- Integration tests run in the Docker `test` profile against a real Qdrant. Mock nothing in those tests.

## Edge Cases
- `ensure_collection` on an existing collection with the same size: no error, no data loss.
- `ensure_collection` on an existing collection with a different vector size: a clear error. No recreate.
- Two parallel `ensure_collection` calls: both succeed.
- A call on a missing collection (other than `ensure_collection`): a store error. No auto-create.
- A vector with the wrong length on upsert or search: `ValueError` before any network call.
- An empty upsert list: no call, no error.
- A facet filter with an unknown key: `ValueError` (only area, jurisdiction, type, status).
- A facet value that is empty, or a list that is empty or holds an empty string: `ValueError`.
- A facet value that is a list: match any of the values.
- `limit` below 1 or above a cap: `ValueError`.
- A search with no tenant: shared points only.
- Upsert of the same id twice: one point, the latest payload.

## Failure Modes
- Qdrant is down or slow: the client raises a store error with the operation name only. No API key, URL secret or payload in the message.
- A timeout on every call (`QDRANT_TIMEOUT`), so a worker never hangs.
- Qdrant memory over its limit: the container restarts. Points persist on the volume.

## Success Metrics
- All five acceptance scenarios of the issue pass in the Docker integration suite:
  - Given a Qdrant service, When I upsert 10 vectors, Then a count query returns 10.
  - Given a query vector equal to vector 3, When I search top 1, Then the result is point 3.
  - Given payloads with tenant A and tenant B, When I search with filter tenant=A, Then 0 results have tenant B.
  - Given a facet filter (area=tax), When I search, Then all results have area=tax.
  - Given the collection exists, When `ensure_collection` runs again, Then no error and no data loss.
- A tenant leak test: tenant A search returns 0 points of tenant B, with and without facets.
- The common gate passes: ruff, ruff format, pyright, pytest, coverage and mutation gates per CONTRIBUTING.md.
