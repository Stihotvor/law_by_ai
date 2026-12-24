---
status: proposed
---

# ADR-0010: Container health checks

## Context

Docker-Compose runs many services (PostgreSQL, Qdrant, Redis, Celery workers,
Streamlit, Alloy). Memgraph (planned, not built) also runs as a Compose service
(ADR-0019, see Amendment). For SLA tracking and fast failure detection, each service must
expose liveness/health.

## Decision

- Every container defines a **Docker healthcheck** (HTTP endpoint or
  CLI-based probe).
- Services expose a health endpoint (Streamlit uses its built-in
  `/_stcore/health`; DB engines use their native probes). There is no separate
  API server.
- Health state is:
  - visible via `docker inspect`/Compose status,
  - exported into OTel metrics (service up/down) for the Grafana dashboards,
  - used by Compose `depends_on: condition: service_healthy` to order startup.

## Amendment: graph database is Memgraph

Changed on 2026-12-24 (ADR-0019). The context read "Neo4j runs as cloud-managed
AuraDB Free, outside Compose". The graph database now runs inside Compose, so
the healthcheck rule above applies to it too.

## Consequences

- Faster failure detection and cleaner startup ordering.
- Health metrics feed SLA reporting (ADR-0011).
- Slight per-container overhead; health checks are kept lightweight.

## Alternatives Considered

- **No health checks, rely on manual `docker ps`** — too slow for SLA goals.
- **Kubernetes-style probes** — overkill for Docker-Compose MVP.

## Related

- [Architecture](../architecture.md) — Technology Stack, docker-compose
- [Intention](../intention.md) #26, #54
- Implementation: `src/core/health.py`
