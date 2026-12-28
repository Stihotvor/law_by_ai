---
status: accepted
---

# ADR-0020: Article versions in PostgreSQL and a graph of shared law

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
   `tenant_id`. Only the indexing job writes it. Rows are never updated or deleted. Each
   run adds a complete build of the law with its own `recorded_at`, and readers
   use the newest build. A build never starts later than the one before it. It may
   end earlier when a newly listed change cannot be read, and only the job that
   reads the whole list of amendments may save such a build.
3. **Each version says how far to trust it.** `verified`: the wording is a
   consolidated text or agrees with the next one. `unverified`: no consolidated
   text confirms it. `review`: a change failed, had no effect or has no certain
   date, or the comparison differs. The status speaks for the wording only;
   `start_basis` says whether the start date is unknown, parsed, or checked
   against the official metadata. No answer presents a `review` wording as
   certain.
4. **Point-in-time reads filter by date**
   (`valid_from <= D < valid_to`). They do not walk a chain of revisions. A
   build has a `known_until` date, which never passes a change after the newest
   consolidated text that could not be read. A later date gets no answer.
   Between two consolidated texts, an unread act puts only the articles that
   differ in `review`, so a date inside such a period is not proven.
5. **Memgraph holds shared law only:** laws, articles, and undated `PART_OF`
   and citation links. It holds no versions and no tenant data. Dated links are
   derived rows in PostgreSQL. Links of a tenant document stay in
   `document_link` under row level security and are joined in code.
6. **Each distinct wording has one vector,** found by article key and content
   hash. PostgreSQL applies the date filter.
7. **The graph and the vectors stay derived data.** Both can be rebuilt from
   PostgreSQL (ADR-0019).

## Consequences

- More rows and vectors: each amended article adds one version. The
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

- **Version nodes in Memgraph.** A second copy to keep in step, with no
  measured gain over a date filter in PostgreSQL.
- **A `SUBSTITUTED_BY` chain, walked at query time.** Slower and breaks on one
  missing link; a date filter needs no chain.
- **Versions from consolidated texts only.** Simple, but the dates between two
  texts are lost, and the newest texts are published as PDF only.
- **A graph per tenant.** Needs a Memgraph Enterprise license.
- **Versions in Git only (ADR-0007).** Git records when we fetched a text, not
  when the law was in force.

## Related

- ADR-0003, ADR-0007, ADR-0019
