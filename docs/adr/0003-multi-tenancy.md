---
status: accepted
---

# ADR-0003: Shared document storage, per-tenant state

## Context

The platform is multi-tenant from day 1. The original design stored every
document, chunk, and user record with a `tenant_id`, plus separate collections
per tenant in the vector store and subgraphs per tenant in the graph store.

Legal documents are largely public/shared reference material; only
tenant-owned state (notes, chats, processing states, annotations) is truly
private. Fully duplicating documents per tenant wastes the 4–6 GB RAM budget.

## Decision

- **Documents are shared storage**: a single `LegalDocument` corpus is
  read-accessible by all tenants (public legislation, case law, etc.).
- **Per-tenant state is isolated**: notes, chats, states, and annotations are
  keyed by `tenant_id` and never shared.
- **Enforcement**:
  - PostgreSQL — forced row-level security (RLS) on tenant-owned tables.
    `legal_document` has RLS too, enabled but not forced. A row with no tenant
    is shared, and every tenant can read it. A row with a tenant is private to
    that tenant. `PostgreSQLStore` and the database both enforce this.
  - Qdrant — one shared collection; every point has a `tenant` payload key,
    and a read returns own and shared points.
  - Memgraph — every node and edge has a `tenant` property, and only
    `MemgraphStore` enforces it (ADR-0019; see Amendments).
- **Automated leak tests** assert no tenant can read or write another tenant's
  state.

## Amendment: graph database is Memgraph

Changed on 2026-12-24 (ADR-0019). The enforcement list read "Neo4j — subgraph
per tenant (planned, not built)". The subgraph per tenant stays. The engine is
now Memgraph Community, where the application enforces the isolation.

## Amendment: tenant property in the graph

Changed on 2026-12-24, when `MemgraphStore` was built. The enforcement list read
"Memgraph — subgraph per tenant, enforced in the application (ADR-0019; planned,
not built)". One database holds all tenants. A read returns own and shared data,
as in Qdrant.

## Amendment: row-level security on `legal_document`

Changed on 2026-12-24, with the review audit. The enforcement list read
"`legal_document` has no RLS" and "only `PostgreSQLStore` enforces this". The
read and write rules did not change. The owner role is exempt, because its
migrations must reach every row.

## Consequences

- Efficient storage and embedding of the shared corpus (embedded once).
- Clear security boundary: shared vs. tenant-owned data.
- Requires careful query auditing so `tenant_id` is never omitted on private
  tables; leak tests enforce this.

## Alternatives Considered

- **Full per-tenant duplication** — simplest isolation but wasteful (embedded
  copies of every document per tenant).
- **Single shared table, no RLS** — not acceptable for privacy.

## Related

- [Architecture](../architecture.md) — Multi-Tenant Isolation, PostgreSQL
- [Intention](../intention.md) #21, #50, #51
