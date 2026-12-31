"""Versions of articles from invented acts that use the markup of the Sejm ELI HTML."""

from datetime import date

import pytest

from core.law_versions.amendments import Kind, operations
from core.law_versions.dates import effective_dates
from core.law_versions.html import Unit, parse_act
from core.law_versions.replay import UNCHANGED, articles_of, replay, verify

TITLE = "Ustawa z dnia 1 marca 2000 r. - Kodeks testowy."
PREFIX = "W ustawie z dnia 1 marca 2000 r. - Kodeks testowy"
PUBLISHED = date(2024, 1, 10)


def unit(kind: str, number: str, text: str = "", *inner: str) -> str:
    return (
        f'<div class="unit unit_{kind}" data-id="{kind}_{number}"><h3>{number}.</h3>'
        f'<div class="unit-inner"><div data-template="xText">{text}</div>'
        f"{''.join(inner)}</div></div>"
    )


def quote(inner: str) -> str:
    return (
        '<div class="cite-box"><div class="qmark-opn">„</div><div class="cite-body">'
        f'{inner}</div><div class="qmark-cls">”</div><div class="trailer">;</div></div>'
    )


def arts(*units: str) -> dict[str, Unit]:
    return articles_of(parse_act("".join(units)))


def amending(*points: str, entry: str = "Ustawa wchodzi w życie z dniem ogłoszenia.") -> list[Unit]:
    body = unit("arti", "1", f"{PREFIX} wprowadza się następujące zmiany:", *points)
    return list(arts(body, unit("arti", "2", entry)).values())


BASE = (
    unit("arti", "1", "Stary przepis. Drugie zdanie."),
    unit("arti", "2", "", unit("para", "1", "Termin wynosi 10 lat."), unit("para", "2", "Drugi.")),
    unit("arti", "3", "Wylicza się:", unit("pint", "1", "jabłka.")),
)


def test_parser_reads_superscripts_and_skips_footnotes() -> None:
    html = unit(
        "arti", "5", 'Stosuje się art. 7<sup>1</sup>stosownie.<sup class="footnote">1)</sup>'
    )
    assert arts(html)["5"].text == "Stosuje się art. 7^1 stosownie."


def test_parser_merges_a_unit_with_no_number_into_its_parent() -> None:
    html = unit("arti", "5", "", '<div class="unit unit_para" data-id="para">Treść.</div>')
    found = arts(html)["5"]
    assert (found.text, found.units) == ("Treść.", [])


@pytest.mark.parametrize(
    ("clause", "expected"),
    [
        ("po upływie 14 dni od dnia ogłoszenia", date(2024, 1, 25)),
        ("po upływie miesiąca od dnia ogłoszenia", date(2024, 2, 11)),
        ("po upływie trzech miesięcy od dnia ogłoszenia", date(2024, 4, 11)),
        ("z dniem 1 marca 2025 r.", date(2025, 3, 1)),
        ("z dniem następującym po dniu ogłoszenia", date(2024, 1, 11)),
        ("z dniem ogłoszenia", PUBLISHED),
        ("w terminie określonym w komunikacie", None),
    ],
)
def test_effective_date(clause: str, expected: date | None) -> None:
    articles = [Unit("arti", "9", f"Ustawa wchodzi w życie {clause}.")]
    assert effective_dates(articles, PUBLISHED).main == expected


def test_excepted_points_get_their_own_date() -> None:
    articles = [
        Unit(
            "arti",
            "9",
            "Ustawa wchodzi w życie z dniem ogłoszenia, z wyjątkiem art. 1 pkt 2-3, które "
            "wchodzą w życie z dniem 1 marca 2025 r.",
        )
    ]
    dates = effective_dates(articles, PUBLISHED)
    assert dates.of("1", "1") == PUBLISHED
    assert dates.of("1", "3") == date(2025, 3, 1)


