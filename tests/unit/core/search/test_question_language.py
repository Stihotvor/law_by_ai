"""Is a question foreign to the Polish texts."""

# ruff: noqa: RUF001  # Cyrillic letters are meant

from __future__ import annotations

import pytest

from core.search.question_language import ENGLISH_WORDS, Language, language_of
from core.polish_text import is_known


@pytest.mark.parametrize(
    "query",
    [
        "Ile kosztuje pozew o rozwód?",
        "Jak zlozyc wniosek o swiadczenie na dziecko",  # typed without diacritics
        "zlobek oplata",
        "ZUS PUE",
        "PIT-37",
        "Jak posortować listę w języku Python?",
        "",
        "123",
    ],
)
def test_polish(query: str) -> None:
    assert language_of(query) is Language.POLISH


@pytest.mark.parametrize(
    "query",
    [
        "Як подати на розлучення?",
        "Що таке PESEL",
        "How much does it cost to file for divorce?",
        "What is rozwód",
        "How do I sort a list in Python?",
    ],
)
def test_surely_foreign(query: str) -> None:
    assert language_of(query) is Language.FOREIGN


@pytest.mark.parametrize("query", ["child custody", "Scheidung beantragen"])
def test_mostly_unknown_words_are_probably_foreign(query: str) -> None:
    assert language_of(query) is Language.PROBABLY_FOREIGN


def test_no_english_marker_word_is_a_polish_word() -> None:
    assert [word for word in sorted(ENGLISH_WORDS) if is_known(word)] == []
