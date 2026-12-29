"""Which articles one article points to."""

import pytest

from agents.knowledge_graph.extraction import article_references

KC = "DU/1964/93"


def test_own_and_code_references_only() -> None:
    text = (
        "Przepis art. 649^1 § 1 i art. 5 stosuje się; art. 10 Kodeksu pracy, "
        "art. 7 niniejszej ustawy oraz art. 8 tej ustawy. Także art. 5."
    )

    assert article_references(KC, text) == [
        (KC, "649^1"),
        (KC, "5"),
        ("DU/1974/141", "10"),
        (KC, "7"),
    ]


@pytest.mark.parametrize(
    ("text", "articles"),
    [
        # An article of an amended act, named before the number.
        ("W ustawie z dnia 5 maja 1999 r. o x (Dz. U. poz. 7) w art. 12 uchyla się ust. 2", []),
        # Other acts in wordings of their own.
        ("art. 12 dotychczasowej ustawy", []),
        ("art. 5 odrębnej ustawy", []),
        ("art. 8 Europejskiej Konwencji", []),
        ("art. 5 przepisów wprowadzających Kodeks cywilny", []),
        ("art. 5 k.p.c.", []),
        # A list broken by "w" shares the act that follows it.
        ("w art. 27 i w art. 30c ustawy z dnia 26 lipca 1991 r. o podatku", []),
        ("art. 5 oraz w art. 7 Kodeksu pracy", [("DU/1974/141", "5"), ("DU/1974/141", "7")]),
        # Quoted words are not references.
        ('wyrazy "art. 5 Kodeksu cywilnego" zastępuje się wyrazami "art. 6"', []),
        # A code cited by its statute.
        ("art. 415 ustawy z dnia 23 kwietnia 1964 r. - Kodeks cywilny", [(KC, "415")]),
        # A count of days is no article.
        ("w terminie określonym w art. 5, 30 dni od dnia doręczenia", [(KC, "5")]),
        # Ranges keep their middle.
        ("art. 5 do 7", [(KC, "5"), (KC, "6"), (KC, "7")]),
        ("art. 5 do art. 7", [(KC, "5"), (KC, "6"), (KC, "7")]),
        ("art. 22^1-22^3", [(KC, "22^1"), (KC, "22^2"), (KC, "22^3")]),
        ("art. 5 niniejszej ustawy", [(KC, "5")]),
        ("art. 22^3-22^1", [(KC, "22^3"), (KC, "22^1")]),
        ("art. 22^10-22^12", [(KC, "22^10"), (KC, "22^11"), (KC, "22^12")]),
        ("W Kodeksie pracy w art. 5 uchyla się ust. 2.", []),
        ("art. 5 ustawy z dnia 19 kwietnia 1969 r. - Kodeks karny (Dz. U. Nr 13, poz. 94)", []),
        ("art. 5 Kodeksu karnego z 1969 r.", []),
        # The publication names another act of the same year.
        (
            "art. 5 ustawy z dnia 23 kwietnia 1964 r. - Kodeks cywilny (Dz. U. z 1964 r. poz. 94)",
            [],
        ),
        ("art. 5 Kodeksu cywilnego (Dz. U. Nr 16, poz. 94)", []),
        ("art. 5 Kodeksu cywilnego (Dz. U. Nr 16, poz. 93)", [(KC, "5")]),
        ("art. 5 Kodeksu cywilnego (Dz. U. z 2023 r. poz. 1610)", [(KC, "5")]),
        ("art. 5 Kodeksu karnego (Dz. U. z 1969 r. poz. 94)", []),
        ("art. 6 Europejskiej Karty Społecznej", []),
        ("art. 6 Karty Nauczyciela", []),
        ("art. 5, a także art. 6 ustawy o x", []),
        ("art. 5, a także w art. 7 Kodeksu pracy", [("DU/1974/141", "5"), ("DU/1974/141", "7")]),
    ],
)
def test_reads_legal_wordings(text: str, articles: list[tuple[str, str]]) -> None:
    assert article_references(KC, text) == articles
