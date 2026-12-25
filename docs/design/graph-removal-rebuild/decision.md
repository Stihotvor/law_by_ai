# Decision: graph-removal-rebuild

## Overview

The graph is a copy of the approved laws in PostgreSQL. This task keeps the copy correct
when a document is approved, edited, rejected or deleted, and builds it again from nothing.

Non-goals: removal of vectors, link extraction, the read calls of the graph agent, a page
that shows the queue.

## Decision

A trigger on `legal_document` writes the document id to the queue table `graph_sync`, in the
transaction of the change. The task `sync_graph` runs each minute, reads the queue and makes
the graph show the present state of each document. `rebuild_graph` puts all laws in the
queue.

| Option | Why not |
|---|---|
| Call Memgraph in the `on_document_deleted` hook | A failed call is only logged. The data stays in the graph, and nothing tries again. |
| Queue a Celery task in the hook | Valkey keeps no data on disk. A restart, or a crash between commit and publish, loses the removal. |
| Compare both stores at night | A rejected law stays for a day. |
| **Trigger, queue table and a task each minute** | Chosen. Costs one table and up to about a minute of delay. |

The trigger also sees changes made with plain SQL. `TRUNCATE` fires no row trigger: run
`rebuild_graph` after it.

## Answers to the open questions

- **Which documents enter the graph?** Documents with status `approved` and an ELI id in
  `metadata.eli`. When a tenant has several approved copies of a law, the newest one
  (`last_updated`, then `id`) stands for the law. When it goes away, the next one takes over.
- **PostgreSQL succeeds and Memgraph fails?** The row stays in `graph_sync` with `attempts`,
  `last_attempt_at` and `last_error` (the name of the error, never its text). The task fails
  and logs an error with the number of waiting documents. The next run tries again.
- **One document cannot be synced?** It stays in the queue and goes last. The others go on.
- **Edges that other documents point to a removed law?** They go away with it, because an
  edge needs both ends. PostgreSQL keeps the links (`document_link`). When the law comes
  back, its publication writes these edges again.
- **Tenant rule.** The same as in the graph agent: an edge goes to the own copy of a law,
  else to the shared copy. When a tenant publishes or removes its own copy, the links of
  that tenant move to it, or back to the shared copy.

## Contract

| Call | Inputs | Output | Errors |
|---|---|---|---|
| `GraphSync(source, graph).sync(document_id)` | id | none | `GraphStoreError`, `SQLAlchemyError` |
| `MemgraphStore.replace_law(law_key, law, incoming, *, tenant_id)` | key, `LawGraph` or `None`, links into the law with their tenant and document | none | `GraphStoreError`, `ValueError` |
| `remove_document(document_id)` | id | none | `GraphStoreError`, `ValueError` |
| `keys_of_document(document_id)`, `document_ids()` | id / none | what the graph holds | `GraphStoreError` |
| `PostgresGraphSyncQueue`: `next`, `done`, `failed`, `add`, `pending`, `now` | see code | see code | `SQLAlchemyError` |
| task `sync_graph` | none | `{"synced": n, "failed": n}` | `GraphStoreError` when Memgraph is down |
| task `rebuild_graph` | none | number of queued documents | `GraphStoreError`, `SQLAlchemyError` |

- `sync` reads the present state only. So it is safe to repeat and the order does not matter.
- One law with all links into it is one Memgraph transaction. A reader sees the old or the
  new law, never half of it. The links go in parts of 5,000 rows inside the transaction. With
  108,000 links this took 270 MiB, and 630 MiB with all rows in one statement.
- `done` removes the queue row only when `version` did not change. A change during the sync
  is synced again.
- One run at a time: a PostgreSQL advisory lock (`GRAPH_LOCK_KEY`). A second run ends at once.
- A run starts no new document after 50 s. A document that is in work ends first.
- `rebuild_graph` also queues ids that only the graph has, so it removes lost documents.

`PostgreSQLStore.on_document_deleted` now takes one hook or several, and `delete_document`
calls them too. The graph does not use it. It is there for stores without a trigger.

## Data model

`graph_sync(document_id, version, queued_at, attempts, last_attempt_at, last_error)`. No
foreign key: the row must outlive the document. No `tenant_id` and no RLS: it holds document
ids and no text. Only the worker reads it. `ix_legal_document_eli` finds the copies of a law.

Memgraph gets an index on `document_id` for nodes. Edges have none: with 2,000,000 edges it
took about 300 MiB, and a removal that reads all edges took 0.9 to 1.6 s. Removals are rare.

## Tenants

`legal_document` and `document_link` have row level security, and the job works on the laws
of all tenants as the normal role `lawbyai_app`. There is no admin setting that opens the
tables. `SECURITY DEFINER` functions, owned by `lawbyai_auth`, return only these columns:

| Function | Returns |
|---|---|
| `current_law_ids()` | document id and ELI id |
| `law_document_tenant(id)` | tenant |
| `law_copy_ids(tenant, law)` | document ids of the approved copies of a law |
| `links_into_law(law, tenant)` | tenant, document id, source key, link type, target key |

The job reads a text, and writes links, as the tenant of the document. `lawbyai_app` can call
the functions, so app code can learn which tenant has which law, but no title, text or quote.
The approve and reject functions run as `lawbyai_auth`. The trigger runs as the same role, so
this role can write `graph_sync`.

**What the graph holds of a tenant:** for each approved law, the ELI id, the article keys, the
document id, the tenant id and the link types. No title, no text, no quote, no user.

**How reads keep tenants apart:** every node and edge has a `tenant`. Every read of
`MemgraphStore` for a request matches nodes and edges of its own tenant and shared ones only,
also on each step of a path. A read with no tenant gets shared data only. No edge joins two
tenants. So private laws are synced too, not only the shared ones. An integration test checks
this with two tenants and a shared law. `keys_of_document` and `document_ids` read all tenants
and are for the job only.

## Limits

- A rejected law can be read from the graph until the next run ends.
- Memgraph Community cannot separate tenants itself. The filter of `MemgraphStore` is the only
  guard of the graph reads. A program with the Memgraph password reads all tenants.
- A law that very many laws cite writes all these edges again when it changes. In a graph of
  500,000 nodes and 2,000,000 edges, a law with 108,000 links into it took Memgraph to about
  1,020 MiB. The server limit is 900 MiB and the planned graph has about this size, so such a
  law can fail there. It then stays in the queue with its error, and the others go on. Real
  laws and the limit of 900 MiB were not tested. If it happens, raise the limit or write the
  links in several transactions.

## QA

`tests/integration/test_graph_sync.py` uses the real PostgreSQL, the real Memgraph and the
real tasks: approve, edit, reject, delete, two copies, tenants, Memgraph down and back, a
rebuild from an empty graph that is run twice, and the migration down and up.
`tests/unit/agents/knowledge_graph/test_sync.py` and `tests/unit/tasks/test_graph_tasks.py`
cover the branches with fakes.
