"""Links between laws: two fixture acts with all expected links, and one case per rule.

The fixture acts are invented. They use the wording of Polish legislative technique.
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from agents.knowledge_graph import extraction
from agents.knowledge_graph.extraction import Extraction, Reason, extract_links

LAWS = Path(__file__).resolve().parents[3] / "fixtures" / "laws"
KEY = "DU/2024/400"

AMENDING_ACT = {
    (KEY, "AMENDS", "DU/2023/810"),
    ("1", "AMENDS", "DU/2023/810"),
    ("1", "AMENDS", "DU/2023/810#art-4"),
    ("1", "AMENDS", "DU/2023/810#art-5a"),
    (KEY, "AMENDS", "DU/1964/93"),
    ("2", "AMENDS", "DU/1964/93"),
    ("2", "AMENDS", "DU/1964/93#art-22^1"),
    (KEY, "CITES", "DU/2024/572"),
    ("3", "CITES", "DU/2024/572#art-7"),
    ("3", "CITES", "DU/2024/572#art-9"),
    ("3", "CITES", "DU/2024/572#art-104"),
    (KEY, "CITES", "DU/1997/483"),
    ("3", "CITES", "DU/1997/483#art-32"),
    ("4", "CITES", f"{KEY}#art-3"),
    ("4", "CITES", f"{KEY}#art-5"),
    ("4", "CITES", f"{KEY}#art-6"),
    ("4", "CITES", f"{KEY}#art-7"),
    ("5", "CITES", "DU/2024/572"),
    (KEY, "REPEALS", "DU/2007/1378"),
    ("7", "REPEALS", "DU/2007/1378"),
    (KEY, "REPEALS", "DU/2015/2100"),
    ("7", "REPEALS", "DU/2015/2100"),
}
FEE = "DU/2024/900"
CONSOLIDATED_ACT = {
    (FEE, "CITES", "DU/2019/1461"),
    (FEE, "CITES", "DU/2019/1461#art-16"),
    ("1", "CITES", f"{FEE}#art-2"),
    ("1", "CITES", f"{FEE}#art-3"),
    (FEE, "CITES", "DU/1964/93"),
    ("1", "CITES", "DU/1964/93"),
    (FEE, "CITES", "DU/1997/926"),
    ("2", "CITES", "DU/1997/926#art-21"),
    (FEE, "CITES", "DU/2023/519"),
    ("3", "CITES", "DU/2023/519#art-98"),
    ("3", "CITES", "DU/2023/519#art-127"),
    (FEE, "CITES", "DU/1997/553"),
    ("4", "CITES", "DU/1997/553#art-218"),
    (FEE, "CITES", "DU/1964/296"),
    ("4", "CITES", "DU/1964/296#art-183"),
    (FEE, "CITES", "MP/2020/15"),
    ("5", "CITES", "MP/2020/15"),
    (FEE, "REPEALS", "DU/1999/173"),
    ("7", "REPEALS", "DU/1999/173"),
}


def _links(found: Extraction) -> set[tuple[str, str, str]]:
    """Links as (source, type, target); the source article without its law."""
    return {
        (
            link.edge.source_key.removeprefix(f"{found.law_key}#art-"),
            link.edge.relationship.value,
            link.edge.target_key,
        )
        for link in found.links
    }


def _missed(found: Extraction) -> list[tuple[str, Reason]]:
    prefix = f"{found.law_key}#art-"
    return [(u.source_key.removeprefix(prefix), u.reason) for u in found.unresolved]


def _run(text: str) -> Extraction:
    return extract_links(KEY, text)


def test_amending_act_gives_exactly_the_expected_links() -> None:
    found = extract_links(KEY, (LAWS / "DU_2024_400.txt").read_text(encoding="utf-8"))
    assert found.articles == tuple("12345678")
    assert _links(found) == AMENDING_ACT
    assert len(found.links) == len(AMENDING_ACT)
    assert _missed(found) == [("6", Reason.UNCLEAR_ACT), ("5", Reason.NO_PUBLICATION)]
    assert not found.truncated


def test_consolidated_act_gives_exactly_the_expected_links() -> None:
    found = extract_links(FEE, (LAWS / "DU_2024_900.txt").read_text(encoding="utf-8"))
    assert _links(found) == CONSOLIDATED_ACT
    assert _missed(found) == [("4", Reason.UNKNOWN_ARTICLE)]


def test_same_text_gives_the_same_rows() -> None:
    text = (LAWS / "DU_2024_400.txt").read_text(encoding="utf-8")
    rows = _run(text).rows()
    assert rows == _run(text).rows()
    assert len(rows) == len(AMENDING_ACT) + 2
    assert all((row.target_key is None) == (row.reason is not None) for row in rows)
    assert all(0 < len(row.quote) <= extraction.MAX_QUOTE for row in rows)


@pytest.mark.parametrize(
    ("text", "links"),
    [
        # The year of an old publication is the year of the act.
        ("ustawy z dnia 5 maja 1999 r. o x (Dz. U. Nr 1, poz. 7)", {"DU/1999/7"}),
        ("ustawy z dnia 5 maja 1999 r. o x (Dz. U. z 2000 r. Nr 1, poz. 7)", {"DU/2000/7"}),
        # A publication with no act before it.
        ("Zob. Dz.U. z 2020 r. poz. 5.", {"DU/2020/5"}),
        # Another act stands between the act and the publication.
        ("ustawy z dnia 5 maja 1999 r. o x; Dz. U. z 2020 r. poz. 5", {"DU/2020/5"}),
        # The law itself and quoted text are no targets.
        ("ustawy z dnia 5 maja 2024 r. o x (Dz. U. poz. 400)", set[str]()),
        ("brzmienie: „Dz. U. z 2020 r. poz. 5”", set[str]()),
        ("Zmiany zostały ogłoszone w Dz. U. z 2020 r. poz. 5", set[str]()),
        # An act of the European Union has no key here.
        (
            "rozporządzenia Parlamentu Europejskiego i Rady nr 5 z dnia 5 maja 1999 r.",
            set[str](),
        ),
    ],
)
def test_publication_forms(text: str, links: set[str]) -> None:
    found = _run(text)
    assert {link.edge.target_key for link in found.links} == links
    assert all(link.edge.source_key == KEY for link in found.links)


@pytest.mark.parametrize(
    ("text", "kind", "target"),
    [
        ("Traci moc ustawa z dnia 5 maja 1999 r. o x (Dz. U. poz. 7).", "REPEALS", "DU/1999/7"),
        ("Uchyla się ustawę z dnia 5 maja 1999 r. o x (Dz. U. poz. 7).", "REPEALS", "DU/1999/7"),
        ("Nie traci mocy ustawa z dnia 5 maja 1999 r. o x (Dz. U. poz. 7).", "CITES", "DU/1999/7"),
        ("Traci moc uchwała. Stosuje się Dz. U. z 1999 r. poz. 7.", "CITES", "DU/1999/7"),
        (
            "Uchyla się art. 5 ustawy z dnia 5 maja 1999 r. o x (Dz. U. poz. 7).",
            "AMENDS",
            "DU/1999/7#art-5",
        ),
        ("Uchyla się art. 5 Kodeksu cywilnego.", "AMENDS", "DU/1964/93#art-5"),
        (
            "W ustawie z dnia 5 maja 1999 r. o x (Dz. U. poz. 7)\nw art. 5 uchyla się ust. 2.",
            "AMENDS",
            "DU/1999/7#art-5",
        ),
        (
            "W ustawie z dnia 5 maja 1999 r. o x (Dz. U. poz. 7) określono zasady.",
            "CITES",
            "DU/1999/7",
        ),
        ("Zob. ustawie z dnia 5 maja 1999 r. (Dz. U. poz. 7) dodaje się.", "CITES", "DU/1999/7"),
        ("ustawie z dnia 5 maja 1999 r. (Dz. U. poz. 7) dodaje się.", "CITES", "DU/1999/7"),
    ],
)
def test_link_types(text: str, kind: str, target: str) -> None:
    links = _links(_run(f"Art. 1. {text}"))
    assert ("1", kind, target) in links
    assert {found_kind for _, found_kind, _ in links} == {kind}


def test_an_act_after_a_repealed_one_is_not_repealed() -> None:
    text = (
        "Art. 1. Traci moc ustawa z dnia 5 maja 1999 r. o x (Dz. U. poz. 7), a stosuje się "
        "ustawę z dnia 6 maja 1999 r. o y (Dz. U. poz. 8) i ustawę z dnia 7 maja 1999 r. o z "
        "(Dz. U. poz. 9)."
    )
    law_links = {(kind, target) for source, kind, target in _links(_run(text)) if source == "1"}
    assert law_links == {
        ("REPEALS", "DU/1999/7"),
        ("CITES", "DU/1999/8"),
        ("CITES", "DU/1999/9"),
    }


@pytest.mark.parametrize(
    ("reference", "numbers"),
    [
        ("art. 5", {"5"}),
        ("art. 5 i 7", {"5", "7"}),
        ("art. 5-7", {"5", "6", "7"}),
        ("art. 5\u20137 oraz art. 9", {"5", "6", "7", "9"}),
        ("art. 5 ust. 2 pkt 3 lit. a", {"5"}),
        ("art. 5 ust. 2 i 7", {"5"}),
        ("art. 5 § 2 w zw. z art. 7", {"5", "7"}),
        ("art. 5 zdanie drugie", {"5"}),
        ("art. 9-7", {"9", "7"}),
        ("art. 5a-7", {"5a", "7"}),
        ("art. 5 7", {"5"}),
        ("art. 5, z", {"5"}),
        ("art. 22¹", {"22^1"}),
        ("art. 1234567", set[str]()),
    ],
)
def test_article_forms(reference: str, numbers: set[str]) -> None:
    headers = "\n".join(f"Art. {n}. X." for n in ("5", "5a", "6", "7", "9", "22¹"))
    found = _run(f"{headers}\nArt. 30. Stosuje się {reference}")
    assert {t.partition("#art-")[2] for _, _, t in _links(found)} == numbers


@pytest.mark.parametrize("words", ["tej ustawy", "wymienionej ustawy", "dyrektywy 2004/38/WE"])
def test_article_of_an_unclear_act_is_reported(words: str) -> None:
    found = _run(f"Art. 1. X.\nArt. 2. Stosuje się art. 1 {words}.")
    assert found.links == ()
    assert _missed(found) == [("2", Reason.UNCLEAR_ACT)]


def test_publication_with_no_year_is_reported() -> None:
    assert _missed(_run("Art. 1. Zob. Dz. U. Nr 5, poz. 7.")) == [("1", Reason.NO_YEAR)]


def test_two_ids_for_one_title_are_not_guessed() -> None:
    act = "ustawy z dnia 5 maja 1999 r. o ważnej rzeczy"
    found = _run(f"Art. 1. {act} (Dz. U. poz. 7), {act} (Dz. U. poz. 8).\nArt. 2. Zob. {act}.")
    assert _missed(found) == [("2", Reason.NO_PUBLICATION)]


def test_a_mention_with_no_title_is_not_guessed() -> None:
    act = "ustawy z dnia 5 maja 1999 r."
    found = _run(f"Art. 1. {act} (Dz. U. poz. 7).\nArt. 2. Zob. {act}")
    assert _missed(found) == [("2", Reason.NO_PUBLICATION)]


def test_code_name_uses_the_publication_of_the_text() -> None:
    found = _run(
        "Art. 1. ustawy z dnia 23 kwietnia 1964 r. - Kodeks cywilny (Dz. U. z 2024 r. poz. 1061)\n"
        "Art. 2. Stosuje się art. 5 Kodeksu cywilnego i przepisy Kodeksu morskiego."
    )
    assert ("2", "CITES", "DU/2024/1061#art-5") in _links(found)
    assert not any("1964" in target for _, _, target in _links(found))


def test_title_of_the_document_is_no_reference() -> None:
    assert _run("USTAWA\nz dnia 5 maja 1999 r.\no x\nArt. 1. X.").unresolved == ()
    # The same words in an article are one, also far from the start.
    late = "Art. 1. X.\nustawa z dnia 5 maja 1999 r. o x"
    assert _missed(_run(late)) == [("1", Reason.NO_PUBLICATION)]
    assert _missed(_run("x\n" * 2000 + "ustawa z dnia 5 maja 1999 r. o x")) != []


def test_position_words_do_not_amend_the_article() -> None:
    found = _run(
        "Art. 1. W ustawie z dnia 5 maja 1999 r. o x (Dz. U. poz. 7) wprowadza się zmiany: "
        "po art. 5 dodaje się art. 5a, w związku z art. 2 niniejszej ustawy.\nArt. 2. X."
    )
    links = _links(found)
    assert ("1", "AMENDS", "DU/1999/7#art-5a") in links
    assert ("1", "AMENDS", "DU/1999/7#art-5") not in links
    assert ("1", "CITES", f"{KEY}#art-2") in links


def test_articles_of_an_amended_act_with_no_id_are_not_own_articles() -> None:
    found = _run("Art. 1. W ustawie z dnia 5 maja 1999 r. o x uchyla się art. 1a.\nArt. 1a. X.")
    assert found.links == ()
    assert _missed(found) == [("1", Reason.NO_PUBLICATION)]


def test_nested_quotes_and_an_open_quote() -> None:
    nested = "„a „b” art. 1 c” Dz. U. z 2020 r. poz. 5"
    assert {t for _, _, t in _links(_run(nested))} == {"DU/2020/5"}
    assert {t for _, _, t in _links(_run("„a Dz. U. z 2020 r. poz. 5"))} == {"DU/2020/5"}


def test_very_deep_quotes_are_blanked_three_levels_only() -> None:
    text = "„„„„a” b” c” Dz. U. z 2020 r. poz. 5” Dz. U. z 2020 r. poz. 6"
    assert {t for _, _, t in _links(_run(text))} == {"DU/2020/5", "DU/2020/6"}


def test_limit_marks_the_result(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(extraction, "MAX_LINKS", 1)
    links = _run("Dz. U. z 2020 r. poz. 5, Dz. U. z 2020 r. poz. 6")
    assert (len(links.links), links.truncated) == (1, True)
    missed = _run("Dz. U. poz. 5 oraz Dz. U. poz. 6")
    assert (len(missed.unresolved), missed.truncated) == (1, True)


def test_law_key_is_checked() -> None:
    with pytest.raises(ValueError, match="ELI id"):
        extract_links("Kodeks cywilny", "")


@pytest.mark.parametrize(
    "piece",
    [
        "Art. 1. ",
        "art. 5 i ",
        "„",
        "rozporządzenia ministra ",
        "ustawy z dnia 5 maja 1999 r. o x ",
        "w ustawie z dnia 5 maja 1999 r. art. 5 ",
        "ustawą z dnia 5 maja 1999 r. (Dz. U. poz. 5) ",
    ],
)
def test_hostile_text_takes_linear_time(piece: str) -> None:
    def run(size: int) -> float:
        start = time.perf_counter()
        _run(piece * (size // len(piece)))
        return time.perf_counter() - start

    # Eight times the text: linear is 8 times the time, quadratic is 64 times.
    small = min(run(25_000) for _ in range(3))
    assert run(200_000) < 24 * small + 0.2
