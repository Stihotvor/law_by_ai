"""Tests for the lexical retriever adapter (alias matching)."""

from datetime import UTC, datetime
from typing import cast

import pytest

from agents.bureaucracy_assistant.lexical_retriever import LexicalRetriever
from agents.bureaucracy_assistant.types import Candidate
from core.procedures import ProcedureService, ProcedureStoreError, ProcedureSummary

NOW = datetime(2026, 11, 27, tzinfo=UTC)


def _summary(slug: str, *aliases: str, title: str = "Title", revision: int = 1) -> ProcedureSummary:
    return ProcedureSummary(
        slug=slug, title=title, revision=revision, updated_at=NOW, aliases=aliases
    )


class FakeProcedures:
    """Reader with fixed summaries. It has no ``get_procedure``: the search must not need it."""

    def __init__(self, *summaries: ProcedureSummary) -> None:
        self._summaries = list(summaries)

    def list_procedures(self) -> list[ProcedureSummary]:
        return self._summaries


class FailingProcedures:
    """Reader whose store is down."""

    def list_procedures(self) -> list[ProcedureSummary]:
        raise ProcedureStoreError("down")


def _search(question: str, *summaries: ProcedureSummary, limit: int = 5) -> list[Candidate]:
    reader = cast(ProcedureService, FakeProcedures(*summaries))
    return LexicalRetriever(reader).search(question, limit)


def _by_slug(question: str, *summaries: ProcedureSummary) -> dict[str, float]:
    return {c.slug: c.score for c in _search(question, *summaries)}


PESEL = _summary("pesel", "PESEL", "PESEL number")
CARD = _summary("card", "residence card", "karta pobytu")
TAX = _summary("tax", "NIP", "PESEL or NIP")


def test_no_alias_match_gives_zero() -> None:
    assert _by_slug("how do I bake bread", PESEL, CARD) == {"pesel": 0.0, "card": 0.0}


def test_procedure_without_aliases_never_matches() -> None:
    """Fail closed: the title alone is not evidence."""
    assert _by_slug("Get a passport", _summary("passport", title="Get a passport")) == {
        "passport": 0.0
    }


def test_title_words_do_not_count() -> None:
    """Live finding: the tax title names PESEL, so it beat the PESEL procedure."""
    tax = _summary("tax", "NIP", title="Tax identification number (PESEL or NIP)")
    scores = _by_slug("How do I get a PESEL number at the municipal office?", tax, PESEL)
    assert scores == {"pesel": pytest.approx(0.8), "tax": 0.0}


@pytest.mark.parametrize(
    ("question", "score"), [("pesel", 1 / 1.5), ("pesel number", 2 / 2.5), ("number", 0.0)]
)
def test_score_grows_with_the_matched_words(question: str, score: float) -> None:
    assert _by_slug(question, PESEL)["pesel"] == pytest.approx(score)


def test_words_of_several_aliases_add_up() -> None:
    summary = _summary("card", "residence card", "MOS account")
    assert _by_slug("MOS account for a residence card", summary)["card"] == pytest.approx(4 / 4.5)


def test_repeated_word_counts_once() -> None:
    assert _by_slug("PESEL pesel Pesel", PESEL)["pesel"] == pytest.approx(1 / 1.5)


def test_every_alias_word_is_needed_in_any_order() -> None:
    assert _by_slug("a card for my residence", CARD)["card"] == pytest.approx(0.8)
    assert _by_slug("my credit card", CARD)["card"] == 0.0
    assert _by_slug("my residence", CARD)["card"] == 0.0


@pytest.mark.parametrize(
    "question",
    [
        "Jak dostać kartę pobytu?",
        "KARTA POBYTU",
        "wydanie karty pobytu",
        "karty pobytu",
        "w sprawie kart pobytu",
    ],
)
def test_polish_inflection_and_case_do_not_matter(question: str) -> None:
    assert _by_slug(question, CARD)["card"] == pytest.approx(0.8)


def test_decomposed_letters_do_not_split_a_word() -> None:
    summary = _summary("id", "tożsamość")
    assert _by_slug("moja toz\u0307samos\u0301c\u0301", summary)["id"] > 0.5


def test_alias_spelling_matches_a_question_without_diacritics() -> None:
    summary = _summary("card", "kartę pobytu")
    assert _by_slug("jak dostac karte pobytu", summary)["card"] == pytest.approx(0.8)


