---
status: accepted
---

# ADR-0014: Hardcoded PostgreSQL integration; plugin system deprecated

## Context

The original architecture (ADR-0001) defined **seven protocol-based plugin
types** (`RelationalDB`, `VectorDB`, `GraphDB`, `KnowledgeSource`, `Embedding`,
`LLM`, `Reranking`) with YAML registration and a `PluginManager` routing layer,
so every backend could be swapped without touching agent code.

This project is maintained by **one person**. Maintaining seven interchangeable
abstraction layers for a single production backend each is a real maintenance
burden: every new feature must be expressed through the lowest common
denominator of a Protocol, every concrete implementation needs protocol
validation, and the YAML registry must stay in sync — all for backends we never
actually swap. The cost outweighs the benefit.

The relational store has exactly one real production target: **PostgreSQL**
(multi-tenant document store, users/tenants with RLS). The swap path for it
does not justify a plugin interface.

## Decision

1. **PostgreSQL is a hardcoded, direct integration.** The
   `RelationalDBPlugin` protocol indirection is removed; agents, UI, and tasks
   import `PostgreSQLStore` from `plugins.relational_db.postgres` directly (the
   UI auth adapter already did this in practice).
2. **The plugin system is deprecated.** No new plugin types or routing entries
   are added. Existing protocol/manager code stays in the tree, marked
   deprecated, and is removed incrementally as each integration is converted to
   a direct dependency. No `relational_db` entry may be registered in
   `config/plugins.yaml` again.
3. **Fixed production stack** (single provider per concern):
   - PostgreSQL — relational store, schema via Alembic migrations
   - Redis — Celery broker / result backend
   - Memgraph Community — graph database, self-hosted (ADR-0019, planned; see Amendment)
   - Qdrant — vector store
   - Grafana Cloud (free tier) + **Grafana Alloy** locally — observability
     (ADR-0005)
   - OpenAI-compatible endpoints for LLM/SLM — each agent may use its own model
   - Local reranking model — runs on the host (see Amendment)
   - Embedding provider may differ from the LLM provider

## Amendment: local reranking

Reranking runs locally. Cohere is dropped from the fixed stack, so no query or
document chunk leaves the host for this step. This keeps the 4-6 GB RAM budget
and removes one paid external service.

- The model is chosen by an evaluation (ADR-0009). Candidates are
  `BAAI/bge-reranker-v2-m3` (int8 ONNX, Apache-2.0) and
  `Horizon-Labs/multilingual-reranker-small` (int8 ONNX, Apache-2.0). The
  evaluation also includes a run without reranking.
- The evaluation measures recall@5 per query language (Polish, English,
  Ukrainian) and latency for 20-50 pairs on CPU.
- No reranking model enters the code before the evaluation.
- If the model is missing or fails to load, search returns an explicit error.
  There is no silent fallback.

## Amendment: remove the scaffolding in one step

The plugin scaffolding (protocols, `PluginManager`, registry and their tests) is
removed in one step. This replaces the incremental removal in Decision 2 and in
Consequences. The code no longer stays in the tree, and the rule about
`config/plugins.yaml` no longer applies. The ban on new plugin types stays. No
production code used the scaffolding. Git history keeps the protocols.

## Amendment: graph database is Memgraph

Changed on 2026-12-24 (ADR-0019). The fixed stack listed "Neo4j AuraDB Free —
graph database (ADR-0002, cloud-managed)". ADR-0019 gives the reasons for the
change. ADR-0002 stays in the index as superseded.

## Consequences

- Simpler code: no Protocol validation, no YAML routing for the relational
  layer; agents call the store directly.
- Faster iteration for a single maintainer.
- Backend swaps (if ever needed) require code changes rather than a config
  change — accepted trade-off for a one-person project.
- The other six plugin types are retained only as deprecated scaffolding until
  their direct integrations land.
- Migration work is now the single source of truth for the
  PostgreSQL schema.

## Alternatives Considered

- **Keep all seven plugins (status quo)** — high abstraction cost, no real
  swap benefit for a one-person project.
- **Keep only RelationalDBPlugin, hardcode the rest** — half-measure; the same
  maintenance argument applies to every type with a single backend.

## Related

- [ADR-0001](0001-plugin-architecture.md) — plugin system (now superseded)
- [ADR-0019](0019-memgraph-graph-database.md) — Memgraph
- [ADR-0003](0003-multi-tenancy.md) — RLS isolation
- [Migrations guide](../migrations.md)