def test_replay_reproduces_the_next_text() -> None:
    ops = operations(
        amending(
            unit("pint", "1", "w art. 1 zdanie drugie otrzymuje brzmienie:", quote("Nowe zdanie.")),
            unit("pint", "2", "w art. 2 w § 1 wyrazy „10 lat” zastępuje się wyrazami „6 lat”;"),
            unit("pint", "3", "w art. 2 uchyla się § 2;"),
            unit(
                "pint",
                "4",
                "w art. 3 w pkt 1 kropkę zastępuje się średnikiem i dodaje się pkt 2 w brzmieniu:",
                quote(unit("pint", "2", "gruszki.")),
            ),
            unit(
                "pint",
                "5",
                "po art. 3 dodaje się art. 3<sup>1</sup> w brzmieniu:",
                quote(unit("arti", "3_1", "Dodany przepis.")),
            ),
        ),
        TITLE,
        PUBLISHED,
    )
    result = replay(arts(*BASE), ops, date(2023, 1, 1), date(2024, 12, 31))
    next_text = arts(
        unit("arti", "1", "Stary przepis. Nowe zdanie."),
        unit(
            "arti",
            "2",
            "",
            unit("para", "1", "Termin wynosi 6 lat."),
            unit("para", "2", "(uchylony)"),
        ),
        unit(
            "arti", "3", "Wylicza się:", unit("pint", "1", "jabłka;"), unit("pint", "2", "gruszki.")
        ),
        unit("arti", "3_1", "Dodany przepis."),
    )
    assert result.failed == []
    assert verify(result.articles, next_text) == []
    old, new = result.versions["1"]
    assert (old.valid_to, new.valid_from, new.source) == (PUBLISHED, PUBLISHED, "art. 1 pkt 1")
    added = result.versions["3_1"]
    assert [(v.valid_from, v.text) for v in added] == [(None, None), (PUBLISHED, "Dodany przepis.")]


def test_an_instruction_that_is_not_parsed_is_reported() -> None:
    ops = operations(
        amending(unit("pint", "1", "w art. 1 w różnych przypadkach zmienia się nazwę;")),
        TITLE,
        PUBLISHED,
    )
    result = replay(arts(*BASE), ops, date(2023, 1, 1), date(2024, 12, 31))
    assert [op.kind for op, _ in result.failed] == [Kind.UNPARSED]


def test_wording_printed_before_its_date_is_accepted() -> None:
    ops = operations(
        amending(
            unit(
                "pint",
                "1",
                "dodaje się art. 4 w brzmieniu:",
                quote(unit("arti", "4", "Przyszły przepis.")),
            )
        ),
        TITLE,
        PUBLISHED,
    )
    printed = arts(*BASE, unit("arti", "4", "Przyszły przepis."))
    result = replay(printed, ops, date(2023, 1, 1), date(2024, 12, 31))
    assert result.failed == []
    assert [(v.valid_from, v.text) for v in result.versions["4"]] == [
        (None, None),
        (PUBLISHED, "Przyszły przepis."),
    ]


def test_verify_accepts_wording_of_a_later_change() -> None:
    later = arts(unit("arti", "1", "Później."))
    assert verify(arts(unit("arti", "1", "Teraz.")), later, later) == []
    assert verify(arts(unit("arti", "1", "Teraz.")), later) == ["1"]


@pytest.mark.parametrize(
    ("instruction", "quoted", "failure"),
    [
        ("uchyla się art. 1.", "", ""),
        ("art. 2 § 2 uchyla się;", "", ""),
        ("w art. 1 skreśla się zdanie drugie;", "", ""),
        ("art. 1 otrzymuje brzmienie:", unit("arti", "1", "Całkiem nowy."), ""),
        (
            "w art. 1 dotychczasową treść oznacza się jako § 1 i dodaje się § 2 w brzmieniu:",
            unit("para", "2", "Nowy."),
            "",
        ),
        ("uchyla się art. 9.", "", "article not found"),
        ("art. 9 otrzymuje brzmienie:", unit("arti", "9", "X."), "article not found"),
        ("w art. 2 w § 7 wyrazy „a” zastępuje się wyrazami „b”;", "", "para 7 not found"),
        ("w art. 2 wyrazy „brak” zastępuje się wyrazami „b”;", "", "words not found once"),
        ("w art. 1 zdanie szóste otrzymuje brzmienie:", "Y.", "sentence not found"),
        ("w art. 2 dodaje się § 1 w brzmieniu:", unit("para", "1", "Inny."), "para 1 exists"),
        ("w art. 9 uchyla się § 1;", "", "article not found"),
    ],
)
def test_each_instruction_applies_or_says_why(instruction: str, quoted: str, failure: str) -> None:
    point = unit("pint", "1", instruction, *([quote(quoted)] if quoted else []))
    ops = operations(amending(point), TITLE, PUBLISHED)
    result = replay(arts(*BASE), ops, date(2023, 1, 1), date(2024, 12, 31))
    assert sorted({why for _, why in result.failed}) == ([failure] if failure else [])


