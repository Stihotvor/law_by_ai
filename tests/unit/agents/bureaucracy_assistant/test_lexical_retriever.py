"""Tests for the lexical retriever adapter."""

from datetime import UTC, date, datetime
from typing import cast

import pytest

from agents.bureaucracy_assistant.lexical_retriever import LexicalRetriever
from core.procedures import (
    Procedure,
    ProcedureService,
    ProcedureStoreError,
    ProcedureSummary,
    Step,
)


def _procedure(slug: str, title: str, *texts: str) -> Procedure:
    steps = tuple(
        Step(
            key=f"step-{i}",
            text=text,
            source_url="https://example.gov.pl/a",
            last_checked=date(2025, 1, 1),
            verify_with_office="Urzad",
        )
        for i, text in enumerate(texts)
    )
    return Procedure(schema_version=1, slug=slug, title=title, steps=steps)


class FakeProcedures:
    """Stand-in for the procedure reader with fixed procedures."""

    def __init__(self, procedures: list[Procedure], missing: tuple[str, ...] = ()) -> None:
        self._procedures = {p.slug: p for p in procedures}
        self._missing = missing

    def list_procedures(self) -> list[ProcedureSummary]:
        now = datetime(2026, 11, 27, tzinfo=UTC)
        listed = [
            ProcedureSummary(slug=s, title=p.title, revision=1, updated_at=now)
            for s, p in self._procedures.items()
        ]
        return listed + [
            ProcedureSummary(slug=s, title=s, revision=1, updated_at=now) for s in self._missing
        ]

    def get_procedure(self, slug: str) -> Procedure | None:
        return self._procedures.get(slug)


class FailingProcedures:
    """Reader whose store is down."""

    def list_procedures(self) -> list[ProcedureSummary]:
        raise ProcedureStoreError("down")


def _retriever(reader: object) -> LexicalRetriever:
    return LexicalRetriever(cast(ProcedureService, reader))


PESEL = _procedure("pesel", "Get a PESEL number", "Submit the application at the office")


def test_no_overlap_gives_zero() -> None:
    found = _retriever(FakeProcedures([PESEL])).search("how do I bake bread", 3)
    assert [c.slug for c in found] == ["pesel"]
    assert all(c.score == 0.0 for c in found)


def test_score_never_exceeds_one() -> None:
    question = "get pesel number submit application office " * 3
    found = _retriever(FakeProcedures([PESEL])).search(question, 3)
    assert 0.0 < found[0].score <= 1.0


def test_polish_question_matches_polish_terms() -> None:
    meldunek = _procedure("registration", "Residence", "Dokonaj zameldowanie w urzedzie")
    reader = FakeProcedures([PESEL, meldunek])
    found = _retriever(reader).search("Jak załatwić zameldowanie", 3)
    assert found[0].slug == "registration"
    assert found[0].score > 0.0


@pytest.mark.parametrize("question", ["ZAMELDOWANIE", "zameldowanię"])
def test_case_and_diacritics_do_not_matter(question: str) -> None:
    meldunek = _procedure("registration", "Residence", "zameldowanie")
    found = _retriever(FakeProcedures([meldunek])).search(question, 3)
    assert found[0].score > 0.0


def _three_titles() -> FakeProcedures:
    return FakeProcedures(
        [
            PESEL,
            _procedure("tax", "Tax number", "Visit the tax office"),
            _procedure("visa", "Visa number", "Pay a fee"),
        ]
    )


def test_term_shared_by_three_titles_stays_below_default_threshold() -> None:
    found = _retriever(_three_titles()).search("number", 3)
    assert all(0.0 < c.score < 0.5 for c in found)


def test_step_only_term_stays_below_default_threshold() -> None:
    found = _retriever(FakeProcedures([PESEL])).search("submit", 3)
    assert 0.0 < found[0].score < 0.5


def test_unique_title_term_passes_default_threshold() -> None:
    other = _procedure("other", "Tax form", "Visit the tax office")
    found = _retriever(FakeProcedures([PESEL, other])).search("pesel", 3)
    assert found[0].slug == "pesel"
    assert found[0].score >= 0.5
    assert found[1].score == 0.0


def test_title_term_outweighs_step_only_term() -> None:
    other = _procedure("other", "Tax form", "Visit the tax office")
    reader = FakeProcedures([PESEL, other])
    title = _retriever(reader).search("pesel", 3)[0].score
    step = _retriever(reader).search("visit", 3)[0].score
    assert title > step


def test_shorter_title_wins_a_term_shared_by_two_titles() -> None:
    long_title = _procedure(
        "long", "Tax number for a foreign national resident abroad", "Visit the office"
    )
    found = _retriever(FakeProcedures([PESEL, long_title])).search("number", 3)
    assert [c.slug for c in found] == ["pesel", "long"]
    assert found[0].score >= 0.5 > found[1].score


def test_score_does_not_depend_on_the_top_hit() -> None:
    stronger = _procedure("stronger", "Passport photo visa fee", "Pay the fee")
    alone = _retriever(FakeProcedures([PESEL])).search("pesel office", 3)[0].score
    beside = _retriever(FakeProcedures([PESEL, stronger])).search("pesel office", 3)
    assert {c.slug: c.score for c in beside}["pesel"] == alone


def test_limit_applied_and_best_first() -> None:
    a = _procedure("aaa", "Alpha", "passport photo")
    b = _procedure("bbb", "Beta", "passport photo visa fee")
    c = _procedure("ccc", "Gamma", "nothing")
    found = _retriever(FakeProcedures([a, b, c])).search("passport photo visa fee", 2)
    assert [x.slug for x in found] == ["bbb", "aaa"]
    assert found[0].score > found[1].score


def test_ties_break_by_slug() -> None:
    reader = FakeProcedures([_procedure("zzz", "T", "x"), _procedure("aaa", "T", "x")])
    found = _retriever(reader).search("bread", 5)
    assert [c.slug for c in found] == ["aaa", "zzz"]


def test_missing_procedure_is_skipped() -> None:
    found = _retriever(FakeProcedures([PESEL], missing=("ghost",))).search("pesel", 5)
    assert [c.slug for c in found] == ["pesel"]


def test_store_failure_propagates() -> None:
    with pytest.raises(ProcedureStoreError, match="down"):
        _retriever(FailingProcedures()).search("pesel", 3)


def test_stop_words_only_question_scores_zero() -> None:
    found = _retriever(FakeProcedures([PESEL])).search("how do I the", 3)
    assert found[0].score == 0.0


def test_candidate_carries_the_procedure_revision() -> None:
    stored = PESEL.model_copy(update={"revision": 3})
    found = _retriever(FakeProcedures([stored, _procedure("x", "Other", "text")])).search(
        "pesel", 3
    )
    assert {c.slug: c.revision for c in found} == {"pesel": 3, "x": None}


def test_candidate_carries_slug_and_title() -> None:
    found = _retriever(FakeProcedures([PESEL])).search("pesel", 3)
    assert (found[0].slug, found[0].title) == ("pesel", "Get a PESEL number")


def test_exact_scores_for_title_and_step_terms() -> None:
    # Title "Get a PESEL number" has 2 terms: strength 0.5 + 0.5 / 3. Step term: 0.25.
    other = _procedure("other", "Tax form", "Visit the tax office")
    reader = FakeProcedures([PESEL, other])
    title_mass = 0.5 + 0.5 / 3
    assert _retriever(reader).search("pesel", 1)[0].score == pytest.approx(
        title_mass / (title_mass + 0.29)
    )
    assert _retriever(reader).search("submit", 1)[0].score == pytest.approx(0.25 / (0.25 + 0.29))
