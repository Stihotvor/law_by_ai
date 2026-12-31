# Filter Search and Documents by date updated

## Goal
The charter asks for faceted filters that include dates. `DocumentFilters` already has
`updated_from` (inclusive) and `updated_before` (exclusive). No page offers them.

The date is the day the text was last saved here (`legal_document.last_updated`), not a date
of the law. A new text moves it; approval and area changes do not. Both pages say so.

## Change
1. `core/documents.py`: `updated_range(first, last)` turns two optional days into
   `(updated_from, updated_before)`. Days are UTC days, as the pages show dates. The last day
   is included (`last + 1 day`, 00:00). `first > last` raises `ValueError`.
2. Search (`ui/views/search.py`): two date inputs in the sidebar under the facets, "Updated here
   from" and "Updated here to", empty by default, with a caption that this is not the date of the
   law. They go into the same `DocumentFilters` as the facets. A wrong order shows one fixed
   text and runs no search. A change searches again and saves no history, like a facet.
3. Documents (`ui/views/documents.py`): the same two inputs inside the filter form, applied by
   "Apply". A wrong order shows the fixed text and keeps the last applied dates.
4. `list_documents` (store): new `updated_from` and `updated_before` arguments, default `None`,
   turned into predicates by `filter_predicates(DocumentFilters(...))`, so they are validated
   and compared as in search. They apply to the rows and the total.

No migration. The vector store has no date field: the full-text side filters by date before
its limit and PostgreSQL drops vector hits outside the range, so no out-of-range document is
shown. In a narrow range the vector side can add fewer candidates than without a filter.

The facet numbers stay counts of all approved documents, as their caption says.

## Tests first
- Unit: `updated_range`; Search passes the range, combines it with an area, rejects a wrong
  order, drops the dates of another user; Documents passes the range to the store, resets the
  page, rejects a wrong order.
- Integration: `list_documents` date bounds with area and status, rows and total.
- Browser: Search and Documents each narrow by date together with another filter.