def test_an_unknown_date_is_reported_and_an_act_with_one_change_is_read() -> None:
    body = unit("arti", "1", f"{PREFIX} w art. 1 skreśla się zdanie drugie.")
    end = unit("arti", "2", "Ustawa wchodzi w życie w terminie z komunikatu.")
    ops = operations(list(arts(body, end).values()), TITLE, PUBLISHED)
    result = replay(arts(*BASE), ops, date(2023, 1, 1), date(2024, 12, 31))
    assert [why for _, why in result.failed] == ["date not parsed"]
    assert effective_dates([], PUBLISHED).main is None


def _run(
    instruction: str, base: dict[str, Unit], quoted: str = ""
) -> tuple[dict[str, Unit], list[str]]:
    point = unit("pint", "1", instruction, *([quote(quoted)] if quoted else []))
    ops = operations(amending(point), TITLE, PUBLISHED)
    result = replay(base, ops, date(2023, 1, 1), date(2024, 12, 31))
    return result.articles, [why for _, why in result.failed]


def test_a_quoted_operand_does_not_move_the_target() -> None:
    base = arts(unit("arti", "1", "Zob. art. 2 ust."), unit("arti", "2", "Zob. art. 2 ust."))
    found, failed = _run("w art. 1 wyrazy „art. 2” zastępuje się wyrazami „art. 3”;", base)
    assert (failed, found["1"].text, found["2"].text) == (
        [],
        "Zob. art. 3 ust.",
        "Zob. art. 2 ust.",
    )


@pytest.mark.parametrize("text", ["Termin wynosi 110 lat.", "Raz 10 lat, dwa 10 lat."])
def test_words_change_nothing_unless_found_once_as_whole_words(text: str) -> None:
    found, failed = _run(
        "w art. 1 wyrazy „10 lat” zastępuje się wyrazami „6 lat”;", arts(unit("arti", "1", text))
    )
    assert (failed, found["1"].text) == (["words not found once"], text)


def test_a_repealed_range_repeals_every_number() -> None:
    base = arts(unit("arti", "2", "", *(unit("para", str(n), "T.") for n in range(1, 4))))
    found, failed = _run("w art. 2 uchyla się § 1-3;", base)
    assert failed == []
    assert [u.text for u in found["2"].units] == ["(uchylony)"] * 3
    assert _run("w art. 2 uchyla się § 1a-3;", base)[1] == ["instruction not parsed"]


def test_a_second_sentence_is_found_after_a_citation() -> None:
    base = arts(unit("arti", "1", "Zob. (Dz. U. Nr 1). Drugie."))
    found, failed = _run("w art. 1 zdanie drugie otrzymuje brzmienie:", base, "Nowe.")
    assert (failed, found["1"].text) == ([], "Zob. (Dz. U. Nr 1). Nowe.")


@pytest.mark.parametrize(
    ("listed", "written"),
    [
        ("r. Kodeks testowy", "r. - Kodeks testowy"),
        ("r. - Kodeks testowy", "r. Kodeks testowy"),
    ],
)
def test_the_dash_after_the_year_of_a_title_is_optional(listed: str, written: str) -> None:
    head = f"W ustawie z dnia 1 marca 2000 {written} wprowadza się następujące zmiany:"
    point = unit("pint", "1", "uchyla się art. 3;")
    acts = list(arts(unit("arti", "1", head, point)).values())
    found = operations(acts, f"Ustawa z dnia 1 marca 2000 {listed}.", PUBLISHED)
    assert [op.article for op in found] == ["3"]


def test_changes_that_name_their_own_targets_wait_for_review() -> None:
    point = (
        'w art. 2 w § 1 wyrazy "10 lat" zastępuje się wyrazami "6 lat", '
        'a w § 2 wyrazy "Drugi" zastępuje się wyrazem "Trzeci";'
    )

    found = operations(amending(unit("pint", "1", point)), TITLE, PUBLISHED)

    assert [(op.kind, op.path) for op in found] == [
        (Kind.UNPARSED, (("arti", "2"), ("para", "1"))),
        (Kind.UNPARSED, (("arti", "2"), ("para", "2"))),
    ]


def test_a_title_with_a_typographic_dash_matches() -> None:
    ops = operations(
        amending(unit("pint", "1", "uchyla się art. 1.")),
        TITLE.replace(" - ", " \u2013 "),
        PUBLISHED,
    )
    assert [op.article for op in ops] == ["1"]


