---
status: accepted
---

# ADR-0019: Self-hosted Memgraph Community as the graph database

## Context

ADR-0002 chose Neo4j AuraDB Free, cloud-managed. No graph code exists yet, so a
change costs only document updates.

This ADR replaces that choice for these reasons:

- **Self-hosted product.** The charter describes a self-hosted assistant. AuraDB
  puts the graph outside the operator's host and needs an account with a vendor.
- **Free tier limits.** AuraDB Free allows 200,000 nodes and 400,000
  relationships, and pauses an idle instance after 3 days. The project targets
  tens of thousands of legal documents.

The cost is local RAM. The full stack must fit in about 4-6 GB.

Facts about Memgraph, read on 2026-12-24:

- License of Memgraph Community: Business Source License 1.1. It is
  source-available, not an OSI open source license. It allows production use for
  internal business purposes. It forbids distribution to third parties with
  direct access as a standalone service, database-as-a-service, and competing
  products. Each version changes to Apache-2.0 on its Change Date.
  (https://github.com/memgraph/memgraph/blob/master/licenses/BSL.txt)
- Multi-tenancy (more than one database) needs an Enterprise license.
  Role-based access control is an Enterprise feature too.
  (https://memgraph.com/docs/database-management/multi-tenancy,
  https://memgraph.com/pricing)
- Minimum RAM is 1 GB. The recommended server has 16 GB or more. The default
  memory limit is 90% of the system memory.
  (https://memgraph.com/docs/memgraph/installation)
- The estimate is 110 bytes per node and 140 bytes per relationship, without
  property values. Queries and indexes add more.
  (https://memgraph.com/docs/deployment/best-practices)
- The default storage mode keeps the graph in memory and writes a log and
  snapshots to disk. The on-disk mode is experimental.
  (https://memgraph.com/docs/fundamentals/storage-memory-usage)
- Memgraph uses the Bolt protocol and Cypher, with differences from Neo4j.
  (https://memgraph.com/docs/cypher-manual/differences)

## Decision

1. **Memgraph Community replaces Neo4j AuraDB Free** as the graph database, for
   the MVP and for production.
2. **It runs as a service in Docker Compose.** Memgraph Cloud is not used. Pin
   the image by tag and by digest. Use the image without the MAGE algorithms
   until a feature needs them.
3. **It is a direct integration** (ADR-0014). The client is the official `neo4j`
   Python driver over Bolt. There is no abstraction for a second graph engine.
4. **Only Community features are used.** Tenant isolation is enforced in the
   application. It does not depend on a separate database or on database roles.
5. **The graph is derived data.** PostgreSQL stays the source of truth, and the
   application can rebuild the graph from it.
6. **The memory limit is always set**, for the container and with
   `--memory-limit`. The start value is 1 GB. A load test sets the final value.

## Consequences

- One more container, and about 1 GB less RAM for the model and other services.
  The graph must fit in memory.
- A rough example: 500,000 nodes and 2,000,000 relationships take about 0.6 GB
  (formula above, 1.5 times for queries, 20% for indexes), before property
  values and the server itself. The graph size of the corpus is not known.
- **License risk.** ADR-0018 replaced Redis to avoid source-available licenses.
  This ADR accepts such a license for one service. The project does not change
  or ship Memgraph, but an operator who offers it to others can fall under the
  forbidden uses. The license text does not address the case of an application
  with many tenants. This is not legal advice.
- Cypher written for Memgraph does not fully carry over to Neo4j. Constraints,
  path search and some functions differ.
- The operator owns backups, upgrades and authentication of the service.
- ADR-0002 is superseded. Update the graph
  database in the charter, the architecture document, ADR-0003, ADR-0010,
  ADR-0014, `README.md` and `CLAUDE.md`.

## Not verified

- No spike ran. Memgraph was not started with the project stack.
- Real memory use with the project data.
- Which `neo4j` driver versions work with the pinned Memgraph version.
- Which login features the Community edition has.
- The AuraDB limits come from search summaries of the Neo4j documentation, not
  from a direct read of the pages.

## Alternatives Considered

- **Keep Neo4j AuraDB Free** - no local RAM and no license question for the
  operator. Rejected for the two reasons in the context.
- **Self-hosted Neo4j Community** - GPLv3, an OSI license. It runs on the Java
  virtual machine. Its memory use was not compared with Memgraph.
- **Tables in PostgreSQL** - no new service and no license question. Deep graph
  traversal needs recursive queries. It was not tested.

## Amendment: the memory limit after the load test

Date: 2026-12-24.

Decision 6 of this record set a start value of 1 GB for both limits and left the
final value to a load test. The stack first ran with `mem_limit: 1g` and
`--memory-limit=1024`.

The final values are `mem_limit: 1g` for the container and `--memory-limit=900`
(MiB) for the server. With two equal limits, the kernel killed Memgraph during a
load that was too large. With the lower server limit, the same load got a "Memory
limit exceeded" error and the server stayed up.

These values hold a synthetic graph of 660,000 nodes and 2.1 million
relationships (60,000 laws). The estimate of 0.6 GB under Consequences was for a
graph without property values. The measured peak was 0.76 GB at 550,000 nodes
and 1.7 million relationships.

Report: [memgraph-limit](../design/memgraph-limit/report.md).
