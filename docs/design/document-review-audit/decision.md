# Review audit and row level security on documents

## Goal
Record who approved or rejected a document and when. Let the database, and not only the
store, keep the documents of one tenant from another.

## Decision
- **Assumed owner decision**: option A of the issue, the append-only table
  `document_review_audit (id, document_id, tenant_id, action, actor, at)`.
- `tenant_id` is an addition to the issue text. It is the tenant of the document, so the
  audit follows the read rule of the documents: own and shared.
- The app role has SELECT only on the audit. The issue asked for insert and select. The two
  review functions write the row, so no code path can review without a row or write a row
  without a review.
- `legal_document` has four policies for `lawbyai_app`. They repeat the store rules:

| Command | Tenant set | No tenant |
|---|---|---|
| SELECT | own and shared rows | shared rows |
| INSERT, UPDATE, DELETE | own rows | shared rows |

- Every store call sets the tenant that it resolved (argument, else context), so the policy
  and the query use the same value. The fetch task passes the tenant as an argument.
- An admin reviews documents of every tenant. `approve_document` and `reject_document` are
  `SECURITY DEFINER` and belong to `lawbyai_auth`, like `auth_lookup_user`. No setting gives
  admin rights, because any app code can write a setting.

## Contract
| Call | Result | Errors |
|---|---|---|
| `store.approve(document_id, area=None)` | one audit row, only on a real change, in the same transaction | as before: `PrincipalRequiredError`, `StoreDocumentNotFoundError`, `ValueError` |
| `store.reject(document_id)` | one audit row and the `rejected_document` row, in the same transaction | as before |
| `approve_document(id, area, actor)` | `approved`, `unchanged` or `missing` | database errors |
| `reject_document(id, actor)` | the source URL, NULL when missing | database errors |
| `search_document_ids(tsquery)` | ids of matching rows that the current tenant can read | database errors |

The actor is the email of the admin principal, never an argument of the store call.
A repeat approve stays a no-op and writes no row.

`save_document` with the id of a hidden row now reaches the primary key, because the row is
not visible. The store maps that to `StoreDocumentNotFoundError`, as before. Two callers that
insert the same new id still get one winner and one `IntegrityError`.

## Search index
PostgreSQL does not use an index for `@@` on a table with row level security, because the
operator is not marked leakproof. At 20,000 rows a search went from 0.2 ms to 180 ms.
`search_document_ids` runs the match with the same read rule and without the policy, so the
GIN index works. The outer query still passes the policy.

Median of 3 store calls, 20,000 rows of about 100 terms, tenant with 14,000 readable rows. The
baseline is the plain match on the owner connection, without the policy.

| Call | With RLS | Baseline |
|---|---|---|
| Search, word in 1 row | 4.4 ms | 2.3 ms |
| Search, word in all rows | 521 ms | 385 ms |
| Facets, word in 1 row | 5.4 ms | 2.9 ms |
| Facets, word in all rows | 70 ms | 180 ms |
| Facets, no query | 13 ms | 12 ms |
| Sources | 4.6 ms | 4.2 ms |

A search for a word that is in every document passes the default 300 ms timeout with and
without RLS. The time goes to the rank of every match.

## Alternatives
- FORCE on `legal_document`: a migration that fills a column would skip rows without an
  error. Rejected. Only migrations use the owner role.
- Policy for writes only: the search index would work without a function, but reads would
  depend on the store alone. Rejected.
- An admin flag in a setting: rejected, see above.

## Limits
- RLS makes the search for a very common word about a third slower, and it timed out before
  this change too (see the table).
- A caller with no tenant can still write and delete every shared row. Only the RBAC of the
  caller guards this.
- The app role can still change `status` with plain SQL on its own rows, without an audit
  row. The store never does it.
- The functions trust the actor that the app sends.
- New code that reads `legal_document` with its own session must set the tenant.
  `PostgresChunkStore.replace` is one case: without the tenant of the document it raises
  `ChunkDocumentMissingError`.
- The `chunk` table holds document text and has no row level security.
- Documents that were approved before this change have no audit row. No page shows the audit.
