# Filter Documents by area of law

## Problem
The charter asks for faceted filters. The Documents page filters by search text, source
and status only. An admin sets the area of law when they approve a document, but a reader
cannot list the documents of one area.

## Change
| Call | Input | Output | Errors |
|---|---|---|---|
| `PostgreSQLStore.list_documents(..., area=None)` | `None` or a `LegalArea` value | `DocumentPage`, rows and total of that area | another value raises `ValueError` before any query |

- `core/documents.py`: `check_list_args` also takes `area` and calls `check_area`.
- `plugins/relational_db/postgres.py`: `_list_predicates` adds `area = :area`. The read rule
  (own and shared rows) stays the first predicate, so the filter only narrows it.
- `ui/views/documents.py`: a fourth box "Area of law" in the filter form (All plus the four
  areas of `AREA_LABELS`). It is applied, reset and paged like the other filters. The caption
  names it.
- No migration and no new index: the column and its CHECK exist, and the list already scans
  the readable rows.

## Out of scope
A "no area" option, an area column in the table, counts per area. A document keeps its area
when a new text sends it back to review, so "Needs review" with an area can show rows.

## Tests (first)
- Unit, store arguments: a bad area is refused.
- Unit, page: the default passes `area=None`; an applied area reaches the store, resets the
  page and survives the next apply; "All" clears it; starting an approval keeps it.
- Integration: the area filter alone and with search, source and status; total and paging
  match; a row in review again is found by its area; rows and total hold the shared row and
  not another tenant's row of the same area.
- Browser (CI): the existing Documents smoke tests keep passing.
