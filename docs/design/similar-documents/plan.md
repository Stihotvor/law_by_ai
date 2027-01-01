# Similar documents on the Documents page

Charter item "find similar documents". Uses the vectors that the search already holds. It needs
no model server, because it embeds no text.

## What the reader sees

Under a document (picked in the list, or opened from Search) there is a switch "Show similar
documents", off at first. When on, the page lists up to 5 approved documents, nearest first,
each with its title, its source and an Open button.

- The list means "nearest", not "similar enough": the page says they can still be unrelated.
- No vectors for the document (not indexed yet) or no other approved document: "No similar documents found."
- Qdrant or PostgreSQL cannot answer: "Similar documents cannot be read now." The page stays.

## Parts

1. `QdrantStore.similar(document_id, limit, facets) -> list[VectorMatch]`
   - Reads up to 256 point ids of the document, with the read-tenant filter (own and shared).
     Ids are hashes, so a long law gives a spread sample of its chunks, not only its start.
     A document that the tenant cannot read gives no ids; then it returns `[]` with no
     second call. `limit` is 1 to 100, `document_id` not empty, failures are
     `VectorStoreError`.
   - One `query_points_groups` call: Qdrant averages the vectors of those points
     (recommend, average vector), groups by `document_id`, one chunk per group. The filter is
     the tenant filter plus the facets, and it excludes the document itself.
2. `core/search/similar.py`: `similar_documents(document_id, vectors, reader)`
   - Facets `status=approved`. Asks for 20 documents, because PostgreSQL can drop some.
     No similarity limit: `SEARCH_MIN_SIMILARITY` is set for query-to-document scores, and
     no document-to-document limit is measured.
   - PostgreSQL has the last word: `DocumentReader.documents(ids, DocumentFilters(status="approved"))`
     reads each one again with the tenant rules. Order of the vector store is kept, 5 at most.
   - Raises `SearchSourceError` when a source cannot answer.
3. `ui/search_service.py` builds it without an embedding client; `ui/views/documents.py` shows
   the switch for the picked document (reader and admin) and for an opened one. Building the
   client is inside the same `try` as the call.

The caller of `similar_documents` must already have read the source document through the store
(the page does), so the existence of a foreign document is not revealed.

## Not in this task

No score is shown: it is the cosine of an averaged vector against one chunk, not a confidence.
No cache, no new index, no schema change.

## Tests

Unit: the store call (filters, exclusion, sample cap, errors), the core function (order,
PostgreSQL drop, cap), the page. Integration with real Qdrant and PostgreSQL:
similar documents, and a tenant leak test (another tenant's document never appears, and gives
no result as the source).

## Review

Architect review (Opus): changes asked (over-fetch, no threshold, empty ids, client errors, page
wiring); all are in the text above.
