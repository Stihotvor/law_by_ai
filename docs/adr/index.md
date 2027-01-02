---
status: new
---

# Architecture Decision Records

> Architecture Decision Records (ADRs) capture the "why" behind significant
> architecture choices. They follow the
> [ADR template](https://github.com/joelparkerhenderson/architecture-decision-record).

## Status

| ADR | Title | Status | Date |
|-----|-------|--------|------|
| [ADR-0001](0001-plugin-architecture.md) | Protocol-based plugins with YAML registration | Superseded by ADR-0014 | 2026-07-31 |
| [ADR-0002](0002-graph-database.md) | Neo4j AuraDB Free as the graph database | Superseded by ADR-0019 | 2026-07-31 |
| [ADR-0003](0003-multi-tenancy.md) | Shared document storage, per-tenant state | Accepted | 2026-12-22 |
| [ADR-0004](0004-auth-rbac.md) | JWT auth + RBAC (admin/user) | Superseded by ADR-0013 | 2026-07-31 |
| [ADR-0005](0005-observability.md) | structlog + OTel → Grafana Alloy → Grafana Cloud | Accepted | 2026-07-31 |
| [ADR-0006](0006-celery-reliability.md) | Celery retries + in-DB failed-task registry | Proposed | 2026-07-31 |
| [ADR-0007](0007-document-diffs.md) | Git-backed document-level diffs | Accepted | 2026-12-24 |
| [ADR-0008](0008-mvp-scope.md) | MVP scope | Accepted | 2026-07-31 |
| [ADR-0009](0009-model-evals.md) | Embedding/OCR/rerank/hybrid-search evaluation for Polish | Proposed | 2026-07-31 |
| [ADR-0010](0010-health-checks.md) | Container health checks | Proposed | 2026-07-31 |
| [ADR-0011](0011-sla-budget.md) | Efficiency budget (4–6 GB + SLM) and basic SLAs | Accepted | 2026-07-31 |
| [ADR-0012](0012-license-contribution-model.md) | MIT license + contribution model (DCO, invite-only) | Proposed | 2026-08-03 |
| [ADR-0013](0013-streamlit-authenticator.md) | streamlit-authenticator for the core app (JWT replaced) | Accepted | 2026-08-12 |
| [ADR-0014](0014-hardcoded-postgresql.md) | Hardcoded PostgreSQL; plugin system deprecated | Accepted | 2026-08-12 |
| [ADR-0015](0015-information-only-answers.md) | Answers are legal information, not legal advice | Proposed | 2026-11-01 |
| [ADR-0016](0016-document-fetcher.md) | Registry and strategy design for the document fetcher | Proposed | 2026-11-02 |
| [ADR-0017](0017-object-store-seaweedfs.md) | SeaweedFS as the S3 object store | Proposed | 2026-11-05 |
| [ADR-0018](0018-valkey-broker.md) | Valkey as the Celery broker and result store | Accepted | 2026-11-06 |
| [ADR-0019](0019-memgraph-graph-database.md) | Self-hosted Memgraph Community as the graph database | Accepted | 2026-12-24 |
| [ADR-0020](0020-law-versions-and-temporal-graph.md) | Article versions in PostgreSQL and a graph of shared law | Accepted | 2026-12-27 |
| [ADR-0021](0021-languages.md) | Interface language, answer language and translated texts | Proposed | 2027-01-02 |

## How to add an ADR

1. Copy the template below into a new file `docs/adr/NNNN-title.md`.
2. Assign the next number.
3. Set status to `Proposed`.
4. Add the row to the status table.
5. When accepted, change status to `Accepted` and note the decision date.
6. Link the ADR from the relevant section of the [Architecture](../architecture.md) doc.

## Template

```markdown
---
status: proposed
---

# ADR-NNNN: <Title>

## Context

<Why is this decision needed? What problem does it solve?>

## Decision

<What is the decision? Be specific and concrete.>

## Consequences

<What are the trade-offs, risks, and follow-up work?>

## Alternatives Considered

- <Option A> — <why rejected>
- <Option B> — <why rejected>

## Related

- <link to other ADRs, issues, or docs>
```
