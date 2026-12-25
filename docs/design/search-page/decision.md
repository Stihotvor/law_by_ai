# Decision: search-page

## Overview

`src/ui/views/search.py` is the Search page (`/search`) for every signed-in user. It has a
search box, facets in the sidebar and a list of approved documents. `src/ui/search_service.py`
builds the hybrid search from the shared store, one embedding client and one Qdrant client
per process.

## Contract

| Call of the page | Failure | What the user sees |
|---|---|---|
| `HybridSearch.search(query, filters, limit=10)` | `ValueError` | "Search text is not valid." |
| | `SearchUnavailableError` or another error | "Search is not available now. Try again later." |
| | `unavailable` is not empty | a warning above the hits |
| `PostgreSQLStore.facet_counts(filters)` | any | "Filters cannot be read now." The search still works. |
| `ActorThrottle.hit(user_id)` | over the limit | "Too many searches in a short time. Try again later." |
| | `RedisError` | "Search is not available now. Try again later." |
| no hits | | "No results." and no error |

## Rules

- A submit stores the query. A facet choice searches again without a new submit.
- **The facet numbers count all approved documents, not the hits.** `facet_counts` with the
  query would count the full-text matches only. The vector search finds more documents, so a
  hit could belong to a facet with the number 0. The page says what the numbers mean.
- The page asks one count query. A choice in one facet does not change the other numbers.
- The throttle has the limits of the Documents search and its own counter.
- Bad embedding settings turn the vector search off. The text search still works.
- Another user in the same browser session starts with an empty page.

## Not covered

- The quote, the score and the notice: see `docs/design/search-citations/decision.md`.
- Paging. The page shows the 10 best documents.

## Browser tests

The e2e stack has a fake embedding server (`tests/fakes/embeddings.py`). The test
fixture indexes its three documents itself, so the test does not wait for the worker.
