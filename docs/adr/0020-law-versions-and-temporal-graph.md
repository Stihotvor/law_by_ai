---
status: proposed
---

# ADR-0020: Article versions in PostgreSQL and a temporal graph of shared law

## Context

A question about a case depends on the wording of the law on a given date. Today a
document holds one text of a law, and the graph links laws and articles without
dates. A small model on a small host cannot work the dates out at answer time, so
the work has to happen once, at indexing.

`core/law_versions` can build article versions from a consolidated text and the
amending acts. It is not exact. On the Civil Code it applied 20 of 20 operations
in one period and 48 of 54 in another, and it has no automatic check of dates.

The graph sync also publishes the laws of tenants to Memgraph. Memgraph Community
has no database roles, so only application code separates tenants there.

## Decision

1. **A provision has a stable key**, the law key and article that the graph uses
   now. **A version is that key with its start date**, and has `valid_from`,
   `valid_to` (exclusive) and `recorded_at`.
2. **PostgreSQL stores the versions**, in a table of shared public law with no
   `tenant_id`. Only the indexing job writes it. Rows are not updated in place
   except to close them: a correction adds a row with a later `recorded_at`.
3. **Each version says how far to trust it.** A consolidated text is a
   checkpoint. A version replayed from amending acts is `verified` when the next
   consolidated text agrees, and `unverified` otherwise. An article with an
   operation that could not be applied, or an unknown date, is marked and waits
   for review. An answer never presents such a version as certain.
4. **Point-in-time reads filter by date**
   (`valid_from <= D < valid_to`). They do not walk a chain of revisions.
5. **Memgraph holds shared law only.** Nodes are provisions and versions; edges
   are `PART_OF`, `HAS_VERSION`, `CHANGED_BY` and `CITES` (from a version to a
   provision). Links of a tenant document stay in `document_link` under row level
   security, and are joined to the graph result in code.
6. **The vector of an article carries the version key**, so search can filter by
   the same date.
7. **The graph and the vectors stay derived data.** Both can be rebuilt from
   PostgreSQL (ADR-0019).

## Consequences

- More rows, vectors and graph nodes: each amended article adds one version. The
  size for the whole corpus is not measured.
- A tenant law that is in the graph today must be removed, and walking from a
  private document needs two queries.
- The first version of an article has an unknown start date. A question about an
  earlier date cannot be answered from it.
- Unverified and failed articles need a person, or the answer says that the
  wording is not certain.
- The user must give a date, or confirm the default (the date of the event).
  Transitional provisions can make another wording apply, so they are shown.

## Alternatives Considered

- **A `SUBSTITUTED_BY` chain, walked at query time.** Slower and breaks on one
  missing link; a date filter needs no chain.
- **Versions from consolidated texts only.** Simple, but the dates between two
  texts are lost, and the newest texts are published as PDF only.
- **A graph per tenant.** Needs a Memgraph Enterprise license.
- **Versions in Git only (ADR-0007).** Git records when we fetched a text, not
  when the law was in force.

## Related

- ADR-0003, ADR-0007, ADR-0019