def test_each_exception_clause_has_its_own_date() -> None:
    text = (
        "Ustawa wchodzi w życie z dniem ogłoszenia, z wyjątkiem art. 1-3, które wchodzą w życie "
        "z dniem 1 marca 2025 r., oraz art. 4, który wchodzi w życie z dniem 1 maja 2025 r., "
        "oraz art. 5 pkt 2 lit. a, który wchodzi w życie z dniem 1 maja 2025 r."
    )
    dates = effective_dates([Unit("arti", "9", text)], PUBLISHED)
    assert dates.of("2", "") == date(2025, 3, 1)
    assert dates.of("4", "") == date(2025, 5, 1)
    assert dates.of("5", "2") is None
    unread = "Ustawa wchodzi w życie z dniem ogłoszenia, z wyjątkiem rozdziału 2."
    assert effective_dates([Unit("arti", "9", unread)], PUBLISHED).main is None


def test_line_breaks_and_blocks_keep_words_apart() -> None:
    assert arts(unit("arti", "5", "ma<br>prawo<p>i</p>basta"))["5"].text == "ma prawo i basta"


def test_an_unnamed_wrapper_keeps_its_quotation() -> None:
    wrapper = '<div class="unit unit_para" data-id="para">zdanie:' + quote("Nowe.") + "</div>"
    assert arts(unit("arti", "5", "", wrapper))["5"].quote_text == "Nowe."


def test_a_printed_insertion_keeps_the_earlier_history() -> None:
    base = arts(unit("arti", "1", "", unit("para", "1", "A."), unit("para", "2", "B.")))
    ops = operations(
        amending(
            unit("pint", "1", "w art. 1 w § 1 wyrazy „A” zastępuje się wyrazami „C”;"),
            unit(
                "pint", "2", "w art. 1 dodaje się § 2 w brzmieniu:", quote(unit("para", "2", "B."))
            ),
            entry="Ustawa wchodzi w życie z dniem ogłoszenia, z wyjątkiem art. 1 pkt 2, który "
            "wchodzi w życie z dniem 1 marca 2024 r.",
        ),
        TITLE,
        PUBLISHED,
    )
    result = replay(base, ops, date(2023, 1, 1), date(2024, 12, 31))
    assert result.failed == []
    assert [v.text for v in result.versions["1"]] == [
        "para 1: A.",
        "para 1: C.",
        "para 1: C.\npara 2: B.",
    ]


@pytest.mark.parametrize(
    "listed", ["art. 1^1-3", "art. 1-3^1", "art. 1, 3 i 5", "art. 1-3^1 ust. 2"]
)
def test_a_list_that_is_not_read_in_full_leaves_every_date_unknown(listed: str) -> None:
    text = (
        f"Ustawa wchodzi w życie z dniem ogłoszenia, z wyjątkiem {listed}, które wchodzą w "
        "życie z dniem 1 marca 2025 r."
    )
    dates = effective_dates([Unit("arti", "9", text)], PUBLISHED)
    assert (dates.main, dates.of("3", "")) == (None, None)


def test_a_range_inside_a_list_of_points_is_expanded() -> None:
    text = (
        "Ustawa wchodzi w życie z dniem ogłoszenia, z wyjątkiem art. 1 pkt 1, 3-5 i 7, które "
        "wchodzą w życie z dniem 1 marca 2025 r."
    )
    dates = effective_dates([Unit("arti", "9", text)], PUBLISHED)
    assert dates.of("1", "4") == dates.of("1", "7") == date(2025, 3, 1)
    assert dates.of("1", "2") == PUBLISHED


def test_wording_printed_ahead_of_the_period_is_taken_out() -> None:
    point = unit(
        "pint", "1", "dodaje się art. 4 w brzmieniu:", quote(unit("arti", "4", "Później."))
    )
    ops = operations(amending(point), TITLE, PUBLISHED)

    result = replay(
        arts(*BASE, unit("arti", "4", "Później.")), ops, date(2023, 1, 1), date(2023, 12, 31)
    )

    assert "4" not in result.articles


def test_a_replacement_that_changes_nothing_is_reported() -> None:
    base = arts(unit("arti", "1", "Nowe."))
    found, failed = _run("art. 1 otrzymuje brzmienie:", base, unit("arti", "1", "Nowe."))

    assert failed == [UNCHANGED]
    assert found["1"].text == "Nowe."
