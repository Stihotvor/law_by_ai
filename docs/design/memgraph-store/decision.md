# Decision: memgraph-store

## Overview

A pinned Memgraph Community service in the Compose stack and a sync adapter,
`MemgraphStore`, in `src/storage/memgraph.py` (ADR-0019, ADR-0014). The graph is
derived data. PostgreSQL stays the source of truth.

Non-goals: the graph agent, link extraction, visualisation, delete and rebuild
jobs, MAGE, Memgraph Cloud, a second graph engine, the final memory limit.

## Spike results (2026-12-24, image 3.15.0)

- Image: `memgraph/memgraph:3.15.0@sha256:ef5353310857d9f3b7d706b5648dc52dd11d9bd8f0864304ba6ce9e533166ac7`
  (no MAGE algorithms in the sense of the `memgraph-mage` image).
- It starts with the stack hardening: UID 101:103, read-only root, all
  capabilities dropped, tmpfs on `/tmp` and `/var/log/memgraph`.
- Drivers: `neo4j` 6.4.1 and 5.28.8 both connect, authenticate, run managed
  transactions, pass a transaction timeout (the server enforces it) and report
  wrong credentials. Pin: `neo4j==6.4.1`.
- Idle memory, empty graph: 52 MiB in `docker stats` with the whole stack up,
  limit 1 GiB.
- Data survives a container restart on the named volume.
- The server warns that `vm.max_map_count` 65530 is below 524288. It is a host
  setting that Compose cannot change.
- Default database name is `memgraph`. The driver must not name `neo4j`.

### Login in Community

- With no user, the server accepts every client.
- `MEMGRAPH_USER` and `MEMGRAPH_PASSWORD` create the user at start. They do not
  change the password of an existing user. A new value in `.env` has no effect
  on an existing volume. Rotation: `SET PASSWORD FOR <user> TO '<new>'`.
- Users are stored in the data volume and stay when the variables are removed.
- Community has users and passwords only. Roles, privileges and more than one
  database need a paid license. Every user is a full administrator.

- `bolt+s` was not tested. The stack uses plain `bolt` on its internal network.

## Contract

`MemgraphStore(settings=None, *, timeout=None)`: context manager with `close()`.
Settings: `MEMGRAPH_URL`, `MEMGRAPH_USER`, `MEMGRAPH_PASSWORD`,
`MEMGRAPH_TIMEOUT` (seconds, above 0, default 10), `MEMGRAPH_ALLOW_PLAINTEXT`.

| Call | Inputs | Output | Errors |
|---|---|---|---|
| constructor | settings | store (no network call) | `GraphStoreError("configure")` |
| `ping()` | none | `None` | `GraphStoreError("ping")` |
| `ensure_schema()` | none | `None`, idempotent | `GraphStoreError("ensure_schema")` |
| `upsert_node` | `key`, `kind`, `document_id`, `tenant_id` | `None` | `ValueError`, `PrincipalRequiredError`, `GraphStoreError` |
| `upsert_edge` | `source_key`, `relationship`, `target_key`, `document_id`, `tenant_id` | `None` | same, and `NodeNotFoundError` |
| `dependencies` | `key`, `relationship`, `depth=1`, `limit=100`, `tenant_id: str \| None` | `list[Dependency(key, kind, document_id, depth)]` | `ValueError`, `GraphStoreError` |

Write calls take `tenant_id: str | Shared | None = None`. `timeout=` overrides
`MEMGRAPH_TIMEOUT` and must be positive and finite. `MEMGRAPH_USER` and
`MEMGRAPH_PASSWORD` are both set or both empty. `NodeNotFoundError` is a
`GraphStoreError`, holds no key and is not retried.

`dependencies` follows outgoing edges, leaves out the start key (cycles), and
orders by depth, then key, before it applies `limit`. It starts at every visible
node with the key, own and shared, and returns one row per key (own copy first,
smallest depth). Relationship type and depth cannot be Cypher parameters. They go
into the query text only after the allow list and `int` checks. All other values
are parameters.

