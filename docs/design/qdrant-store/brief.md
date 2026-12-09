# Brief: qdrant-store

Size: M. The task adds one off-the-shelf container and one adapter module. It adds no app service, no relational data model and no new cross-module port, so the four design-divergence paths are not used.

## Overview
Add a Qdrant container to the compose stack and a `QdrantStore` class in `src/storage/qdrant.py` with `ensure_collection`, `upsert`, `search` and `count`. Each call filters by tenant (own + shared) and by facets (area, jurisdiction, type, status).

## Analysis
- Settings already hold `QDRANT_URL`, `QDRANT_API_KEY` and `QDRANT_COLLECTION`. The vector size is missing, and the embedding provider is not chosen yet.
- `PostgreSQLStore` sets the tenant rule: the argument, else the context. Reads return own and shared rows. Writes are strict. The Qdrant store copies this rule, so retrieval gives the same isolation as the relational store.
- Qdrant has no row-level security. The payload filter in the store is the only tenant isolation. So every read path must go through one filter builder, and a test must prove that no path skips it.
- Qdrant cannot match "key is null or missing" cheaply in one condition (`is_empty` matches both, `is_null` only explicit null). A canonical form for shared points removes this doubt.
- The compose budget is tight: postgres 128m, app 256m, worker 304m. Qdrant with on-disk payload and a small HNSW index runs in about 256m for an MVP corpus.

## Goals vs. Non-Goals
Goals: compose service, adapter with four calls, tenant and facet filters, payload indexes, idempotent collection setup, integration tests for the five acceptance scenarios and a tenant leak test.
Non-goals: chunking, embeddings, health check, rerank, delete jobs, a search UI, hybrid (sparse) search.

## Alternatives Weighed

### A. Thin adapter class over `qdrant-client` (sync), one collection
- Mechanism: `QdrantStore(settings)` holds one `QdrantClient`. A private `_filter(tenant, facets)` builds every filter. Shared points have no `tenant` key, and the filter is `should: [tenant == A, is_empty(tenant)]`.
- Trade-off: smallest code. One collection for all tenants, so isolation depends on the filter only.
- Fails when: a new method forgets `_filter`. A test that lists public methods and checks each one goes through `_filter` covers this.

### B. One collection per tenant plus one shared collection
- Mechanism: the tenant picks the collection name. A search queries the tenant collection and the shared collection, then merges by score.
- Trade-off: physical isolation, no filter to forget. But two queries per search, score merge across HNSW graphs, and one index per tenant, which costs RAM on a 4-6 GB host.
- Fails when: tenants grow. Qdrant docs advise payload partitioning over many collections. The merged top-k is also less exact.

### C. Payload partitioning with `is_tenant` index (Qdrant multitenancy mode)
- Mechanism: as A, but the `tenant` payload index is a keyword index with `is_tenant=true`, so Qdrant builds per-tenant HNSW segments. Shared points need a canonical tenant value (for example the literal `shared`) so they sit in their own partition.
- Trade-off: faster tenant-filtered search at scale, same code size as A. A canonical shared value replaces "missing key", which makes the filter a simple `match any [A, shared]`.
- Fails when: a real tenant id equals the shared literal. `tenant.py` does not validate ids, so the store itself rejects that literal as a tenant id on every call.

## Key Decisions
- Pick C. It keeps A's small code and uses the Qdrant feature built for this case. The canonical shared value makes the filter one `MatchAny`, which is easier to test than a `should` with `is_empty`.
- Sync client: Celery tasks and Streamlit are sync. Async gives nothing here.
- Point id: `uuid5(NAMESPACE, chunk_id)`. The chunk id stays in the payload as `chunk_id`.
- `ensure_collection` never recreates. A size or distance mismatch raises.
- Errors: `VectorStoreError(operation)`, no URL, key or payload in the message.

## Reconcile (after review)
- `decision.md` drops `is_tenant` and keeps the canonical shared value (`*shared*`, outside the tenant id rule). Reason: review finding on MVP cost, and `MatchAny` over two partitions gains nothing.
- Writes need a tenant or the explicit `SHARED` marker. Reason: review finding on a lost Celery context.
