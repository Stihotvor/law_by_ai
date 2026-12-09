# Decision: qdrant-store

## Overview
Add a pinned Qdrant container to the compose stack and a sync `QdrantStore` adapter in `src/storage/qdrant.py`. The adapter has four calls: `ensure_collection`, `upsert`, `search` and `count`. All tenants share one collection. One private filter builder applies the tenant rule (own + shared) and the facet rule to every read.

## Goals and Non-Goals
Goals: the five acceptance scenarios of the issue, a tenant leak test for `search` and `count`, idempotent collection setup, a wiring that works inside the compose network, and a memory limit that fits the 4-6 GB budget.
Non-goals: chunking, embeddings, health check, rerank, delete jobs, search UI, sparse or hybrid search, collection aliases and re-index on a model change (follow-up), and removal of the old `vector_db.py` protocol (it belongs to the plugin clean-up after ADR-0014).

## Technical Plan

### Contract
- `QdrantStore(settings: Settings | None = None)`. The constructor reads the settings once: `qdrant_url`, `qdrant_api_key`, `qdrant_collection`, `qdrant_vector_size`, `qdrant_timeout`. It builds one `QdrantClient(url, api_key, timeout)`. It refuses an API key over `http` to a non-loopback host. It is a context manager and has `close()`.
- `ensure_collection() -> None`. Create the collection with `QDRANT_VECTOR_SIZE` and cosine distance. On a create conflict (409, already exists) treat the collection as existing. Then verify size and distance: another size or distance raises `VectorStoreError` with the message "qdrant ensure_collection failed: collection vector size or distance differs". Always create the five keyword payload indexes (`tenant`, `area`, `jurisdiction`, `type`, `status`) idempotently, so a missing index is created. It never recreates or deletes. Two parallel calls both succeed.
- No auto-create in `upsert`, `search` or `count`. A missing collection raises `VectorStoreError`.
- `upsert(points: Sequence[VectorPoint], *, tenant_id: str | Shared | None = None) -> int`. `VectorPoint` is a frozen dataclass: `chunk_id: str`, `vector: Sequence[float]`, `payload: Mapping[str, str | int | float | bool]`. Facet keys (area, jurisdiction, type, status) are optional in the payload. A present facet key must be a non-empty `str`, else `ValueError`. A point without a facet key never matches a filter on that key. The tenant is the argument, else `get_current_tenant()`. With neither: `PrincipalRequiredError` (from `core.security.principal`). `SHARED` writes shared points. Only `upsert` accepts `SHARED`. The store writes `payload["tenant"]` and `payload["chunk_id"]` itself and rejects a caller payload that holds either key. The facet keys in the payload (`area`, `jurisdiction`, `type`, `status`) must be non-empty `str`, else `ValueError`. The point id is `uuid5(_NAMESPACE, f"{tenant}:{chunk_id}")`, where `tenant` is the resolved tenant id or `SHARED_VALUE`. Neither can hold `:`, so the encoding is unambiguous. The same `chunk_id` for two tenants gives two points (CodeRabbit finding on the PR: a tenant-free id let tenant B overwrite the point of tenant A). It returns the number of points written. An empty list makes no call and returns 0.
- `search(vector: Sequence[float], *, limit: int = 10, facets: Mapping[str, str | Sequence[str]] | None = None, tenant_id: str | None = None) -> list[VectorHit]`. `VectorHit` is a frozen dataclass: `chunk_id`, `score`, `payload`. The payload drops `tenant` and `chunk_id`. `limit` is 1 to 100. `facets` maps a key in {area, jurisdiction, type, status} to a non-empty `str`, or to a non-empty list of non-empty `str`. A list matches any value. Any other value raises `ValueError`.
- `count(*, facets=None, tenant_id=None) -> int`. Same `facets` and `tenant_id` types as `search`. Exact count under the same filter.
- `SHARED` is the one instance of a final class `Shared` (an enum member `Shared.SHARED` is fine). Read calls take a tenant id `str` or `None`.
- Read tenant rule: the tenant is the argument, else the context. The filter is `tenant in {tenant, SHARED_VALUE}`. With no tenant: `tenant == SHARED_VALUE`.
- Validation before any network call: vector length equals the size, every value is finite, the tenant id passes `validate_tenant_id` and is not the shared literal, the facet keys and values, and the limit. A failure raises `ValueError`.
- Client calls: `create_collection(vectors_config=VectorParams(size, Distance.COSINE, on_disk=True), on_disk_payload=True, hnsw_config=HnswConfigDiff(m=16))`, `create_payload_index(field_schema=KEYWORD)`, `upsert(wait=True)`, `query_points(with_payload=True, query_filter=...)`, `count(exact=True)`.
- Errors: `VectorStoreError(RuntimeError)` with the attribute `operation` in {configure, ensure_collection, upsert, search, count}. Message: `f"qdrant {op} failed: {type(exc).__name__}"`. It is raised `from None`. Caught: `qdrant_client` `UnexpectedResponse`, `ResponseHandlingException` and `httpx.HTTPError`. gRPC is not used.
- `_NAMESPACE = uuid.UUID("6f0b6c1e-2d5a-4c1b-9a8e-3e7d2b9c4a51")`. It never changes, because a change moves every point id.

