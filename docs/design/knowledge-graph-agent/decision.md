# Decision: knowledge-graph-agent

## Overview

`KnowledgeGraphAgent` (`src/agents/knowledge_graph/`) adds laws, articles and links
to Memgraph and reads dependencies by type, direction and depth (ADR-0019).

Non-goals: extraction of links from law text, removal and rebuild, a graph page.

## Decisions

1. **A package, not a module.** The extraction of links comes next and belongs to
   the same package.
2. **Keys.** A law key is its ELI id, `DU/1964/93`. An article key is
   `DU/1964/93#art-5a`, with `^` for a superscript (`art-22^1`). The rule is in
   `core.law_keys`, so that extraction and storage code use one definition.
3. **The agent calls `MemgraphStore` directly** (ADR-0014). There is no port and no
   second implementation.
4. **Batch writes.** One call writes the nodes, then the edges, in one transaction. A
   law with 1,000 articles is one round trip, not 2,000, and is never half written.
5. **`dependents` answers "which laws cite law X".** The store could only follow
   outgoing edges. `kind="law"` leaves out the articles. It follows edges between law
   nodes only. So the writer of a link between two articles must also write the link
   between their laws, as the link extraction does.
6. **The result is a `Subgraph`**: the start node, the nodes with their distance, the
   edges between these nodes, and a `truncated` flag. A page can draw it.
7. No LLM call, so `LLM_MODEL_KNOWLEDGE_GRAPH` stays unused.

## Contract (checked against `MemgraphStore`)

New store calls:

| Call | Inputs | Output | Errors |
|---|---|---|---|
| `write_batch(nodes, edges, *, document_id, tenant_id=None)` | `Node(key, kind)`, `Edge(source_key, relationship, target_key)`, at most 50,000 of each | the edges that were not written | `ValueError`, `PrincipalRequiredError`, `GraphStoreError` |
| `related(key, relationships, *, direction=OUT, depth=1, limit=100, kind=None, tenant_id=None)` | `depth` 1 to 5, `limit` 1 to 500, `kind` `law`, `article` or `None` | `Subgraph(start, nodes, edges, truncated)` | `ValueError`, `GraphStoreError` |

Agent calls:

| Call | Rule added by the agent |
|---|---|
| `add_law(key, articles=(), *, document_id, tenant_id=None)` | ELI key, article numbers, duplicate articles count once |
| `add_links(links, *, document_id, tenant_id=None)` | `CITES`, `AMENDS`, `REPEALS` only, both keys are law or article keys. Returns the unresolved links |
| `dependencies(key, relationships, *, depth, limit, kind, tenant_id)` | outgoing, all three link types by default |
| `dependents(...)` | incoming, same inputs |

- `start` is `None` for a missing node and for a node of another tenant. The two cases
  look the same.
- `truncated` is true when more nodes than `limit`, or more than 2,000 edges, exist.
- `kind` filters the returned nodes, not the nodes on the way.
- Type, direction and depth go into the query text only after the enum and `int`
  checks. All other values are parameters.
- The Cypher uses `BFS` expansion, `UNWIND` and `MERGE`. Memgraph Community 3.15.0
  runs all of them.

## Tenant separation

ADR-0019 allows no separate database and no database role. So the application
separates tenants, in one place: `MemgraphStore`.

- Every node and edge has a `tenant` property. Shared data has the value `*shared*`,
  which cannot be a tenant id.
- A write needs a tenant (argument or context) or the explicit `SHARED` marker. A write
  with neither raises.
- A read sees own and shared nodes and edges. With no tenant it sees shared data only.
  The traversal checks each node and each edge on the way.
- An edge endpoint is the own node, else the shared node. A node of another tenant
  behaves as a missing node. A shared edge connects shared nodes only.
- The agent passes the tenant on and never widens it.

The agent has no role check. It has no caller in the UI. A caller that lets a user write
to the graph must check the role first.

## Tests

- Unit: agent rules, input checks, visible tenants, edges that were not written.
- Integration, real Memgraph: two laws with articles and "which laws cite X", depth and
  limit, repeated writes, tenant separation.
