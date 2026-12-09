# Storage

Storage module for raw documents and blobs (source files, OCR output, rendered
text) — the durable artifact layer that sits alongside the `DatabasePlugin`
(metadata/chunks). Provides an interface for persisting and retrieving document
files; concrete backends (local filesystem, object store) are added as the
platform evolves.

## Qdrant adapter

`qdrant.py` holds `QdrantStore`, the sync vector store (one shared collection).
Tenant rule: writes need a tenant (argument or context) or `SHARED`, else
`PrincipalRequiredError`. Reads match the own tenant plus `*shared*`; with no
tenant they match `*shared*` only. One private `_filter` builds every read filter.
