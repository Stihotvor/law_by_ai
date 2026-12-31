"""Which articles a question names, and when it is not certain enough to pick one."""

# ruff: noqa: RUF001  # Cyrillic letters and dashes are meant

import time

import pytest

from core.law_versions.named import NamedArticle, named_articles

KC, KPC, KRO, KP = "DU/1964/93", "DU/1964/296", "DU/1964/59", "DU/1974/141"


@pytest.mark.parametrize(
    ("question", "law", "article"),
    [
        ("art. 118 KC", KC, "118"),
        ("Art 118 k.c.", KC, "118"),
        ("Co mówi artykuł 118 § 1 kodeksu cywilnego?", KC, "118"),
        ("KC art. 118 – jaki termin?", KC, "118"),
        ("What is the period in article 118 of the Polish Civil Code?", KC, "118"),
        ("article 5 Code of Civil Procedure", KPC, "5"),
        ("Яка давність за статтею 118 Цивільного кодексу Польщі?", KC, "118"),
        ("ст. 23 Сімейного кодексу", KRO, "23"),
        ("art. 22¹ KP", KP, "22^1"),
        ("art. 22^1 kodeksu pracy", KP, "22^1"),
        ("art. 5A KC", KC, "5a"),
        ("art. 118", None, "118"),
        ("What does article 118 say?", None, "118"),
        ("Co mówi art. 118?", None, "118"),
        ("Що каже стаття 118?", None, "118"),
        ("art. 117 i 118 KC", KC, "117"),
        ("art. 118 KC – jaki termin?", KC, "118"),
        ("article 5 of the Civil Code of Poland", KC, "5"),
        ("art. 118 § 1", None, "118"),
        ("art. 118 w KC", KC, "118"),
        ("art. 118 z k. c.", KC, "118"),
    ],
)
def test_reads_the_named_article(question: str, law: str | None, article: str) -> None:
    assert named_articles(question) == [NamedArticle(law, article)]


def test_reads_each_article_with_its_own_law() -> None:
    found = named_articles("art. 118 KC and art. 23 KRO")

    assert found == [NamedArticle(KC, "118"), NamedArticle(KRO, "23")]
    assert named_articles("art. 5 KC art. 10 KRO") == [
        NamedArticle(KC, "5"),
        NamedArticle(KRO, "10"),
    ]


@pytest.mark.parametrize(
    "question",
    [
        "termin przedawnienia 118",
        "art. 233 KSH",
        "art. 28 prawa budowlanego",
        "art. 6 GDPR",
        "art. 5 ustawy o VAT a KC",
        "art. 5 kodeksu karnego skarbowego",
        "art. 5 przepisów wprowadzających KC",
        "przepisy wprowadzające Kodeks cywilny, art. 5",
        "article 5 of the German Civil Code",
        "German Civil Code art. 5",
        "article 5 of the Civil Code of Ukraine",
        "стаття 5 Цивільного кодексу України",
        "art. 22(1) KP",
        "art. 22-1 KP",
        "art. 22 ze zn. 1 KP",
        "art. 5 a KC",
        "art. 117-119 KC",
        "art. 54 k.k.s.",
        "art. 54 k.k.w.",
        "art. 5 k.k. skarbowy",
        "art. 5 k.p.w.",
        "art. 5 k.p.s.w.",
        "KC, art. 5 ustawy o VAT",
        "Kodeks cywilny: art. 28 prawa budowlanego",
        "art. 5 kodeksu cywilnego francuskiego",
        "art. 5 KC (Ukraina)",
        "стаття 5 Цивільного кодексу (України)",
        "article 5 of the Civil Code, Ukraine",
        "art. 5 k.c. ukraiński",
        "art. 5 Konstytucji USA",
        "art. 5 konstytucji marcowej",
        "art. 5 kodeksu karnego z 1969 r.",
        "art. 22 1",
        "art. 22 (1)",
        "art. 22 1 KP",
        "KP art. 22 1",
        "article 6 2016/679",
        "KC art. 5, KRO art. 10",
        "KC art. 5 KRO art. 10",
        "art. 5, KC art. 10",
    ],
)
def test_picks_nothing_in_doubt(question: str) -> None:
    assert named_articles(question) == []


@pytest.mark.parametrize("head", ["art. 1", "KC", "art. 1 KC"])
def test_a_long_run_of_spaces_stays_fast(head: str) -> None:
    started = time.perf_counter()

    named_articles(head + " " * 4000 + "x art. 2" + " " * 4000 + "x")

    assert time.perf_counter() - started < 1
