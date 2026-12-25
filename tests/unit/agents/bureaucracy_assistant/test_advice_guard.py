"""Tests for the deterministic advice guard."""

import pytest

from agents.bureaucracy_assistant.advice_guard import is_advice_request


def test_english_advice_is_flagged() -> None:
    assert is_advice_request("should I sue my employer") is True


def test_procedure_question_is_not_flagged() -> None:
    assert is_advice_request("how do I get a PESEL") is False


@pytest.mark.parametrize("question", ["Czy powinienem pozwać pracodawcę", "Czy wygram sprawę"])
def test_polish_advice_is_flagged(question: str) -> None:
    assert is_advice_request(question) is True


@pytest.mark.parametrize("question", ["SHOULD I SUE MY LANDLORD", "czy powinienem pozwac"])
def test_case_and_diacritics_do_not_matter(question: str) -> None:
    assert is_advice_request(question) is True


def test_polish_procedure_question_is_not_flagged() -> None:
    assert is_advice_request("Jak zdobyć numer PESEL") is False


@pytest.mark.parametrize(
    "question",
    [
        "Should I appeal this decision?",
        "Can I win against the office?",
        "Is it legal to keep my deposit?",
        "What are my chances in court?",
        "Do I have a case?",
        "Czy powinnam pozwać wynajmującego",
        "Czy mam szanse w sądzie",
        "Czy warto pozwać urząd",
    ],
)
def test_other_advice_phrases_are_flagged(question: str) -> None:
    assert is_advice_request(question) is True


@pytest.mark.parametrize(
    "question",
    [
        "Where do I apply for a residence card",
        "Gdzie złożyć wniosek o kartę pobytu",
        "",
    ],
)
def test_other_procedure_questions_are_not_flagged(question: str) -> None:
    assert is_advice_request(question) is False


@pytest.mark.parametrize(
    "question",
    [
        "Should I\nsue over PESEL",
        "should I\tsue the office",
        "should   I    sue",
        "czy  wygram\nsprawe",
    ],
)
def test_whitespace_variants_of_advice_are_flagged(question: str) -> None:
    assert is_advice_request(question) is True


def test_whitespace_in_procedural_question_stays_accepted() -> None:
    assert is_advice_request("how do\nI   get\ta PESEL") is False