### Shared value
`SHARED_VALUE = "*shared*"`. The `*` character is outside the tenant id rule `[A-Za-z0-9_-]{1,64}`, so no real tenant can collide with it. Every point has a `tenant` key, so the filter is one `MatchAny` and never needs `is_empty`. Shared points carry the `*shared*` tenant value.

### Tenant id rule
Move `_TENANT_RE` from `src/agents/fetch/document_fetcher.py` to `src/core/security/tenant.py` as `validate_tenant_id(value) -> str`. It raises `ValueError` for a bad id and for a non-`str` value. The fetch agent keeps its `None` early return, catches `ValueError` and re-raises `InvalidTenantError` with the same message. `_resolve_tenant` stays in `postgres.py`. The store has its own two-line resolver, because the write rule differs (no fallback to shared).

### Loopback check
Move `_is_loopback` to `src/core/net.py` as `is_loopback`, and add `require_https_for_key(url, api_key) -> None`. It raises `ValueError("API key needs https for a non-loopback host")` with no URL. `llm/config.py` keeps its `_check_key_transport` signature and message, and calls `core.net.is_loopback`. The store maps the helper error to `VectorStoreError("configure")`.

### Settings
- `QDRANT_VECTOR_SIZE`: `_int_at_least("QDRANT_VECTOR_SIZE", 1024, 1)`. Assumption: the default is a placeholder until the embedding provider is chosen. A mismatch with an existing collection raises, so a wrong size never mixes vectors.
- `QDRANT_TIMEOUT`: `_positive("QDRANT_TIMEOUT", "10", float)`. `.env.example` never leaves it empty.
- Both go in the settings docstring table, `docker/.env.example` and `x-app-env`. The existing `QDRANT_*` lines in `.env.example` and `x-app-env` are modified, not added.

### API key
The compose stack sets no Qdrant key. Qdrant sits on `backend` only with no published port. `QDRANT_API_KEY` stays empty in `.env.example`, with a comment: a key needs an https URL (or loopback). Compose sets no `QDRANT__SERVICE__API_KEY`.

### Compose
- Service `qdrant`: image `qdrant/qdrant:<tag>-unprivileged@sha256:<digest>` (UID 1000). The implementer pins the latest stable tag that matches the client minor. `<<: *hardening` if the other services use it, tmpfs `/tmp` and `/qdrant/snapshots`, `mem_limit: 384m` with `memswap_limit` equal, `pids_limit` and `cpus` like the peers. Named volume `qdrant_storage` at `/qdrant/storage`. `QDRANT__TELEMETRY_DISABLED=true`. Network `backend` only, no published port.
- Healthcheck: a bash `/dev/tcp` probe of `/readyz`, interval 10s, timeout 3s, retries 10, start_period 10s. If bash is missing in the image, the implementer reports back (escalate).
- `app`, `celery-worker` and `test`: `depends_on: qdrant: condition: service_healthy` and per-service `QDRANT_URL: http://qdrant:6333`. It overrides `x-app-env`.
- Dependency: `qdrant-client` pinned `>=1.15,<1.16`, to match the server image minor. The implementer checks the matching pair and pins both.

