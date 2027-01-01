# ruff: noqa: RUF001  # Cyrillic letters and apostrophes are meant
import unicodedata

import pytest

from core.law_versions.glossary import TERMS, polish_terms
from core.law_versions.search import question_words


@pytest.mark.parametrize(
    ("question", "word"),
    [
        ("When is a claim time-barred?", "przedawnienia"),
        ("What is the LIMITATION PERIOD?", "przedawnienia"),
        ("Коли спливає позовна давність?", "przedawnienia"),
        ("Строк позовної давності", "przedawnienia"),
        ("Can I take back a gift?", "darowizna"),
        ("Що таке договір дарування?", "darowizna"),
        ("In what forms can I make a will?", "testament"),
        ("Чи є недійсним договір, що порушує закон?", "nieważna"),
        ("Is misuse of rights allowed?", "nadużycie"),
        ("From what age must a child consent to being adopted?", "przysposobienie"),
        ("Do I pay maintenance for my adult child?", "alimentacyjne"),
        ("My boss keeps harassing and humiliating me at work.", "mobbing"),
        ("How long is the notice period?", "wypowiedzenia"),
        ("Can my family join me for family reunification?", "połączenie"),
    ],
)
def test_a_legal_phrase_gives_polish_words(question: str, word: str) -> None:
    assert word in polish_terms(question).split()


@pytest.mark.parametrize("apostrophe", ["'", "’", "ʼ"])
def test_every_apostrophe_reads_the_same(apostrophe: str) -> None:
    assert "połączenie" in polish_terms(f"Возз{apostrophe}єднання сім{apostrophe}ї").split()


def test_reads_decomposed_letters_and_soft_hyphens() -> None:
    assert polish_terms(unicodedata.normalize("NFD", "позовна давність мій"))
    assert polish_terms("limi\u00adtation period")


@pytest.mark.parametrize(
    "question",
    [
        "",
        "Po ilu latach przedawnia się roszczenie?",
        "Czy testament i mobbing są ważne w umowie o pracę?",
        "I will pay tomorrow",
        "What is the weather like in Warsaw?",
        "Which river is the longest?",
        "Яка сьогодні погода?",
        "Ile kosztuje tort",
        "Найменший найменування",
        "Піду гуляти з Вадимом",
        "Мій паспорт недійсний",
        "How long is paternity leave?",
        "When was this act adopted?",
        "Who pays maintenance for the building?",
        "Someone harasses me by phone",
        "The gifted pianist played adoptive rhythms of the sealease",
    ],
)
def test_other_questions_give_no_words(question: str) -> None:
    assert polish_terms(question) == ""


def test_the_words_come_once_in_a_fixed_order() -> None:
    first = polish_terms("overtime and annual leave, overtime again")

    assert first == polish_terms("annual leave and overtime")
    assert len(first.split()) == len(set(first.split()))


@pytest.mark.parametrize("words", [words for _, words in TERMS])
def test_each_entry_can_find_an_article_alone(words: str) -> None:
    assert len(question_words(words)) >= 2
