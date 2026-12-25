# Decision: hybrid-search

## Overview

`HybridSearch` in `src/core/search/hybrid.py` asks the full-text search of PostgreSQL and the
vector search of Qdrant, joins both rankings by rank and returns one hit per document, with a
quote and a score. There is no rerank step. It waits for the evaluation of the rerank model.

## Contract

| Call | Inputs | Output | Errors |
|---|---|---|---|
| `HybridSearch.search(query, filters=None, limit=10)` | 1 to 4000 characters; `DocumentFilters`; limit 1 to 50 | `SearchResult(hits, unavailable)` | `ValueError`, `SearchUnavailableError` |
| `PostgresSearchReader.text_ranking`, `documents`, `quotes` | see the port `DocumentReader` | ids, documents, quotes | `SearchSourceError` with the SQLSTATE only |
| `QdrantStore.nearest(vector, limit, facets)` | vector of the collection size | `VectorMatch` list | `VectorStoreError`, `ValueError` |
| `EmbeddingClient.embed_query(query)` | the query, sent with the query prefix | one vector | `EmbeddingError` |

`VectorStoreError` and `EmbeddingError` are now subclasses of `SearchSourceError`, so the core
knows a failed source without an import of the adapters.

The tenant is never an argument. Both stores read it from the tenant context.

The `chunk` table holds the text of the documents. Migration `f2c9a7d41e60` gives it row level
security with the rule of the parent document, forced also for the owner. The reader keeps its
own tenant rule in each statement. A test asks for the quote of a document of another tenant
by its id and gets nothing. No index is lost: the text search matches `legal_document` through
`search_document_ids`, and chunks are read by document id only. So no second function is needed. An area filter and
the area of a hit come from `legal_document`, so an area that an approval sets counts at once.

## Steps

1. Full-text search gives at most 50 documents. Vector search gives at most 100 chunks, and
   the best chunk of each document counts.
2. A vector match below `SEARCH_MIN_SIMILARITY` is dropped. Without this limit every query
   has hits, because every query has a nearest vector.
3. Reciprocal rank fusion joins the rankings (constant 60, from the original paper).
4. PostgreSQL reads all candidates again with the tenant rule, the status `approved` and all
   filters. So an old vector cannot show a rejected, unapproved or foreign document.
5. The quote is the matching chunk. Without one it is the chunk that fits the words best.
   A document that is not indexed yet gives the start of its text.

## Score

`score` is the mean of two numbers from 0 to 1: the share of query words that the quote
holds in any Polish form, and the cosine of the quote. If only the text search found the
document, it is the word share. **The score is provisional. No evaluation has checked it.**
The mean is stricter than the maximum: an unrelated text with a middle cosine and no common
word stays below the default `MIN_CONFIDENCE` of 0.5.

## When a source is down

| Down | Result |
|---|---|
| Embedding server, or Qdrant | text hits, `unavailable` holds `vector` |
| Full-text query (for example a timeout) | vector hits, `unavailable` holds `text` |
| Both | `SearchUnavailableError` |
| PostgreSQL, so no document can be read | `SearchUnavailableError` |

One query waits at most `SEARCH_EMBEDDING_TIMEOUT` (5 s) for the embedding server.

## Not evaluated

`SEARCH_MIN_SIMILARITY` (0.3), the fusion constant, the candidate numbers and the score
weights are start values. The eval corpus is not approved yet. The tests use a fake
embedding model that compares word stems. They check the rules, not the search quality.

## Limits

- The full-text search needs every word of the query in the document. A long question is
  found mostly by the vector search.
- The date filter is not in Qdrant. It is applied in step 4, so a narrow date range can give
  fewer hits than exist.
