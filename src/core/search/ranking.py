"""Fusion of two rankings and the score of one hit. No I/O.

The score is provisional. No evaluation has checked it, so it is no probability.
"""

from collections.abc import Hashable, Sequence

from core.polish_text import query_groups, word_forms

# Damping constant of reciprocal rank fusion; 60 is the value of the original paper
# (Cormack et al., 2009). Not tuned on our documents.
RRF_K = 60


def fuse[Key: Hashable](
    *rankings: Sequence[Key], weights: Sequence[float] | None = None
) -> list[Key]:
    """Join rankings of ids by reciprocal rank fusion, best first.

    A document gets ``weight / (RRF_K + rank)`` from each ranking that holds it; the weight
    is 1 unless *weights* gives one for each ranking. A tie keeps the
    order of the arguments.
    """
    scores: dict[Key, float] = {}
    for ranking, weight in zip(rankings, weights or [1.0] * len(rankings), strict=True):
        for rank, key in enumerate(ranking, start=1):
            scores[key] = scores.get(key, 0.0) + weight / (RRF_K + rank)
    return sorted(scores, key=lambda key: -scores[key])


def word_share(query: str, text: str) -> float:
    """Return the share of query words that *text* holds in any form, 0 to 1."""
    groups = query_groups(query)
    if not groups:
        return 0.0
    present = word_forms(text)
    return sum(not present.isdisjoint(forms) for forms in groups) / len(groups)


def score_of(query: str, quote: str, similarity: float | None) -> float:
    """Return the score of a hit in 0 to 1.

    It is the mean of the word share and the vector similarity of the quote. A close vector
    alone is weak evidence, because every query has a nearest vector. Without a similarity
    (text search only) it is the word share.
    """
    words = word_share(query, quote)
    if similarity is None:
        return words
    return (words + min(max(similarity, 0.0), 1.0)) / 2