Input rules, checked before any network call:

- `key`, `source_key`, `target_key`: non-empty `str`, at most 512 characters.
- `document_id`: non-empty `str`, at most 64 characters (`legal_document.id`).
- `kind`: `law` or `article`. `relationship`: `CITES`, `AMENDS`, `PART_OF`, `REPEALS`.
- `depth` 1 to 5, `limit` 1 to 500.
- `tenant_id`: the `validate_tenant_id` rule.

URL rules: scheme `bolt` or `bolt+s`, a host, no credentials in the URL. Plain
`bolt` with a password needs a loopback host or `MEMGRAPH_ALLOW_PLAINTEXT=true`.
Only Compose sets that flag, for the internal `backend` network. `bolt+s`
verifies the server certificate. `bolt+ssc` (no verification) and `neo4j://`
(routing) are refused.

Deadline: every call has one hard deadline, `MEMGRAPH_TIMEOUT`. It covers the
connection, the query and the retries. The adapter runs the async driver on a
private event loop and cancels the call at the deadline. The sync driver has no
public way to bound a server that stops answering. A canceled write can still
commit. Every write is a `MERGE`, so a retry is safe. The store cannot be used
inside a running event loop. Calls on one store are serialized by a lock, and the
wait for it counts against the deadline. `close()` has the same bound. A write
that loses a race (serialization or unique constraint) is retried inside the
deadline.

Errors: `GraphStoreError(RuntimeError)` with `operation`. The message is
`memgraph <operation> failed: <exception class>`, raised `from None`. It holds
no URL, password, query or data.

## Data model

- Node: `(:Legal {tenant, key, kind, document_id})`, unique on `(tenant, key)`.
- Edge: `-[:CITES {tenant, document_id}]->`. The identity is source, type,
  target, tenant and document, so two documents can state the same link.
- A node write matches on `(tenant, key)` only and sets `kind` and
  `document_id`, so the last write wins.
- `ensure_schema` runs auto-commit statements (Memgraph refuses them inside a
  transaction) and makes the index and the unique constraint. Call it before the
  first write: without the constraint two parallel writers can make two nodes.

## Tenant isolation

The rule is the one of the Qdrant store. `SHARED` writes shared data. A write
with no tenant raises. A read returns own and shared data, and only shared data
with no tenant. `SHARED_VALUE`, `Shared` and `SHARED` move to
`core.security.tenant`, so both stores use one definition.

- An edge endpoint is the node of the writer's tenant, else the shared node. A
  foreign node behaves as a missing node.
- A shared edge connects shared nodes only.
- A traversal passes only visible nodes and visible edges. So no path goes
  through foreign data.
- The application filter is the only guard. Community has no roles.

Known limit: when a tenant has an own node with the key of a shared node, a
shared edge still ends at the shared node. A traversal does not jump from it to
the edges of the own copy.

## Health

`core.health` gets a `memgraph` probe (`ping` with the 2 s probe limit), so the
sidebar shows the graph database as the other services.

## Compose

Service `memgraph`: pinned image, `--memory-limit=1024`, `mem_limit: 1g`,
`--telemetry-enabled=false`, volume `memgraph_data`, network `backend` only, no
published port. The healthcheck logs in with `mgconsole` and runs `RETURN 1`, so
a wrong password shows as unhealthy. `app`, `celery-worker` and `test` wait for
it. `init` refuses a `change-me` password.

## Alternatives considered

- Sync `neo4j` driver with socket timeouts. Rejected: no public read timeout.
- One label per kind. Rejected: an edge call would need the kind of both ends.
- No tenant property, one graph per tenant. Rejected: needs a paid license.

## Open items

- Delete by `document_id` and rebuild from PostgreSQL, with the graph agent.
- The final memory limit needs a load test. Done later: see
  `docs/design/memgraph-limit/report.md`.
- License: BSL 1.1 (see ADR-0019).
