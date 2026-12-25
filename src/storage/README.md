# Storage

Storage module for raw documents and blobs (source files, OCR output, rendered
text) — the durable artifact layer that sits alongside `PostgreSQLStore`
(metadata/chunks). Provides an interface for persisting and retrieving document
files; concrete backends (local filesystem, object store) are added as the
platform evolves.

## Qdrant adapter

`qdrant.py` holds `QdrantStore`, the sync vector store (one shared collection).
Tenant rule: writes need a tenant (argument or context) or `SHARED`, else
`PrincipalRequiredError`. Reads match the own tenant plus `*shared*`; with no
tenant they match `*shared*` only. One private `_filter` builds every read filter.

## Memgraph adapter

`memgraph.py` holds `MemgraphStore`, the sync graph store over Bolt (one database,
`neo4j` driver). The tenant rule is the one of the Qdrant store, for nodes and
edges. Call `ensure_schema()` before the first write. Every call has one hard
deadline (`MEMGRAPH_TIMEOUT`). Design record: `docs/design/memgraph-store/`.

`replace_law` publishes one law and every link into it in one transaction. `remove_document`
deletes everything that carries a document id. `keys_of_document` and `document_ids` tell
what the graph holds. Only the graph sync calls these
(`docs/design/graph-removal-rebuild/`).
