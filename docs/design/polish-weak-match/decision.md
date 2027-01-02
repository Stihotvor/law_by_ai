# Warn when Search may not answer a Polish question

## Problem
Polish Search quotes documents for most legal questions that they do not cover.

## Measured
Shared words, also weighted by rarity, do not separate covered from uncovered questions. The best
vector similarity of the hits separates them for long questions, but short covered questions
score as low as uncovered ones. Numbers: `docs/evals/search.md`.

## Decision
The owner chose to warn and keep the quotes, over refusing under 0.75 and over no change.

1. `HybridSearch` marks a result `weak` when no hit has a similarity of at least
   `SEARCH_WEAK_MATCH_SIMILARITY` (0.75). Only hits the reader can see count.
2. No mark for a surely foreign question (it has its own limit), with the vector search down, or
   with no hits.
3. The Search page shows the warning above the quotes. The saved answer holds it in its notice,
   so the history on Ask shows it. No schema change.

## Limits
- The order of the quotes does not change.
- The mark looks at all hits, also those under `MIN_CONFIDENCE` that are not quoted. One close
  hit that is not quoted hides the warning. This is the rule that was measured.
- A hit that the vector search did not return (a date filter, a document with no vectors yet)
  counts as far, so the warning can show although a close text exists.
- 0.75 belongs to the model file that was measured (8-bit EmbeddingGemma 2).
