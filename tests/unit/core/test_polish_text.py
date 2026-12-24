"""Polish text reduction with the real Morfeusz analyser."""

import logging
import unicodedata
from collections.abc import Callable

import morfeusz2
import pytest

from core import polish_text
from core.polish_text import base_forms, index_terms, query_groups


def _cost(*term_strings: str) -> int:
    """Cost of the emitted terms, counted the way the module budgets them."""
    seen: set[str] = set()
    total = 0
    for term in " ".join(term_strings).split():
        total += 2 if term in seen else len(term.encode()) + 6
        seen.add(term)
    return total


@pytest.mark.parametrize("word", ["dzieci", "Dzieci"])
def test_inflected_word_reduces_to_its_base_form(word: str) -> None:
    assert "dziecko" in base_forms(word)
    assert base_forms(word) == base_forms(word.upper())


def test_ambiguous_word_keeps_every_base_form() -> None:
    forms = base_forms("lata")

    assert {"lato", "rok", "latać"} <= set(forms)
    assert not any(":" in form for form in forms)
    assert len(forms) == len(set(forms))
    assert base_forms("LATA") == forms


def test_glued_endings_are_dropped() -> None:
    forms = base_forms("miałem")

    assert {"mieć", "miał"} <= set(forms)
    assert "być" not in forms


def test_unknown_words_and_numbers_match_themselves() -> None:
    assert base_forms("PESEL") == ("pesel",)
    assert base_forms("2024") == ("2024",)


def test_decomposed_text_and_soft_hyphens() -> None:
    composed = "miałem łódź i dzieci"
    decomposed = unicodedata.normalize("NFD", composed)
    hyphenated = composed.replace("dzieci", "dzie\u00adci")

    assert decomposed != composed
    assert query_groups(decomposed) == query_groups(composed)
    assert query_groups(hyphenated) == query_groups(composed)


def test_long_word_is_not_analysed(monkeypatch: pytest.MonkeyPatch) -> None:
    class Refusing:
        def analyse(self, word: str) -> list[object]:
            raise AssertionError("a long word must not be analysed")

    monkeypatch.setattr(polish_text, "_analyser", Refusing())
    size = polish_text._cached_forms.cache_info().currsize

    assert base_forms("A" * 65) == ("a" * 65,)
    assert polish_text._cached_forms.cache_info().currsize == size


def test_query_groups_are_distinct_and_capped() -> None:
    words = [f"q{number}x" for number in range(40)]

    groups = query_groups(" ".join(["q0x", "Q0X", *words]))

    assert groups == [(word,) for word in words[:32]]
    assert query_groups("?! _") == []


def test_budget_limits_the_index_strings(caplog: pytest.LogCaptureFixture) -> None:
    content = " ".join(f"q{number}x" for number in range(90_000))

    with caplog.at_level(logging.WARNING, logger=polish_text.__name__):
        title_terms, content_terms = index_terms("dzieci PESEL", content)

    assert _cost(title_terms, content_terms) <= 900_000
    assert title_terms.split() == ["dziecko", "pesel"]
    assert content_terms
    assert len(caplog.records) == 1
    assert "q0x" not in caplog.text


def test_repeats_are_capped(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger=polish_text.__name__):
        title_terms, content_terms = index_terms("", "dzieci " * 1000)

    assert title_terms == ""
    assert content_terms.split() == ["dziecko"] * 255
    assert caplog.records == []


@pytest.mark.parametrize(
    "call",
    [lambda: base_forms("dzieci"), lambda: index_terms("dzieci", "")],
    ids=["base_forms", "index_terms"],
)
def test_analyser_cannot_load(monkeypatch: pytest.MonkeyPatch, call: Callable[[], object]) -> None:
    def broken(**_: object) -> None:
        raise RuntimeError("no dictionary")

    monkeypatch.setattr(morfeusz2, "Morfeusz", broken)
    monkeypatch.setattr(polish_text, "_analyser", None)
    polish_text._cached_forms.cache_clear()

    with pytest.raises(RuntimeError, match="no dictionary"):
        call()


def test_query_is_cut_before_analysis() -> None:
    limit = polish_text.MAX_QUERY_CHARS
    query = "q0x".ljust(limit) + "q1x"

    assert limit == 1000
    assert query_groups(query) == [("q0x",)]


def test_a_word_with_a_digit_keeps_its_suffix() -> None:
    assert query_groups("2024b") == [("2024b",)]


def test_the_index_also_holds_the_number_of_a_word_with_a_digit() -> None:
    assert index_terms("2024r", "5a 2024")[0].split() == ["2024r", "2024"]
    assert index_terms("", "5a 2024")[1].split() == ["5a", "5", "2024"]
