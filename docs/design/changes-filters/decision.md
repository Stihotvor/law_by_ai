# Filter the Changes list by source and area

## Goal
A reader narrows the list on the Documents tab of the Changes page by source and by area
of law. The two filters combine (AND), paging stays right, and the tenant read rule stays.

## Now
`PostgresVersionStore.list_changes` takes only `offset` and `limit`. The page has no filter.

## Change
- `list_changes(..., source: str | None = None, area: str | None = None)`. `None` means no
  filter. Both are exact matches on `legal_document`, added with AND next to the read rule,
  before `offset` and `limit`. An
  unknown source gives an empty page. An unknown area raises `ValueError`, as on the other lists.
- Page: two select boxes above the list, "Source" (`get_store().list_document_sources()`, read only when the list is shown) and
  "Area" (`AREA_LABELS`), each with "All". A new choice goes back to page 1. The choices are
  kept while one document is open, and are dropped when another user signs in.
- "All" is `None` with a label function, so it cannot collide with a source name.
- A source that is no longer in the list goes back to "All" and page 1.
- With a filter set and no row, the page says "No changes match these filters."
- The "Law between two dates" tab does not change.

## Limits
- The area is set at approval, so a document that was never approved matches no area.
- The filters use the area and source that the document has now, not at the time of a version.
- No migration and no new index: the query already joins and sorts these rows.

- The source box offers at most `MAX_SOURCES` (100) sources.

## Approval
The architect review approved this plan with its fixes folded in.

## Tests (written first)
- Unit, store: the statement holds the read rule and both predicates, and none when unset.
- Unit, page: the filters reach the store, a change resets the page, the choice survives
  open and back, the empty text, a vanished source.
- Integration: filters combine and page correctly; another tenant's rows never appear.
- Browser: the two boxes show on the Changes page.