### Memory
Estimate: 1024 dims x 4 B = 4 KiB per vector on disk (mmap). HNSW in RAM is about m*2*8 B plus overhead, about 0.3 KiB per point. For 200 000 points: graph about 60 MiB, payload index about 30 MiB, process base about 100 MiB. Page cache counts against the cgroup and is reclaimable. Gate: none. Follow-up trigger: RSS over 300 MiB in `docker stats`, run from the host after the integration suite, not inside the test container. Escape path: int8 scalar quantization.

## Alternatives Considered
- A. One collection, shared points have no `tenant` key, filter with `should: [match, is_empty]`. Rejected: two filter forms, and a point that loses its key turns shared by accident.
- B. One collection per tenant plus a shared collection. Rejected: two queries per search, a score merge across graphs, and RAM per tenant on a small host.
- C. One collection with `is_tenant` partitioning and a canonical shared value. Partly taken: the canonical value is kept. `is_tenant` is dropped for now. An MVP corpus does not need it, and a `MatchAny` over two partitions does not gain from it. It can be turned on later without a data change.

The pick is C without `is_tenant`. It gives one simple filter and the least code. It gives up physical isolation: the filter in the store is the only tenant guard, as for `legal_document` today. The leak tests are the control for this.

## Risks and mitigations
- OOM restart: the container restarts and the volume persists the points.
- API key over http: the store refuses it. Compose sets no key.
- Tenant leak: one `_filter` builds every read filter, and the leak tests cover `search` and `count`.

## Detailed Implementation
- `pyproject.toml` (modify): add `qdrant-client>=1.15,<1.16`. The issue approves it.
- `src/core/security/tenant.py` (modify): add `TENANT_ID_RE` and `validate_tenant_id`. One rule for all stores.
- `src/agents/fetch/document_fetcher.py` (modify): use `validate_tenant_id`. No behaviour change.
- `src/core/net.py` (create): `require_https_for_key` and `is_loopback`. One rule for every client that sends a key.
- `src/core/llm/config.py` (modify): call `core.net.is_loopback`. No behaviour change. Existing tests prove it.
- `src/config/settings.py` (modify): `qdrant_vector_size` and `qdrant_timeout`, docstring rows.
- `src/storage/qdrant.py` (create): `QdrantStore`, `VectorPoint`, `VectorHit`, `Shared`, `SHARED`, `SHARED_VALUE`, `VectorStoreError`, private `_filter` and `_resolve_read_tenant`.
- `src/storage/README.md` (modify): name the Qdrant adapter and the tenant rule.
- `docker/docker-compose.yml` (modify): `qdrant` service, volume, depends_on, env.
- `docker/.env.example` (modify): `QDRANT_URL=http://localhost:6333` (the settings default; `test_settings_drift` requires the match, and compose overrides it per service with `http://qdrant:6333`), the two new keys, `QDRANT_API_KEY` note.
- `tests/unit/test_qdrant_store.py` (create): validation, filter builder, error mapping, tenant resolution, id mapping, with a fake client at the network edge.
- `tests/unit/test_tenant_validation.py`, `tests/unit/test_net.py` (create): the moved helpers.
- `tests/integration/test_qdrant_store.py` (create): the five acceptance scenarios, the leak test (tenants A, B and shared; `search` and `count`; with and without facets; with no tenant), the size mismatch, and the `PrincipalRequiredError` write. It sets a unique `QDRANT_COLLECTION` and `QDRANT_VECTOR_SIZE=4` with `monkeypatch.setenv`, and drops the collection at teardown with a raw `QdrantClient`.
- `docs/architecture.md` (modify): one line, Qdrant built.

## Assumptions
- `QDRANT_VECTOR_SIZE` default 1024 is a placeholder until the embedding provider is chosen.
- 384m is enough for the MVP corpus. The memory estimate above is the basis.

## Open items
- Follow-up: collection alias and a re-index job for an embedding model change.
- Follow-up: remove `src/core/plugins/protocols/vector_db.py` with the plugin clean-up.
