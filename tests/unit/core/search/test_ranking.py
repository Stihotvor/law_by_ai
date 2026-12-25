"""Rank fusion and the provisional score of a hit."""

from __future__ import annotations

import pytest

from core.search.ranking import RRF_K, fuse, score_of, word_share


def test_a_document_in_both_rankings_comes_first() -> None:
    assert fuse(["a", "b", "c"], ["d", "c"]) == ["c", "a", "d", "b"]


def test_fuse_of_one_or_no_ranking_keeps_the_order() -> None:
    assert fuse(["b", "a"], []) == ["b", "a"]
    assert fuse([], []) == []


def test_rrf_constant_is_the_published_one() -> None:
    assert RRF_K == 60


@pytest.mark.parametrize(
    ("query", "text", "share"),
    [
        ("wniosek", "Rodzic składa wnioski.", 1.0),
        ("wniosek paszport", "Rodzic składa wnioski.", 0.5),
        ("paszport", "Rodzic składa wnioski.", 0.0),
        ("ustawa 2024", "Ustawa z 2024r.", 1.0),
        ("?!", "tekst", 0.0),
    ],
)
def test_word_share_counts_words_in_any_form(query: str, text: str, share: float) -> None:
    assert word_share(query, text) == share


@pytest.mark.parametrize(
    ("similarity", "score"), [(None, 0.5), (0.9, 0.7), (-0.4, 0.25), (1.0000001, 0.75)]
)
def test_score_is_the_mean_of_words_and_similarity(similarity: float | None, score: float) -> None:
    assert score_of("wniosek paszport", "wniosek", similarity) == pytest.approx(score)
