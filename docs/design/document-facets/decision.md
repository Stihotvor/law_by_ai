# Facet columns, filters and counts in the store

## Goal
A search can filter by area of law, jurisdiction, document type, review status and date, and
the store can count the documents for each facet value. The tenant rules do not change.

## Decision
- `legal_document` gets three nullable columns: `doc_type` (128 characters),
  `jurisdiction` (16) and `area` (32, with a CHECK list).
- Areas: `family`, `child_care`, `taxes`, `anti_discrimination` (`LegalArea`).
  **Assumed owner decision**: this list, and that the admin sets the area at approve.
- The fetch task saves the `doc_type` that the source reports, in the words of the source
  ("Ustawa"). A blank value is stored as NULL.
- `area` in a payload is dropped with a warning, like `status`. Only `approve` sets it.
- The date filter compares `last_updated`. The table has no publication date.
- One index on `(tenant_id, status, last_updated DESC, id DESC)`, built with `CONCURRENTLY`
  in its own revision. It closes the gap "no index on `tenant_id`".

## Contract
| Call | Input | Output | Errors |
|---|---|---|---|
| `DocumentFilters(area, jurisdiction, doc_type, status, updated_from, updated_before)` | all optional, exact match, joined with AND; the first date is inclusive, the second exclusive, both with a time zone | frozen value | `ValueError` that names the field, never the value |
| `search_documents(query, *, limit, tenant_id, filters=None)` | as before, plus the filters | as before; each dict also has `doc_type`, `jurisdiction`, `area` | as before |
| `facet_counts(query="", *, filters=None, tenant_id=None)` | same query and filters as the search | `list[FacetCount(field, value, count)]`, `[]` for no match | `StoreQueryTimedOutError`, `ValueError` from the filters |
| `approve(document_id, area=None)` | a `LegalArea` value or `None` | none | as before, plus `ValueError` for another value, before any database access |
| `save_document`, `update_document` | payload keys `doc_type`, `jurisdiction` | as before | as before |

`facet_counts` rules:
- It counts the rows that `search_documents` matches for the same query and filters. The
  search limit does not apply. A blank query counts all readable rows. A query with no words
  counts none, as the search finds none.
- A filter also applies to its own facet: with `area="family"` the area facet holds only
  `family`. A page that offers the other areas asks again without that filter.
- Order: `area`, `jurisdiction`, `doc_type`, then the highest count, then the value. At most
  300 items, because two of the facets have no fixed list.
- One scan with `GROUPING SETS`, under the statement timeout of the document search.

The payload keys of `QdrantStore` are `area`, `jurisdiction`, `type` and `status`. The column
`doc_type` maps to the key `type`. That mapping belongs to the caller.

## Alternatives
- One query for each facet: three scans instead of one. Rejected.
- Facets in the `metadata` JSONB: no CHECK, no column statistics. Rejected.
- A PostgreSQL enum for `area`: harder to change than a CHECK. Rejected.

## Limits
- Nothing sets `jurisdiction` yet. The sources do not report it, and the code list
  (for example `PL`, `EU`) is not decided.
- Rows that were saved before this change have no `doc_type`. A new fetch sets it.
- An approved document keeps its area. A second approve is a no-op, so a wrong or missing
  area cannot be corrected in the app.
- The migration commits before the concurrent index build. If the build fails, run the
  upgrade again: it drops the invalid index first.
- The filter form of the Documents page does not change (not in scope).
