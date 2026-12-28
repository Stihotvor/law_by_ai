"""Which articles one article points to."""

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
