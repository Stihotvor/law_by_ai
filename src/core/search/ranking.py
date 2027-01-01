"""Fusion of two rankings and the score of one hit. No I/O.

The score is provisional. No evaluation has checked it, so it is no probability.
"""

from collections.abc import Hashable, Sequence

from core.polish_text import query_groups, word_forms
from core.search.question_language import Language, language_of

# Damping constant of reciprocal rank fusion; 60 is the value of the original paper
# (Cormack et al., 2009). Not tuned on our documents.
RRF_K = 60


def fuse[Key: Hashable](*rankings: Sequence[Key]) -> list[Key]:
    """Join rankings of ids by reciprocal rank fusion, best first.

    A document gets ``1 / (RRF_K + rank)`` from each ranking that holds it. A tie keeps the
    order of the arguments.
    """
    scores: dict[Key, float] = {}
    for ranking in rankings:
        for rank, key in enumerate(ranking, start=1):
            scores[key] = scores.get(key, 0.0) + 1.0 / (RRF_K + rank)
    return sorted(scores, key=lambda key: -scores[key])


def word_share(query: str, text: str) -> float:
    """Return the share of query words that *text* holds in any form, 0 to 1."""
    groups = query_groups(query)
    if not groups:
        return 0.0
    present = word_forms(text)
    return sum(not present.isdisjoint(forms) for forms in groups) / len(groups)


def score_of(
    query: str, quote: str, similarity: float | None, foreign_min_similarity: float
) -> float:
    """Return the score of a hit in 0 to 1.

    For a Polish question it is the mean of the word share and the vector similarity of the
    quote. A close vector alone is weak evidence, because every query has a nearest vector.
    Without a similarity (text search only) it is the word share.

    The texts are Polish, so a foreign question shares no words with them. Its score is the
    similarity, moved so that *foreign_min_similarity* gives 0.5, the default minimum
    confidence. A question that is only probably foreign keeps the higher of the two scores.
    """
    words = word_share(query, quote)
    if similarity is None:
        return words
    mean = (words + min(max(similarity, 0.0), 1.0)) / 2
    language = language_of(query)
    if language is Language.POLISH:
        return mean
    alone = min(max(similarity - foreign_min_similarity + 0.5, 0.0), 1.0)
    return alone if language is Language.FOREIGN else max(mean, alone)