@pytest.mark.parametrize("alias", ["how do I", "jak"])
def test_alias_of_stop_words_only_never_matches(alias: str) -> None:
    assert _by_slug("how do I bake bread, jak", _summary("x", alias)) == {"x": 0.0}


def test_stop_words_only_question_scores_zero() -> None:
    assert _by_slug("how do I the", PESEL) == {"pesel": 0.0}


def test_less_specific_match_stays_below_the_default_threshold() -> None:
    """ "PESEL" is a part of "PESEL or NIP": only the longer reading passes."""
    scores = _by_slug("Do I need a PESEL or a NIP?", PESEL, TAX)
    assert scores == {"tax": pytest.approx(0.8), "pesel": pytest.approx(1 / 3)}


def test_independent_procedures_tie_at_the_lowest_score() -> None:
    """Two named procedures are ambiguous, whichever has the longer alias."""
    found = _search("How do I get a PESEL if I have a residence card?", PESEL, CARD, TAX)
    assert [c.slug for c in found] == ["card", "pesel", "tax"]
    assert [c.score for c in found] == [pytest.approx(1 / 1.5), pytest.approx(1 / 1.5), 0.0]


def test_equal_matches_tie() -> None:
    scores = _by_slug("pesel number", PESEL, _summary("copy", "PESEL number"))
    assert scores == {"pesel": pytest.approx(0.8), "copy": pytest.approx(0.8)}


def test_less_specific_match_does_not_lower_the_best_one() -> None:
    assert _by_slug("PESEL or NIP", TAX)["tax"] == _by_slug("PESEL or NIP", TAX, PESEL)["tax"]


def test_limit_applied_and_best_first() -> None:
    found = _search("PESEL or NIP", PESEL, TAX, CARD, limit=2)
    assert [c.slug for c in found] == ["tax", "pesel"]


def test_ties_break_by_slug() -> None:
    found = _search("bread", _summary("zzz", "x"), _summary("aaa", "x"))
    assert [c.slug for c in found] == ["aaa", "zzz"]


def test_no_procedures_gives_no_candidates() -> None:
    assert _search("pesel") == []


def test_store_failure_propagates() -> None:
    reader = cast(ProcedureService, FailingProcedures())
    with pytest.raises(ProcedureStoreError, match="down"):
        LexicalRetriever(reader).search("pesel", 3)


def test_candidate_carries_slug_title_and_revision() -> None:
    summary = _summary("pesel", "PESEL", title="Get a PESEL number", revision=3)
    found = _search("pesel", summary)[0]
    assert (found.slug, found.title, found.revision) == ("pesel", "Get a PESEL number", 3)


@pytest.mark.parametrize(
    ("question", "score"),
    [
        ("When do I file a tax return?", 3 / 3.5),
        ("FILE A TAX RETURN", 3 / 3.5),
        ("I file a tax-return", 3 / 3.5),
        ("Is tax due if I file and return?", 0.0),
        ("File a VAT tax return", 0.0),
        ("File a tax return for a gift", 0.0),
        ("File a tax return for a company", 0.0),
    ],
)
def test_a_tax_return_alias_keeps_to_its_own_tax(question: str, score: float) -> None:
    found = _by_slug(question, _summary("pit", "file tax return"))

    assert found["pit"] == pytest.approx(score)


@pytest.mark.parametrize(
    ("alias", "question", "matches"),
    [
        # "income": no adjacency rule, and only a company tax is refused.
        ("file income tax return", "How is tax on income filed in a file and return?", True),
        ("file income tax return", "File an income tax return on property", True),
        ("file income tax return", "File a corporate income tax return", False),
        # "PIT" names the tax, so no rule applies.
        ("PIT tax return", "Return the tax: VAT and PIT of a company", True),
        # Only "tax" with "return" is a tax return.
        ("file tax form", "File the VAT tax form", True),
        ("return a parcel", "Return a parcel to a company", True),
        ("tax return", "When is the VAT tax return due?", False),
        ("tax return", "When do I file a value added tax return?", False),
        ("tax return", "When do I file a Value-Added tax return?", False),
        # An alias of another tax keeps the words that name its own tax.
        ("VAT tax return", "VAT tax return", True),
        ("value added tax return", "value added tax return", True),
        ("corporate income tax return", "corporate income tax return", True),
        ("property tax return", "property tax return", True),
        ("VAT tax return", "VAT tax return of my company", False),
    ],
)
def test_the_tax_return_rules_apply_only_where_meant(
    alias: str, question: str, matches: bool
) -> None:
    assert (_by_slug(question, _summary("a", alias))["a"] > 0) is matches
